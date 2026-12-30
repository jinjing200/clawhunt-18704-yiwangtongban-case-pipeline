"""Command line entry point: python3 -m pipeline.cli run --input DIR --out DIR [options]."""
import argparse
import csv
import hashlib
import json
import os
import sys
from datetime import date, timedelta

from . import corrections as corr_mod
from . import export, extract, normalize, reconcile, sla
from . import spec as specmod

SUPPORTED_EXT = (".jsonl", ".csv", ".tsv", ".psv", ".xml")
IGNORED_REASONS = ("after_as_of",)


def parse_args(argv):
    parser = argparse.ArgumentParser(prog="pipeline.cli", description="一网通办办件主题库数据管道")
    subs = parser.add_subparsers(dest="cmd")
    run = subs.add_parser("run", help="运行一次批处理")
    run.add_argument("--input", required=True, help="输入目录（含 spec/ events/ corrections/）")
    run.add_argument("--out", required=True, help="输出目录")
    run.add_argument("--as-of", dest="as_of", default=None, help="基准日 YYYY-MM-DD")
    run.add_argument("--incremental", action="store_true", help="对比上次 state.json，输出迟到影响清单")
    run.add_argument("--resume", action="store_true", help="清理上次中断残留的临时文件后重跑")
    return parser, parser.parse_args(argv)


def read_prev_master(out_dir):
    path = os.path.join(out_dir, "cases_master.csv")
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
        if not header:
            return {}
        rows = {}
        for row in reader:
            if row:
                rows[row[0]] = row
        return rows


def build_rows(spec, as_of, master):
    """Render the master table (29 columns) from resolved rows."""
    out = []
    mchar = spec.mask_char
    rules = spec.mask_rules
    for case_no in sorted(master):
        row = master[case_no]
        due, used, status = sla.compute(spec, as_of, row)
        item = row["item"]
        dist = row["district"]
        out.append([
            case_no, item["item_code"], item["item_name"], str(item["version"]), row["dept_code"],
            spec.depts[row["dept_code"]], item["dept_code"], spec.depts.get(item["dept_code"], ""),
            dist["accept_code"], dist["accept_name"], dist["current_code"], dist["current_name"],
            row["accept_date"], row["finish_date"], row["source_status"], row["normalized_status"],
            str(item["committed_days"]), item["day_basis"], str(row["suspend_days"]), due, str(used),
            status,
            specmod.mask_value(row["applicant_name"], rules["applicant_name"], mchar),
            specmod.mask_value(row["applicant_id"], rules["applicant_id"], mchar),
            specmod.mask_value(row["phone"], rules["phone"], mchar),
            specmod.mask_value(row["email"], rules["email"], mchar),
            row["last_correction_id"], row["source_file"], str(row["source_row"]),
        ])
    return out


def build_dims(spec, as_of):
    item_dim = []
    by_code = {}
    for it in spec.items:
        by_code.setdefault(it["item_code"], []).append(it)
    for code in sorted(by_code):
        versions = sorted(by_code[code], key=lambda r: (r["effective_from"], r["version"]))
        for idx, ver in enumerate(versions):
            if ver["effective_to"]:
                valid_to = ver["effective_to"]
            elif idx + 1 < len(versions):
                valid_to = (date.fromisoformat(versions[idx + 1]["effective_from"])
                            - timedelta(days=1)).isoformat()
            else:
                valid_to = ""
            current = "1" if (ver["effective_from"] <= as_of and (valid_to == "" or as_of <= valid_to)) else "0"
            item_dim.append([ver["item_code"], str(ver["version"]), ver["item_name"], ver["dept_code"],
                             spec.depts.get(ver["dept_code"], ""), str(ver["committed_days"]),
                             ver["day_basis"], str(ver["warn_days"]), str(ver["retroactive"]),
                             ver["effective_from"], valid_to, current])
    dist_dim = []
    dcode = {}
    for d in spec.districts:
        dcode.setdefault(d["district_code"], []).append(d)
    for code in sorted(dcode):
        versions = sorted(dcode[code], key=lambda r: (r["effective_from"], r["version"]))
        for idx, ver in enumerate(versions):
            if ver["effective_to"]:
                valid_to = ver["effective_to"]
            elif idx + 1 < len(versions):
                valid_to = (date.fromisoformat(versions[idx + 1]["effective_from"])
                            - timedelta(days=1)).isoformat()
            else:
                valid_to = ""
            current = "1" if (ver["effective_from"] <= as_of and (valid_to == "" or as_of <= valid_to)) else "0"
            dist_dim.append([ver["district_code"], str(ver["version"]), ver["district_name"],
                             ver["parent_code"], ver["effective_from"], valid_to, current])
    return item_dim, dist_dim


