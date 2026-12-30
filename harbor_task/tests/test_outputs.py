#!/usr/bin/env python3
"""Verifier for problem 18704: 「一网通办」办件主题库数据管道.

Runs the solver CLI (python3 -m pipeline.cli run --input DIR --out DIR) on
  * edge_case   - visible boundary dataset (every rule has a minimal example)
  * dev_case    - visible development dataset (~1.2k records)
  * hidden_case - held-out dataset (20k records / 30k corrections / 19.2k cases)
  * edge_case with --as-of 2025-05-01 (as-of switch)
  * a late-arrival scenario on edge_case (incremental rounds)
and compares every output against expected/summary*.json produced by the
independent oracle in fixtures/reference.py.

Each check prints:  CHECK|<id>|<group>|PASS/FAIL|<name>|<detail>
Last line:          SUMMARY|total=N|passed=N|failed=N
Exit code 0 only if every check passes.  Stdlib only (python3.9+).
"""
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.environ.get("APP_DIR") or "/app"
FIXTURES = os.environ.get("FIXTURES_DIR") or os.path.join(HERE, "fixtures")
PYTHON = os.environ.get("PYTHON") or sys.executable

MASTER_COLS = ["case_no", "item_code", "item_name", "item_version", "dept_code", "dept_name",
               "item_dept_code", "item_dept_name", "district_code", "district_name",
               "current_district_code", "current_district_name", "accept_date", "finish_date",
               "source_status", "normalized_status", "committed_days", "day_basis", "suspend_days",
               "due_date", "days_used", "sla_status", "applicant_name_masked", "applicant_id_masked",
               "phone_masked", "email_masked", "last_correction_id", "source_file", "source_row"]
REJ_COLS = ["source_file", "row_no", "case_no", "reason_code", "detail"]
AUDIT_COLS = ["correction_id", "target_case_no", "arrived_at", "revision_no", "correction_type",
              "status", "reverses", "reason_code", "source_file", "row_no"]
DUP_COLS = ["case_no", "source_file", "row_no", "received_at", "kept_source_file", "kept_row"]
LATE_COLS = ["case_no", "late_file", "change_type", "fields_changed"]
ITEM_DIM_COLS = ["item_code", "version", "item_name", "dept_code", "dept_name", "committed_days",
                 "day_basis", "warn_days", "retroactive", "valid_from", "valid_to", "is_current"]
DIST_DIM_COLS = ["district_code", "version", "district_name", "parent_code",
                 "valid_from", "valid_to", "is_current"]
OUTPUTS = ["cases_master.csv", "rejects.csv", "corrections_audit.csv", "dim_items_scd2.csv",
           "dim_districts_scd2.csv", "duplicates.csv", "late_impact.csv", "reconciliation.json",
           "state.json"]
REASONS = set(["bad_row", "missing_required_field", "invalid_date", "invalid_suspend_days",
               "invalid_timestamp", "unknown_dept", "finish_before_accept", "unknown_item_code",
               "no_applicable_item_version", "unknown_district", "no_applicable_district_version",
               "district_merge_unresolved", "unknown_status_word", "accept_after_as_of",
               "correction_target_not_found", "duplicate_correction", "reverse_without_target",
               "case_voided", "patch_forbidden_field", "bad_correction_row"])
STATUSES = set(["accepted", "in_progress", "awaiting_supplement", "completed", "rejected",
                "cancelled", "void"])
SLA = set(["normal", "warning", "overdue", "closed_on_time", "closed_overdue", "void"])

_checks = []
_tmp = []


def ck(cid, group, name, cond, detail=""):
    ok = bool(cond)
    _checks.append((cid, group, ok))
    sys.stdout.write("CHECK|%s|%s|%s|%s|%s\n" % (cid, group, "PASS" if ok else "FAIL", name,
                                                str(detail).replace("\n", " ")[:300]))
    sys.stdout.flush()
    return ok


def tmpdir(tag):
    d = tempfile.mkdtemp(prefix="wytb_%s_" % tag)
    _tmp.append(d)
    return d


def child_env():
    """Environment for the submitted CLI: drop verifier-only variables so the
    submission cannot learn where the oracle fixtures live."""
    env = dict(os.environ)
    for key in ("FIXTURES_DIR", "VERIFIER_LOG_DIR"):
        env.pop(key, None)
    return env


def run_cli(input_dir, out_dir, extra=(), timeout=300):
    cmd = [PYTHON, "-m", "pipeline.cli", "run", "--input", input_dir, "--out", out_dir] + list(extra)
    t0 = time.time()
    p = subprocess.run(cmd, cwd=APP_DIR, env=child_env(), stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, universal_newlines=True, timeout=timeout)
    return {"rc": p.returncode, "out": p.stdout, "err": p.stderr, "secs": time.time() - t0}


def read_rows(out_dir, name):
    path = os.path.join(out_dir, name)
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.reader(fh))


def read_json(out_dir, name):
    path = os.path.join(out_dir, name)
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def sha256_file(path):
    import hashlib
    if not os.path.isfile(path):
        return ""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def master_cols_map(rows):
    if not rows:
        return {}
    header = rows[0]
    return {r[0]: dict(zip(header, r)) for r in rows[1:]}


def norm_rejects(rows):
    return [[r[0], str(r[1]), r[2], r[3]] for r in (rows[1:] if rows else [])]


def norm_dups(rows):
    return [[r[0], r[1], str(r[2]), r[3], r[4], str(r[5])] for r in (rows[1:] if rows else [])]


def copy_if_exists(src, dst):
    if os.path.isfile(src):
        shutil.copyfile(src, dst)


def copy_input(src, dst, skip=()):
    os.makedirs(dst, exist_ok=True)
    for sub in ("spec", "events", "corrections"):
        s = os.path.join(src, sub)
        if not os.path.isdir(s):
            continue
        for base, _dirs, names in os.walk(s):
            for n in names:
                full = os.path.join(base, n)
                rel = os.path.relpath(full, src).replace(os.sep, "/")
                if rel in skip:
                    continue
                target = os.path.join(dst, rel)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                shutil.copyfile(full, target)


def _main():
    edge_in = os.path.join(FIXTURES, "edge_case")
    dev_in = os.path.join(FIXTURES, "dev_case")
    hidden_in = os.path.join(FIXTURES, "hidden_case")
    edge_exp = json.load(open(os.path.join(edge_in, "expected", "summary.json"), encoding="utf-8"))
    edge_alt = json.load(open(os.path.join(edge_in, "expected", "summary_asof_2025-05-01.json"),
                              encoding="utf-8"))
    dev_exp = json.load(open(os.path.join(dev_in, "expected", "summary.json"), encoding="utf-8"))
    hid_exp = json.load(open(os.path.join(hidden_in, "expected", "summary.json"), encoding="utf-8"))
    late_rounds = json.load(open(os.path.join(edge_in, "expected", "late_rounds.json"), encoding="utf-8"))
    late_files = [f for rnd in late_rounds for f in rnd]

    # Stage the inputs into fresh directories that contain ONLY spec/events/corrections,
    # so a submission cannot read expected/ from beside the input directory.
    edge_stage = tmpdir("edge_in")
    copy_input(edge_in, edge_stage)
    dev_stage = tmpdir("dev_in")
    copy_input(dev_in, dev_stage)
    hidden_stage = tmpdir("hidden_in")
    copy_input(hidden_in, hidden_stage)

    out_edge = tmpdir("edge")
    out_dev = tmpdir("dev")
    out_hid = tmpdir("hidden")
    out_alt = tmpdir("alt")
    out_edge2 = tmpdir("edge2")

    r_edge = run_cli(edge_stage, out_edge)
    r_dev = run_cli(dev_stage, out_dev)
    r_hid = run_cli(hidden_stage, out_hid, timeout=600)
    r_alt = run_cli(edge_stage, out_alt, ["--as-of", "2025-05-01"])
    r_edge2 = run_cli(edge_stage, out_edge2)

    master = read_rows(out_edge, "cases_master.csv")
    rejects = read_rows(out_edge, "rejects.csv")
    audit = read_rows(out_edge, "corrections_audit.csv")
    idim = read_rows(out_edge, "dim_items_scd2.csv")
    ddim = read_rows(out_edge, "dim_districts_scd2.csv")
    dups = read_rows(out_edge, "duplicates.csv")
    late_rows = read_rows(out_edge, "late_impact.csv")
    recon = read_json(out_edge, "reconciliation.json")
    state = read_json(out_edge, "state.json")
    m = master_cols_map(master) if master else {}
    wide = bool(master) and len(master[0]) == len(MASTER_COLS)

    def rfiles(doc):
        return (doc.get("files") if isinstance(doc, dict) else None) or []

    def field(case_no, col):
        row = m.get(case_no)
        return row.get(col) if row else None

    # =========================================================== A contract
    ck("A01", "contract", "edge run exits 0", r_edge["rc"] == 0,
       "rc=%s err=%s" % (r_edge["rc"], r_edge["err"][:160]))
    missing = [n for n in OUTPUTS if not os.path.isfile(os.path.join(out_edge, n))]
    ck("A02", "contract", "9 contract outputs exist", not missing, "missing=%r" % missing)
    ck("A03", "contract", "cases_master header is the 29-column contract",
       master is not None and master[0] == MASTER_COLS, "cols=%d" % (len(master[0]) if master else -1))
    ck("A04", "contract", "rejects header is the 5-column contract",
       rejects is not None and rejects[0] == REJ_COLS, "cols=%s" % (rejects[0] if rejects else None))
    ck("A05", "contract", "corrections_audit header is the 10-column contract",
       audit is not None and audit[0] == AUDIT_COLS, "cols=%s" % (audit[0] if audit else None))
    ck("A06", "contract", "both SCD2 dimension headers match the contract",
       idim is not None and ddim is not None and idim[0] == ITEM_DIM_COLS and ddim[0] == DIST_DIM_COLS,
       "item=%d dist=%d" % (len(idim or []), len(ddim or [])))
    ck("A07", "contract", "duplicates header is the 6-column contract",
       dups is not None and dups[0] == DUP_COLS, "cols=%s" % (dups[0] if dups else None))
    ck("A08", "contract", "late_impact header is the 4-column contract",
       late_rows is not None and late_rows[0] == LATE_COLS, "cols=%s" % (late_rows[0] if late_rows else None))
    ck("A09", "contract", "reconciliation.json carries the 7 required sections",
       isinstance(recon, dict) and all(k in recon for k in
                                       ("as_of", "counts", "by_sla", "by_status", "reason_counts",
                                        "files", "conservation")),
       "keys=%s" % (sorted(recon) if isinstance(recon, dict) else None))
    ok_state = isinstance(state, dict) and state.get("as_of") == "2026-12-31" \
        and isinstance(state.get("inputs"), list) and isinstance(state.get("outputs"), dict)
    ck("A10", "contract", "state.json records as_of, inputs and output digests", ok_state,
       "as_of=%s" % (state.get("as_of") if isinstance(state, dict) else None))
    if isinstance(state, dict) and isinstance(state.get("inputs"), list):
        bad_sha = []
        for entry in state["inputs"]:
            p = os.path.join(edge_stage, entry.get("file", ""))
            if not os.path.isfile(p) or sha256_file(p) != entry.get("sha256"):
                bad_sha.append(entry.get("file"))
        ck("A11", "contract", "state.inputs sha256 equals the actual input files",
           bool(state["inputs"]) and not bad_sha, "bad=%r" % bad_sha[:3])
    else:
        ck("A11", "contract", "state.inputs sha256 equals the actual input files", False, "no inputs")
    bad_out = tmpdir("badargs")
    p = subprocess.run([PYTHON, "-m", "pipeline.cli", "run", "--out", bad_out], cwd=APP_DIR,
                       env=child_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True)
    ck("A12", "contract", "missing --input exits non-zero without writing outputs",
       p.returncode != 0 and not os.path.isfile(os.path.join(bad_out, "cases_master.csv")),
       "rc=%s" % p.returncode)
    bad_out2 = tmpdir("badasof")
    r_bad = run_cli(edge_stage, bad_out2, ["--as-of", "2026-13-01"])
    ck("A13", "contract", "invalid --as-of exits 2 and writes no outputs",
       r_bad["rc"] == 2 and not os.path.isfile(os.path.join(bad_out2, "cases_master.csv")),
       "rc=%s files=%d" % (r_bad["rc"], len(os.listdir(bad_out2))))
    r_nodir = run_cli(os.path.join(FIXTURES, "no_such_dir"), tmpdir("nodir"))
    ck("A14", "contract", "non-existent input directory exits non-zero", r_nodir["rc"] != 0,
       "rc=%s" % r_nodir["rc"])
    empty_in = tmpdir("emptyin")
    skip_empty = set()
    for sub in ("events", "corrections"):
        for b, _d, ns in os.walk(os.path.join(edge_in, sub)):
            for n in ns:
                skip_empty.add(os.path.relpath(os.path.join(b, n), edge_in).replace(os.sep, "/"))
    copy_input(edge_stage, empty_in, skip=skip_empty)
    out_empty = tmpdir("emptyout")
    r_empty = run_cli(empty_in, out_empty)
    em = read_rows(out_empty, "cases_master.csv")
    er = read_json(out_empty, "reconciliation.json")
    ck("A15", "contract", "empty events/corrections yields a header-only master and zero counts",
       r_empty["rc"] == 0 and em == [MASTER_COLS] and er is not None
       and er["counts"]["cases_master"] == 0 and er["conservation"]["ok"] is True,
       "rc=%s rows=%d" % (r_empty["rc"], len(em) if em else -1))
    keys = [r[0] for r in (master[1:] if master else [])]
    ck("A16", "contract", "master is sorted by case_no and case_no is unique",
       keys == sorted(keys) and len(keys) == len(set(keys)),
       "rows=%d uniq=%d" % (len(keys), len(set(keys))))
    crlf = []
    for n in OUTPUTS:
        pth = os.path.join(out_edge, n)
        if os.path.isfile(pth):
            raw = open(pth, "rb").read()
            if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" in raw:
                crlf.append(n)
    ck("A17", "contract", "no BOM and LF-only line endings in all outputs", not crlf, "bad=%r" % crlf)
    fmt_bad = []
    if master and len(master[0]) == len(MASTER_COLS):
        for r in master[1:]:
            for idx in (12, 13, 19):
                if r[idx] and not re.match(r"^\d{4}-\d{2}-\d{2}$", r[idx]):
                    fmt_bad.append((r[0], MASTER_COLS[idx], r[idx]))
            for idx in (3, 16, 18, 20, 28):
                if not re.match(r"^-?\d+$", r[idx]):
                    fmt_bad.append((r[0], MASTER_COLS[idx], r[idx]))
    ck("A18", "contract", "dates are YYYY-MM-DD and numeric columns are integers", not fmt_bad,
       "bad=%r" % fmt_bad[:3])
    p_help = subprocess.run([PYTHON, "-m", "pipeline.cli", "--help"], cwd=APP_DIR, env=child_env(),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    ck("A19", "contract", "--help exits 0", p_help.returncode == 0, "rc=%s" % p_help.returncode)
    leftovers = []
    for d in (out_edge, out_dev, out_hid):
        for name in os.listdir(d):
            if name.endswith(".tmp") or name.endswith(".partial") or name == ".tmp":
                leftovers.append(os.path.join(os.path.basename(d), name))
    ck("A20", "contract", "no temp/partial artefacts remain after a successful run", not leftovers,
       "left=%r" % leftovers)

    # =========================================================== B normalize
    ck("B01", "normalize", "jsonl dept file parsed with physical line numbers",
       field("ED-0001", "source_file") == "events/mz_cases.jsonl" and field("ED-0001", "source_row") == "1",
       "src=%s row=%s" % (field("ED-0001", "source_file"), field("ED-0001", "source_row")))
    ck("B02", "normalize", "csv with Chinese headers and slash dates parsed (rs)",
       field("ED-0010", "source_file") == "events/rs_cases.csv"
       and field("ED-0010", "accept_date") == "2014-05-06",
       "accept=%s" % field("ED-0010", "accept_date"))
    ck("B03", "normalize", "tsv with YYYYMMDD dates normalised (sc)",
       field("ED-0014", "source_file") == "events/sc_cases.tsv"
       and field("ED-0014", "accept_date") == "2025-05-06",
       "accept=%s src=%s" % (field("ED-0014", "accept_date"), field("ED-0014", "source_file")))
    ck("B04", "normalize", "psv record parsed and empty suspend_days defaults to 0 (yb)",
       field("ED-0013", "source_file") == "events/yb_cases.psv"
       and field("ED-0013", "suspend_days") == "0",
       "suspend=%s" % field("ED-0013", "suspend_days"))
    ck("B05", "normalize", "xml <case> elements parsed with element ordinal (zj)",
       field("ED-0019", "source_file") == "events/zj_cases.xml"
       and field("ED-0019", "source_row") == "2",
       "src=%s row=%s" % (field("ED-0019", "source_file"), field("ED-0019", "source_row")))
    ck("B06", "normalize", "camelCase jsonl aliases mapped (jy)",
       field("ED-0016", "source_file") == "events/jy_cases.jsonl"
       and field("ED-0016", "accept_date") == "2026-09-28",
       "accept=%s" % field("ED-0016", "accept_date"))
    ck("B07", "normalize", "fully quoted csv parsed (sw)",
       field("ED-0017", "source_file") == "events/sw_cases.csv"
       and field("ED-0017", "accept_date") == "2024-11-01",
       "src=%s" % field("ED-0017", "source_file"))
    ga_file = [f for f in rfiles(recon) if f.get("file") == "events/ga_cases.psv"]
    ck("B08", "normalize", "psv with an extra unknown column parsed, extra column ignored (ga)",
       len(ga_file) == 1 and ga_file[0].get("records") == 2 and ga_file[0].get("rejected") == 0,
       "entry=%s" % (ga_file[:1]))
    rej_set = set((r[2], r[3]) for r in (rejects[1:] if rejects else []))
    ck("B09", "normalize", "unknown status word is rejected, not silently mapped",
       ("ED-9004", "unknown_status_word") in rej_set and "ED-9004" not in m, "")
    ck("B10", "normalize", "missing required field is rejected",
       ("ED-9005", "missing_required_field") in rej_set and "ED-9005" not in m, "")
    ck("B11", "normalize", "invalid calendar date is rejected",
       ("ED-9006", "invalid_date") in rej_set and "ED-9006" not in m, "")
    ck("B12", "normalize", "unknown dept file prefix rejects every record",
       ("ZZ-0001", "unknown_dept") in rej_set and ("ZZ-0002", "unknown_dept") in rej_set
       and "ZZ-0001" not in m, "")
    ck("B13", "normalize", "unknown columns are ignored without rejecting the row",
       "ED-0018" in m and "ED-0014" in m, "")
    ck("B14", "normalize", "duplicate case_no keeps the latest arrival and logs the loser",
       field("ED-0014", "source_row") == "3" and len(dups or []) == 5,
       "row=%s dup_rows=%d" % (field("ED-0014", "source_row"), len(dups or []) - 1))
    ck("B15", "normalize", "all source status words normalise into the enum",
       wide and set(r[15] for r in master[1:]) <= STATUSES
       and isinstance(recon, dict) and recon.get("by_status") == edge_exp["by_status"],
       "by_status=%s" % (recon.get("by_status") if isinstance(recon, dict) else None))
    pii_pat = re.compile(r"\b1[3-9]\d{9}\b|\b\d{17}[\dXx]\b|[\w.+-]+@[\w-]+\.[\w.]+")
    pii_hits = []
    for n in ("rejects.csv", "corrections_audit.csv", "duplicates.csv", "late_impact.csv",
              "reconciliation.json", "state.json"):
        pth = os.path.join(out_edge, n)
        if os.path.isfile(pth):
            txt = open(pth, encoding="utf-8").read()
            hit = pii_pat.search(txt)
            if hit:
                pii_hits.append((n, hit.group(0)))
    ck("B16", "normalize", "rejects/audit/duplicates never echo raw PII", not pii_hits,
       "hits=%r" % pii_hits[:3])

    # =========================================================== C extract
    ck("C01", "extract", "item version chosen as-of accept_date (ED-0001 -> v1 of IT01)",
       field("ED-0001", "item_version") == "1" and field("ED-0001", "item_name") == "企业开办一件事"
       and field("ED-0001", "committed_days") == "7",
       "ver=%s days=%s" % (field("ED-0001", "item_version"), field("ED-0001", "committed_days")))
    ck("C02", "extract", "later item version used after its effective date (ED-0002 -> v2)",
       field("ED-0002", "item_version") == "2" and field("ED-0002", "committed_days") == "5",
       "ver=%s" % field("ED-0002", "item_version"))
    ck("C03", "extract", "unknown item code rejected", ("ED-9001", "unknown_item_code") in rej_set, "")
    ck("C04", "extract", "item version gap rejected as no_applicable_item_version",
       ("ED-9002", "no_applicable_item_version") in rej_set and "ED-9002" not in m, "")
    ck("C05", "extract", "district merge followed for current district (ED-0010)",
       field("ED-0010", "district_code") == "310108" and field("ED-0010", "district_name") == "闸北区"
       and field("ED-0010", "current_district_code") == "310106"
       and field("ED-0010", "current_district_name") == "静安区",
       "%s/%s -> %s/%s" % (field("ED-0010", "district_code"), field("ED-0010", "district_name"),
                           field("ED-0010", "current_district_code"), field("ED-0010", "current_district_name")))
    ck("C06", "extract", "district rename keeps accept-time name and as-of current name (ED-0011)",
       field("ED-0011", "district_name") == "杨浦区"
       and field("ED-0011", "current_district_name") == "杨浦区（滨江）",
       "acc=%s cur=%s" % (field("ED-0011", "district_name"), field("ED-0011", "current_district_name")))
    ck("C07", "extract", "historical district 南市区 (merged 2000) resolves to 黄浦区 today (ED-0012)",
       field("ED-0012", "district_name") == "南市区"
       and field("ED-0012", "current_district_code") == "310101"
       and field("ED-0012", "current_district_name") == "黄浦区",
       "cur=%s" % field("ED-0012", "current_district_name"))
    ck("C08", "extract", "unknown district rejected", ("ED-9003", "unknown_district") in rej_set, "")
    ck("C09", "extract", "unresolvable merge target rejected",
       ("ED-9011", "district_merge_unresolved") in rej_set and "ED-9011" not in m, "")
    ck("C10", "extract", "dim_items_scd2 equals the oracle and has exactly one current row per item",
       idim is not None and idim[1:] == edge_exp["dims"]["items"]
       and all(len([r for r in idim[1:] if r[0] == code and r[11] == "1"]) == 1
               for code in set(r[0] for r in idim[1:])),
       "rows=%d" % (len(idim) - 1 if idim else -1))
    ck("C11", "extract", "dim_districts_scd2 equals the oracle and has one current row per district",
       ddim is not None and ddim[1:] == edge_exp["dims"]["districts"]
       and all(len([r for r in ddim[1:] if r[0] == code and r[6] == "1"]) <= 1
               for code in set(r[0] for r in ddim[1:])),
       "rows=%d" % (len(ddim) - 1 if ddim else -1))
    ck("C12", "extract", "dept name and item-owning dept come from the dimension",
       field("ED-0001", "dept_code") == "mz" and field("ED-0001", "dept_name") == "民政局"
       and field("ED-0003", "item_dept_code") == "sc"
       and field("ED-0003", "item_dept_name") == "市场监督管理局",
       "item_dept=%s" % field("ED-0003", "item_dept_name"))
    ck("C13", "extract", "correction can move a case to another district and re-resolve it (ED-0020)",
       field("ED-0020", "district_code") == "310108" and field("ED-0020", "district_name") == "闸北区"
       and field("ED-0020", "current_district_code") == "310106"
       and field("ED-0020", "last_correction_id") == "EC15",
       "dist=%s cur=%s" % (field("ED-0020", "district_code"), field("ED-0020", "current_district_code")))
    it01_v1 = [r for r in (idim[1:] if idim else []) if r[0] == "IT01" and r[1] == "1"]
    ck("C14", "extract", "SCD2 valid_to is the day before the next version's valid_from",
       len(it01_v1) == 1 and it01_v1[0][10] == "2023-12-31",
       "IT01 v1 valid_to=%s" % (it01_v1[0][10] if it01_v1 else None))

    # =========================================================== D core
    ck("D01", "core", "workday SLA due date and closed_on_time after amend (ED-0001)",
       field("ED-0001", "due_date") == "2023-06-14" and field("ED-0001", "sla_status") == "closed_on_time",
       "due=%s sla=%s" % (field("ED-0001", "due_date"), field("ED-0001", "sla_status")))
    ck("D02", "core", "calendar override: a make-up Saturday counts as a workday (ED-0008)",
       field("ED-0008", "due_date") == "2026-02-25" and field("ED-0008", "sla_status") == "closed_overdue",
       "due=%s sla=%s" % (field("ED-0008", "due_date"), field("ED-0008", "sla_status")))
    ck("D03", "core", "calendar-basis item due date ignores holidays (ED-0015)",
       field("ED-0015", "due_date") == "2026-10-13" and field("ED-0015", "sla_status") == "closed_on_time",
       "due=%s" % field("ED-0015", "due_date"))
    ck("D04", "core", "suspend_days extends the due date (ED-0009, IT02 v2)",
       field("ED-0009", "due_date") == "2025-08-18" and field("ED-0009", "sla_status") == "closed_on_time",
       "due=%s" % field("ED-0009", "due_date"))
    ck("D05", "core", "calendar-basis suspend and days_used (ED-0005 after amend)",
       field("ED-0005", "due_date") == "2026-12-19" and field("ED-0005", "days_used") == "6"
       and field("ED-0005", "sla_status") == "closed_on_time",
       "due=%s used=%s" % (field("ED-0005", "due_date"), field("ED-0005", "days_used")))
    ck("D06", "core", "warning band when remaining workdays <= warn_days (ED-0006)",
       field("ED-0006", "sla_status") == "warning" and field("ED-0006", "due_date") == "2026-12-31",
       "sla=%s due=%s" % (field("ED-0006", "sla_status"), field("ED-0006", "due_date")))
    ck("D07", "core", "normal band when plenty of time remains (ED-0019)",
       field("ED-0019", "sla_status") == "normal", "sla=%s" % field("ED-0019", "sla_status"))
    ck("D08", "core", "unfinished case past due is overdue with days_used (ED-0004)",
       field("ED-0004", "sla_status") == "overdue" and field("ED-0004", "days_used") == "30",
       "used=%s" % field("ED-0004", "days_used"))
    ck("D09", "core", "workday days_used counts working days between accept and as-of (ED-0016)",
       field("ED-0016", "days_used") == "67", "used=%s" % field("ED-0016", "days_used"))
    ck("D10", "core", "name mask uses spec keep/tail and mask_char (ED-0001)",
       field("ED-0001", "applicant_name_masked") == "李#",
       "got=%s" % field("ED-0001", "applicant_name_masked"))
    ck("D11", "core", "id mask uses spec prefix/suffix and mask_char (ED-0001)",
       field("ED-0001", "applicant_id_masked") == "31###############4",
       "got=%s" % field("ED-0001", "applicant_id_masked"))
    ck("D12", "core", "phone mask uses spec prefix/suffix (ED-0001)",
       field("ED-0001", "phone_masked") == "13#######78",
       "got=%s" % field("ED-0001", "phone_masked"))
    ck("D13", "core", "email mask keeps local prefix and domain (ED-0001)",
       field("ED-0001", "email_masked") == "l##@example.gov.cn",
       "got=%s" % field("ED-0001", "email_masked"))
    star_vals = [r[i] for r in (master[1:] if wide else []) for i in (22, 23, 24, 25)
                 if i < len(r) and "*" in r[i]]
    ck("D14", "core", "mask_char comes from masking.json, not a hard-coded '*'", not star_vals,
       "star_hits=%d" % len(star_vals))
    raw_tokens = set()
    for base, _d, names in os.walk(os.path.join(edge_stage, "events")):
        for n in names:
            txt = open(os.path.join(base, n), encoding="utf-8", errors="replace").read()
            for pat in (r"1[3-9]\d{9}", r"\d{17}[\dXx]", r"[\w.+-]+@[\w-]+\.[\w.]+"):
                raw_tokens.update(re.findall(pat, txt))
    leak = []
    for n in OUTPUTS:
        pth = os.path.join(out_edge, n)
        if os.path.isfile(pth):
            txt = open(pth, encoding="utf-8", errors="replace").read()
            for tok in raw_tokens:
                if tok in txt:
                    leak.append((n, tok))
    ck("D15", "core", "no raw applicant id/phone/email survives anywhere in the outputs",
       not leak, "tokens=%d leaks=%r" % (len(raw_tokens), leak[:3]))
    ck("D16", "core", "amend + reverse: final values are post-amend and pre-reverse (ED-0001)",
       field("ED-0001", "finish_date") == "2023-06-13"
       and field("ED-0001", "last_correction_id") == "EC04" and field("ED-0001", "suspend_days") == "0",
       "finish=%s last=%s" % (field("ED-0001", "finish_date"), field("ED-0001", "last_correction_id")))
    amap = {a[0]: a for a in (audit[1:] if audit else [])}
    ck("D17", "core", "reversed amend is marked invalid and the reverse row names it",
       amap.get("EC03", [""] * 6)[5] == "invalid" and amap.get("EC04", [""] * 7)[5] == "valid"
       and amap.get("EC04", [""] * 7)[6] == "EC03",
       "EC03=%s EC04=%s" % (amap.get("EC03", [None] * 6)[5], amap.get("EC04", [None] * 7)[5:7]))
    ck("D18", "core", "void sets normalized_status and sla_status to void (ED-0012)",
       field("ED-0012", "normalized_status") == "void" and field("ED-0012", "sla_status") == "void",
       "status=%s sla=%s" % (field("ED-0012", "normalized_status"), field("ED-0012", "sla_status")))
    arej = dict((a[0], a) for a in (audit[1:] if audit else []))
    ck("D19", "core", "correction after void is rejected case_voided (EC07)",
       arej.get("EC07", [""] * 8)[5] == "rejected" and arej.get("EC07", [""] * 8)[7] == "case_voided",
       "EC07=%s" % (arej.get("EC07", [None] * 8)[5:8],))
    ck("D20", "core", "reverse without a prior valid amend is rejected (EC05)",
       arej.get("EC05", [""] * 8)[7] == "reverse_without_target",
       "EC05=%s" % (arej.get("EC05", [None] * 8)[7],))
    ck("D21", "core", "patch touching a non-patchable field is rejected (EC08)",
       arej.get("EC08", [""] * 8)[7] == "patch_forbidden_field", "")
    ck("D22", "core", "duplicate correction_id is rejected (second EC01)",
       any(a[0] == "EC01" and a[5] == "rejected" and a[7] == "duplicate_correction"
           for a in (audit[1:] if audit else [])), "")
    ck("D23", "core", "correction for an unknown case is rejected (EC10)",
       arej.get("EC10", [""] * 8)[7] == "correction_target_not_found", "")
    ck("D24", "core", "unknown correction_type is rejected as bad_correction_row (EC11)",
       arej.get("EC11", [""] * 8)[7] == "bad_correction_row", "")
    ck("D25", "core", "invalid amend payload leaves the case untouched (EC12/EC13)",
       arej.get("EC12", [""] * 8)[7] == "unknown_status_word"
       and arej.get("EC13", [""] * 8)[7] == "no_applicable_item_version"
       and field("ED-0003", "accept_date") == "2025-03-03" and field("ED-0003", "item_code") == "IT02",
       "EC12=%s EC13=%s" % (arej.get("EC12", [None] * 8)[7], arej.get("EC13", [None] * 8)[7]))
    ck("D26", "core", "second reverse restores the pre-amend masked name (ED-0006)",
       field("ED-0006", "applicant_name_masked") == "孙#"
       and field("ED-0006", "last_correction_id") == "EC18",
       "name=%s last=%s" % (field("ED-0006", "applicant_name_masked"), field("ED-0006", "last_correction_id")))
    ck("D27", "core", "corrections_audit equals the oracle row for row",
       audit is not None and audit[1:] == [[str(x) for x in r] for r in edge_exp["audit"]],
       "rows=%d" % (len(audit) - 1 if audit else -1))
    valid_ids = set(a[0] for a in (audit[1:] if audit else []) if a[5] == "valid")
    bad_last = [r[0] for r in (master[1:] if wide else []) if r[26] and r[26] not in valid_ids]
    with_corr = [r for r in (master[1:] if wide else []) if r[26]]
    ck("D28", "core", "every master last_correction_id is a valid audit row",
       not bad_last and len(with_corr) == edge_exp["counts"]["cases_with_corrections"],
       "bad=%r with=%d" % (bad_last[:3], len(with_corr)))

    # =========================================================== E time
    alt_master = read_rows(out_alt, "cases_master.csv")
    alt_recon = read_json(out_alt, "reconciliation.json")
    alt_state = read_json(out_alt, "state.json")
    ck("E01", "time", "--as-of 2025-05-01 run exits 0 and matches the oracle for that as-of",
       r_alt["rc"] == 0 and alt_master is not None and alt_master[1:] == edge_alt["master"],
       "rc=%s rows=%d exp=%d" % (r_alt["rc"], len(alt_master) - 1 if alt_master else -1,
                                 len(edge_alt["master"])))
    am = master_cols_map(alt_master) if alt_master else {}
    ck("E02", "time", "before the retroactive version takes effect the base version is used (ED-0003)",
       am.get("ED-0003", {}).get("item_version") == "1"
       and am.get("ED-0003", {}).get("committed_days") == "12"
       and am.get("ED-0003", {}).get("due_date") == "2025-03-19",
       "ver=%s due=%s" % (am.get("ED-0003", {}).get("item_version"), am.get("ED-0003", {}).get("due_date")))
    ck("E03", "time", "as_of is echoed in state.json and reconciliation.json",
       alt_state is not None and alt_state.get("as_of") == "2025-05-01" and alt_recon is not None
       and alt_recon.get("as_of") == "2025-05-01", "")
    ck("E04", "time", "cases accepted after as_of are excluded and counted as after_as_of",
       "ED-0005" not in am and isinstance(alt_recon, dict)
       and (alt_recon.get("counts") or {}).get("records_after_as_of")
       == edge_alt["counts"]["records_after_as_of"]
       and (alt_recon.get("counts") or {}).get("records_after_as_of", 0) > 0,
       "after=%s" % ((alt_recon.get("counts") or {}).get("records_after_as_of")
                     if isinstance(alt_recon, dict) else None))
    late_in = tmpdir("latein")
    out_late = tmpdir("lateout")
    copy_input(edge_stage, late_in, skip=set(late_files))
    r_l1 = run_cli(late_in, out_late)
    snap1 = tmpdir("snap1")
    copy_if_exists(os.path.join(out_late, "cases_master.csv"), os.path.join(snap1, "cases_master.csv"))
    for f in late_rounds[0]:
        dst = os.path.join(late_in, f)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(os.path.join(edge_stage, f), dst)
    r_l2 = run_cli(late_in, out_late, ["--incremental"])
    snap2 = tmpdir("snap2")
    copy_if_exists(os.path.join(out_late, "cases_master.csv"), os.path.join(snap2, "cases_master.csv"))
    copy_if_exists(os.path.join(out_late, "late_impact.csv"), os.path.join(snap2, "late_impact.csv"))
    for f in late_rounds[1]:
        dst = os.path.join(late_in, f)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(os.path.join(edge_stage, f), dst)
    r_l3 = run_cli(late_in, out_late, ["--incremental"])
    snap3 = tmpdir("snap3")
    copy_if_exists(os.path.join(out_late, "cases_master.csv"), os.path.join(snap3, "cases_master.csv"))
    copy_if_exists(os.path.join(out_late, "late_impact.csv"), os.path.join(snap3, "late_impact.csv"))
    late_master = read_rows(out_late, "cases_master.csv")
    late_rej = read_rows(out_late, "rejects.csv")
    late_audit = read_rows(out_late, "corrections_audit.csv")
    late_dups = read_rows(out_late, "duplicates.csv")
    late_idim = read_rows(out_late, "dim_items_scd2.csv")
    late_ddim = read_rows(out_late, "dim_districts_scd2.csv")
    late_recon = read_json(out_late, "reconciliation.json")
    same_late = (late_master == master and late_rej == rejects and late_audit == audit
                 and late_dups == dups and late_idim == idim and late_ddim == ddim
                 and isinstance(late_recon, dict) and isinstance(recon, dict)
                 and late_recon.get("counts") == recon.get("counts")
                 and late_recon.get("files") == recon.get("files")
                 and late_recon.get("conservation") == recon.get("conservation"))
    ck("E05", "time", "two late rounds via --incremental equal a full recompute on the complete input",
       r_l1["rc"] == 0 and r_l2["rc"] == 0 and r_l3["rc"] == 0 and same_late,
       "rc=%s,%s,%s master_eq=%s" % (r_l1["rc"], r_l2["rc"], r_l3["rc"], late_master == master))
    m1 = master_cols_map(read_rows(snap1, "cases_master.csv"))
    m2 = master_cols_map(read_rows(snap2, "cases_master.csv"))
    m3 = master_cols_map(read_rows(snap3, "cases_master.csv"))

    def diff_impact(old, new):
        out = {}
        for cn in set(old) | set(new):
            if cn not in old:
                out[cn] = ("new_case", "")
            elif cn not in new:
                out[cn] = ("removed", "")
            elif old[cn] != new[cn]:
                ch = sorted(k for k in MASTER_COLS if old[cn].get(k) != new[cn].get(k))
                out[cn] = ("updated", ",".join(ch))
        return out

    exp_r1 = diff_impact(m1, m2)
    li1 = read_rows(snap2, "late_impact.csv")
    got1 = {}
    for r in (li1[1:] if li1 else []):
        if r[2] != "no_change":
            got1[r[0]] = (r[2], r[3])
    ck("E06", "time", "late_impact after round 1 lists exactly the affected cases with changed columns",
       r_l2["rc"] == 0 and got1 == exp_r1
       and all(r[1] == late_rounds[0][0] for r in (li1[1:] if li1 else [])),
       "got=%s exp=%s" % (got1, exp_r1))
    exp_r2 = diff_impact(m2, m3)
    li2 = read_rows(snap3, "late_impact.csv")
    got2 = {}
    for r in (li2[1:] if li2 else []):
        if r[2] != "no_change":
            got2[r[0]] = (r[2], r[3])
    ck("E07", "time", "late_impact after round 2 reports new_case and updated with exact columns",
       got2 == exp_r2 and got2.get("ED-0030", ("", ""))[0] == "new_case", "got=%s" % got2)
    unchanged = all(m1[cn] == m2[cn] for cn in m1 if cn not in exp_r1)
    ck("E08", "time", "unaffected cases are byte-identical after a late arrival", unchanged,
       "unaffected=%d" % len([cn for cn in m1 if cn not in exp_r1]))
    same_det = all(os.path.isfile(os.path.join(out_edge2, n)) and os.path.isfile(os.path.join(out_edge, n))
                   and sha256_file(os.path.join(out_edge2, n)) == sha256_file(os.path.join(out_edge, n))
                   for n in OUTPUTS)
    ck("E09", "time", "two identical runs produce identical sha256 for all 9 outputs", same_det, "")
    before_sha = {n: sha256_file(os.path.join(out_edge, n)) for n in OUTPUTS if n != "state.json"}
    r_noop = run_cli(edge_stage, out_edge, ["--incremental"])
    noop_state = read_json(out_edge, "state.json")
    noop_late = read_rows(out_edge, "late_impact.csv")
    after_sha = {n: sha256_file(os.path.join(out_edge, n)) for n in before_sha}
    ck("E10", "time", "--incremental with no new files reports changed_cases=0 and rewrites nothing",
       r_noop["rc"] == 0 and noop_state is not None and noop_state.get("changed_cases") == 0
       and noop_late == [LATE_COLS] and before_sha == after_sha,
       "changed=%s" % (noop_state.get("changed_cases") if noop_state else None))
    out_res = tmpdir("resume")
    run_cli(edge_stage, out_res)
    os.makedirs(os.path.join(out_res, ".tmp"), exist_ok=True)
    with open(os.path.join(out_res, ".tmp", "cases_master.csv.tmp"), "w", encoding="utf-8") as fh:
        fh.write("case_no,item_code\nHALF-WRITTEN\n")
    with open(os.path.join(out_res, "rejects.csv.partial"), "w", encoding="utf-8") as fh:
        fh.write("partial")
    r_res = run_cli(edge_stage, out_res, ["--resume"])
    res_same = all(os.path.isfile(os.path.join(out_res, n))
                   and sha256_file(os.path.join(out_res, n)) == sha256_file(os.path.join(out_edge, n))
                   for n in OUTPUTS if n != "state.json")
    no_left = not os.path.exists(os.path.join(out_res, ".tmp")) and not os.path.exists(
        os.path.join(out_res, "rejects.csv.partial"))
    ck("E11", "time", "--resume cleans stale temp files and reproduces the clean run exactly",
       r_res["rc"] == 0 and res_same and no_left,
       "rc=%s same=%s clean=%s" % (r_res["rc"], res_same, no_left))
    dup_entries = [f for f in rfiles(recon) if f.get("file") == "events/jy_cases_copy.jsonl"]
    ck("E12", "time", "byte-identical duplicate input file is skipped and flagged duplicate_of",
       len(dup_entries) == 1 and dup_entries[0].get("duplicate_of") == "events/jy_cases.jsonl"
       and dup_entries[0].get("records") == 0, "entry=%s" % (dup_entries[:1]))

    # =========================================================== F reconcile
    cons = (recon.get("conservation") if isinstance(recon, dict) else None) or {}
    ck("F01", "reconcile", "conservation identity holds on edge/dev/hidden",
       cons.get("ok") is True and wide
       and all(isinstance(r, dict) and (r.get("conservation") or {}).get("ok") for r in
               (recon, read_json(out_dev, "reconciliation.json"),
                read_json(out_hid, "reconciliation.json"))),
       "edge=%s" % cons)
    ck("F02", "reconcile", "edge counts equal the oracle",
       isinstance(recon, dict) and recon.get("counts") == edge_exp["counts"],
       "got=%s" % (recon.get("counts") if isinstance(recon, dict) else None))
    ck("F03", "reconcile", "edge by_sla equals the oracle",
       isinstance(recon, dict) and recon.get("by_sla") == edge_exp["by_sla"], "")
    ck("F04", "reconcile", "edge by_status equals the oracle",
       isinstance(recon, dict) and recon.get("by_status") == edge_exp["by_status"], "")
    ck("F05", "reconcile", "edge reason_counts equal the oracle",
       isinstance(recon, dict) and recon.get("reason_counts") == edge_exp["reason_counts"], "")
    ck("F06", "reconcile", "correction counters (total/valid/invalid/rejected) equal the oracle",
       isinstance(recon, dict) and isinstance(recon.get("counts"), dict)
       and all(recon["counts"].get(k) == edge_exp["counts"][k] for k in
                                 ("corrections_total", "corrections_valid", "corrections_invalid",
                                  "corrections_rejected")), "")
    ck("F07", "reconcile", "per-file accounting equals the oracle",
       isinstance(recon, dict) and recon.get("files") == edge_exp["files"], "")
    bad_reason = sorted(set(row[3] for row in (rejects[1:] if rejects and len(rejects[0]) > 3 else [])
                            if len(row) > 3) - REASONS)
    ck("F08", "reconcile", "every reason_code belongs to the documented enum", not bad_reason,
       "unknown=%r" % bad_reason[:3])
    wide = wide and master and len(master[0]) == len(MASTER_COLS)
    bad_status = sorted(set(r[15] for r in (master[1:] if wide else [])) - STATUSES)
    bad_sla = sorted(set(r[21] for r in (master[1:] if wide else [])) - SLA)
    ck("F09", "reconcile", "normalized_status and sla_status stay inside their enums",
       not bad_status and not bad_sla, "status=%r sla=%r" % (bad_status[:3], bad_sla[:3]))
    ident_bad = []
    for f in ((recon.get("files") if isinstance(recon, dict) else None) or []):
        if not isinstance(f, dict) or f.get("kind") != "events" or f.get("duplicate_of"):
            continue
        if f.get("records") != (f.get("into_master", 0) + f.get("rejected", 0) + f.get("deduped", 0)
                                + f.get("after_as_of", 0)):
            ident_bad.append(f.get("file"))
    ck("F10", "reconcile", "per-file identity records = master + rejected + deduped + after_as_of",
       not ident_bad, "bad=%r" % ident_bad[:3])
    dev_master = read_rows(out_dev, "cases_master.csv")
    dev_rej = read_rows(out_dev, "rejects.csv")
    dev_audit = read_rows(out_dev, "corrections_audit.csv")
    dev_recon = read_json(out_dev, "reconciliation.json")
    ck("F11", "reconcile", "dev dataset: master, rejects, audit and counts equal the oracle",
       r_dev["rc"] == 0 and dev_master is not None and dev_master[1:] == dev_exp["master"]
       and dev_rej is not None
       and norm_rejects(dev_rej) == [[x[0], str(x[1]), x[2], x[3]] for x in dev_exp["rejects"]]
       and dev_audit is not None and dev_audit[1:] == [[str(x) for x in r] for r in dev_exp["audit"]]
       and isinstance(dev_recon, dict) and dev_recon.get("counts") == dev_exp["counts"],
       "rows=%d exp=%d" % (len(dev_master) - 1 if dev_master else -1, len(dev_exp["master"])))
    hid_master = read_rows(out_hid, "cases_master.csv")
    hid_rej = read_rows(out_hid, "rejects.csv")
    hid_audit = read_rows(out_hid, "corrections_audit.csv")
    hid_recon = read_json(out_hid, "reconciliation.json")
    ck("F12", "reconcile", "hidden dataset: 19k-row master equals the oracle row for row",
       r_hid["rc"] == 0 and hid_master is not None and hid_master[1:] == hid_exp["master"],
       "rc=%s rows=%d exp=%d" % (r_hid["rc"], len(hid_master) - 1 if hid_master else -1,
                                 len(hid_exp["master"])))
    ck("F13", "reconcile", "hidden dataset: rejects and corrections audit equal the oracle",
       hid_rej is not None
       and norm_rejects(hid_rej) == [[x[0], str(x[1]), x[2], x[3]] for x in hid_exp["rejects"]]
       and hid_audit is not None and hid_audit[1:] == [[str(x) for x in r] for r in hid_exp["audit"]],
       "rej=%d exp=%d" % (len(hid_rej) - 1 if hid_rej else -1, len(hid_exp["rejects"])))
    ck("F14", "reconcile", "hidden dataset: counts, by_sla, by_status, reason_counts, files, conservation match",
       isinstance(hid_recon, dict) and all(hid_recon.get(k) == hid_exp[k] for k in
                                     ("counts", "by_sla", "by_status", "reason_counts", "files",
                                      "conservation")), "")
    hid_idim = read_rows(out_hid, "dim_items_scd2.csv")
    hid_ddim = read_rows(out_hid, "dim_districts_scd2.csv")
    hid_dups = read_rows(out_hid, "duplicates.csv")
    ck("F15", "reconcile", "hidden dataset: SCD2 dimensions and duplicates equal the oracle",
       hid_idim is not None and hid_idim[1:] == hid_exp["dims"]["items"]
       and hid_ddim is not None and hid_ddim[1:] == hid_exp["dims"]["districts"]
       and hid_dups is not None and hid_dups[1:] == hid_exp["duplicates"], "")
    ck("F16", "reconcile", "hidden dataset runs within the 300s budget", r_hid["secs"] < 300,
       "secs=%.2f" % r_hid["secs"])
    ck("F17", "reconcile", "edge duplicates table equals the oracle",
       dups is not None and norm_dups(dups) == [[str(x) for x in r] for r in edge_exp["duplicates"]],
       "rows=%d" % (len(dups) - 1 if dups else -1))
    ck("F18", "reconcile", "a non-incremental run emits a header-only late_impact.csv",
       late_rows == [LATE_COLS], "rows=%d" % (len(late_rows) - 1 if late_rows else -1))
    ck("F19", "reconcile", "edge rejects table equals the oracle (source_file,row_no,case_no,reason)",
       rejects is not None
       and norm_rejects(rejects) == [[x[0], str(x[1]), x[2], x[3]] for x in edge_exp["rejects"]],
       "rows=%d exp=%d" % (len(rejects) - 1 if rejects else -1, len(edge_exp["rejects"])))
    ck("F20", "reconcile", "hidden run leaves no temp artefacts",
       not any(n.endswith(".tmp") or n == ".tmp" or n.endswith(".partial") for n in os.listdir(out_hid)), "")

    for d in _tmp:
        shutil.rmtree(d, ignore_errors=True)
    total = len(_checks)
    passed = sum(1 for _c, _g, ok in _checks if ok)
    sys.stdout.write("SUMMARY|total=%d|passed=%d|failed=%d\n" % (total, passed, total - passed))
    return 0 if passed == total else 1


def main():
    try:
        return _main()
    except Exception as exc:  # a broken submission must still produce a verdict
        ck("Z99", "contract", "verifier completed without crashing on solver output", False,
           "%s: %s" % (type(exc).__name__, exc))
        total = len(_checks)
        passed = sum(1 for _c, _g, ok in _checks if ok)
        sys.stdout.write("SUMMARY|total=%d|passed=%d|failed=%d\n" % (total, passed, total - passed))
        return 1


if __name__ == "__main__":
    sys.exit(main())