def run(args):
    input_dir = os.path.abspath(args.input)
    out_dir = os.path.abspath(args.out)
    if not os.path.isdir(input_dir):
        sys.stderr.write("error: input directory not found\n")
        return 2
    try:
        spec = specmod.Spec(input_dir)
    except specmod.SpecError as exc:
        sys.stderr.write("error: broken spec: %s\n" % exc)
        return 2
    raw_as_of = args.as_of if args.as_of is not None else spec.default_as_of
    as_of = specmod.parse_date(raw_as_of)
    if as_of is None:
        sys.stderr.write("error: invalid or missing as-of date\n")
        return 2

    os.makedirs(out_dir, exist_ok=True)
    writer = export.Writer(out_dir)
    if args.resume:
        writer.cleanup_stale()

    prev_state = None
    prev_master = {}
    state_path = os.path.join(out_dir, "state.json")
    if args.incremental and os.path.isfile(state_path):
        try:
            with open(state_path, encoding="utf-8") as fh:
                prev_state = json.load(fh)
        except ValueError:
            prev_state = None
        if prev_state is not None:
            prev_master = read_prev_master(out_dir)
    prev_inputs = {}
    if prev_state is not None:
        prev_inputs = {i["file"]: i["sha256"] for i in prev_state.get("inputs", [])}

    files = extract.discover(input_dir)
    for f in files:
        f.update({"records": 0, "into_master": 0, "rejected": 0, "deduped": 0, "after_as_of": 0,
                  "duplicate_of": ""})
    seen_sha = {}
    for f in files:
        if f["kind"] == "spec":
            continue
        if f["sha256"] in seen_sha:
            f["duplicate_of"] = seen_sha[f["sha256"]]
        else:
            seen_sha[f["sha256"]] = f["file"]

    rejects, candidates, corr_records, refs = [], [], [], {}
    for f in files:
        if f["kind"] == "spec" or f["duplicate_of"]:
            continue
        ext = os.path.splitext(f["file"])[1].lower()
        if ext not in SUPPORTED_EXT:
            continue
        dept = os.path.basename(f["file"]).split("_")[0]
        if f["kind"] == "events":
            records, bad = extract.read_events(f["path"])
            for row_no, reason, detail in bad:
                rejects.append([f["file"], row_no, "", reason, detail])
                f["records"] += 1
                f["rejected"] += 1
            for row_no, raw in records:
                f["records"] += 1
                if raw.get("case_no"):
                    refs.setdefault(f["file"], set()).add(raw["case_no"].strip())
                row, reason, detail = normalize.resolve(spec, as_of, raw, dept)
                if row is None:
                    if reason == "after_as_of":
                        f["after_as_of"] += 1
                    else:
                        f["rejected"] += 1
                        rejects.append([f["file"], row_no, raw.get("case_no", ""), reason, detail])
                    continue
                row["source_file"] = f["file"]
                row["source_row"] = row_no
                candidates.append(row)
        else:
            records, bad = extract.read_corrections(f["path"])
            for row_no, reason, detail in bad:
                rejects.append([f["file"], row_no, "", reason, detail])
                f["records"] += 1
                f["rejected"] += 1
            for row_no, raw in records:
                f["records"] += 1
                if raw.get("target_case_no"):
                    refs.setdefault(f["file"], set()).add(raw["target_case_no"].strip())
                corr_records.append((f["file"], row_no, raw))

    # de-duplicate case rows: keep the latest (received_at, source_file, source_row)
    master, dups = {}, []
    for row in sorted(candidates, key=lambda r: (r["received_at"], r["source_file"], r["source_row"])):
        key = row["case_no"]
        if key in master:
            old = master[key]
            dups.append([key, old["source_file"], old["source_row"], old["received_at"],
                         row["source_file"], row["source_row"]])
        master[key] = row
    for dup in dups:
        for f in files:
            if f["file"] == dup[1]:
                f["deduped"] += 1
    for row in master.values():
        for f in files:
            if f["file"] == row["source_file"]:
                f["into_master"] += 1

    audit, corr_rejects, per_file_rejected = corr_mod.apply(
        spec, as_of, master, corr_mod.parse_rows(corr_records))
    rejects.extend(corr_rejects)
    for name, count in per_file_rejected.items():
        for f in files:
            if f["file"] == name:
                f["rejected"] += count

    rows = build_rows(spec, as_of, master)
    item_dim, dist_dim = build_dims(spec, as_of)

    rejects.sort(key=lambda r: (r[0], r[1], r[3]))
    audit.sort(key=lambda a: (a[2], a[3], a[0]))
    dups.sort(key=lambda d: (d[0], d[1], d[2]))

    # late-arrival impact list
    late_rows = []
    new_files = []
    if prev_state is not None:
        new_files = [f for f in files if f["kind"] != "spec" and prev_inputs.get(f["file"]) != f["sha256"]]
        now_by_case = {r[0]: r for r in rows}
        for f in new_files:
            for case_no in sorted(refs.get(f["file"], set())):
                old = prev_master.get(case_no)
                new = now_by_case.get(case_no)
                if old is None and new is None:
                    change, fields = "no_change", ""
                elif old is None:
                    change, fields = "new_case", ""
                elif new is None:
                    change, fields = "removed", ""
                elif old == new:
                    change, fields = "no_change", ""
                else:
                    changed = [export.MASTER_COLS[i] for i in range(len(export.MASTER_COLS))
                               if (old[i] if i < len(old) else "") != new[i]]
                    change, fields = "updated", ",".join(sorted(changed))
                late_rows.append([case_no, f["file"], change, fields])
        late_rows.sort(key=lambda r: (r[0], r[1]))
    changed_cases = len(set(r[0] for r in late_rows if r[2] != "no_change"))

    files_out = [{"file": f["file"], "kind": f["kind"], "sha256": f["sha256"], "records": f["records"],
                  "into_master": f["into_master"], "rejected": f["rejected"], "deduped": f["deduped"],
                  "after_as_of": f["after_as_of"], "duplicate_of": f["duplicate_of"]} for f in files]
    recon = reconcile.build(as_of, rows, rejects, audit, files_out)

    texts = {
        "cases_master.csv": export.csv_text(export.MASTER_COLS, rows),
        "rejects.csv": export.csv_text(export.REJECT_COLS, rejects),
        "corrections_audit.csv": export.csv_text(export.AUDIT_COLS, audit),
        "dim_items_scd2.csv": export.csv_text(export.ITEM_DIM_COLS, item_dim),
        "dim_districts_scd2.csv": export.csv_text(export.DIST_DIM_COLS, dist_dim),
        "duplicates.csv": export.csv_text(export.DUP_COLS, dups),
        "late_impact.csv": export.csv_text(export.LATE_COLS, late_rows),
        "reconciliation.json": export.json_text(recon),
    }
    outputs = {}
    for name in sorted(texts):
        outputs[name] = hashlib.sha256(texts[name].encode("utf-8")).hexdigest()
    mode = "incremental" if args.incremental else ("resume" if args.resume else "full")
    state = {
        "as_of": as_of,
        "mode": mode,
        "inputs": [{"file": f["file"], "kind": f["kind"], "sha256": f["sha256"],
                    "records": f["records"], "duplicate_of": f["duplicate_of"]} for f in files],
        "late_files": [f["file"] for f in new_files],
        "changed_cases": changed_cases,
        "outputs": outputs,
    }
    texts["state.json"] = export.json_text(state)
    for name in export.OUTPUT_NAMES:
        writer.write(name, texts[name])
    writer.finish()
    sys.stdout.write("run ok: as_of=%s master=%d rejects=%d audit=%d changed_cases=%d\n"
                     % (as_of, len(rows), len(rejects), len(audit), changed_cases))
    return 0


def main(argv=None):
    parser, args = parse_args(argv)
    if args.cmd != "run":
        parser.print_usage(sys.stderr)
        sys.stderr.write("error: subcommand required: run\n")
        return 2
    try:
        return run(args)
    except specmod.SpecError as exc:
        sys.stderr.write("error: %s\n" % exc)
        return 2


if __name__ == "__main__":
    sys.exit(main())
