#!/usr/bin/env python3
"""Independent reference oracle for problem 18704 (tests only; never imported by the solution).

Usage:
    python3 reference.py <input_dir> <out_summary_json> [--as-of YYYY-MM-DD]

Computes the semantic summary required by tests/test_outputs.py: the full expected
cases_master table (29 columns, masked), the sorted rejects list, the corrections audit
trail, the two SCD2 dimension tables, duplicates, reconciliation counts and per-file
accounting.  Stdlib only, python3.9 compatible.
"""
import csv
import hashlib
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import date, timedelta

MASTER_COLS = [
    "case_no", "item_code", "item_name", "item_version", "dept_code", "dept_name",
    "item_dept_code", "item_dept_name", "district_code", "district_name",
    "current_district_code", "current_district_name", "accept_date", "finish_date",
    "source_status", "normalized_status", "committed_days", "day_basis", "suspend_days",
    "due_date", "days_used", "sla_status", "applicant_name_masked", "applicant_id_masked",
    "phone_masked", "email_masked", "last_correction_id", "source_file", "source_row",
]
ITEM_DIM_COLS = ["item_code", "version", "item_name", "dept_code", "dept_name", "committed_days",
                 "day_basis", "warn_days", "retroactive", "valid_from", "valid_to", "is_current"]
DIST_DIM_COLS = ["district_code", "version", "district_name", "parent_code",
                 "valid_from", "valid_to", "is_current"]
AUDIT_COLS = ["correction_id", "target_case_no", "arrived_at", "revision_no", "correction_type",
              "status", "reverses", "reason_code", "source_file", "row_no"]
REJ_COLS = ["source_file", "row_no", "case_no", "reason_code", "detail"]
DUP_COLS = ["case_no", "source_file", "row_no", "received_at", "kept_source_file", "kept_row"]
LATE_COLS = ["case_no", "late_file", "change_type", "fields_changed"]

NORMALIZED = ("accepted", "in_progress", "awaiting_supplement", "completed", "rejected",
              "cancelled", "void")
PATCHABLE = ("item_code", "district_code", "applicant_name", "applicant_id", "phone", "email",
             "accept_date", "finish_date", "source_status", "suspend_days")
CORR_TYPES = ("amend", "reverse", "void")

ALIASES = {
    "case_no": ("case_no", "caseNo", "件号", "case_id"),
    "item_code": ("item_code", "itemCode", "事项代码"),
    "district_code": ("district_code", "district", "区划代码"),
    "applicant_name": ("applicant_name", "name", "申请人"),
    "applicant_id": ("applicant_id", "idNo", "证件号"),
    "phone": ("phone", "mobile", "手机号"),
    "email": ("email", "mail", "邮箱"),
    "accept_date": ("accept_date", "acceptDate", "受理日期"),
    "finish_date": ("finish_date", "finishDate", "办结日期"),
    "source_status": ("source_status", "status", "state", "状态"),
    "suspend_days": ("suspend_days", "suspendDays", "挂起工作日"),
    "received_at": ("received_at", "receivedAt", "上报时间"),
}
ALIAS_TO_CANON = {a: c for c, al in ALIASES.items() for a in al}
CORR_ALIASES = {
    "correction_id": ("correction_id", "correctionId", "修订号"),
    "target_case_no": ("target_case_no", "targetCaseNo", "件号"),
    "revision_no": ("revision_no", "revisionNo", "修订次"),
    "arrived_at": ("arrived_at", "arrivedAt", "到达时间"),
    "correction_type": ("correction_type", "correctionType", "类型"),
    "patch": ("patch", "修订内容"),
}
CORR_ALIAS_TO_CANON = {a: c for c, al in CORR_ALIASES.items() for a in al}

REASONS = ("bad_row", "missing_required_field", "invalid_date", "invalid_suspend_days",
           "invalid_timestamp", "unknown_dept", "finish_before_accept", "unknown_item_code",
           "no_applicable_item_version", "unknown_district", "no_applicable_district_version",
           "district_merge_unresolved", "unknown_status_word", "accept_after_as_of", "correction_target_not_found",
           "duplicate_correction", "reverse_without_target", "case_voided",
           "patch_forbidden_field", "bad_correction_row")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_date(s):
    if s is None:
        return None
    s = str(s).strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", s)
    if not m:
        m = re.match(r"^(\d{4})/(\d{2})/(\d{2})$", s)
    if not m:
        m = re.match(r"^(\d{4})(\d{2})(\d{2})$", s)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
    except ValueError:
        return None


def parse_ts(s):
    if s is None:
        return None
    s = str(s).strip().replace(" ", "T")
    m = re.match(r"^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})$", s)
    if not m or parse_date(m.group(1)) is None:
        return None
    hh, mm, ss = [int(x) for x in m.group(2).split(":")]
    if hh > 23 or mm > 59 or ss > 59:
        return None
    return m.group(1) + "T" + m.group(2)


def read_csv_dicts(path):
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8", newline="") as fh:
        return [dict(r) for r in csv.DictReader(fh)]


def load_spec(input_dir):
    spec = os.path.join(input_dir, "spec")
    items = []
    for r in read_csv_dicts(os.path.join(spec, "items.csv")):
        items.append({
            "item_code": r["item_code"].strip(), "version": int(r["version"]),
            "item_name": r["item_name"].strip(), "dept_code": r["dept_code"].strip(),
            "committed_days": int(r["committed_days"]), "day_basis": r["day_basis"].strip(),
            "warn_days": int(r["warn_days"]),
            "effective_from": r["effective_from"].strip(),
            "effective_to": r["effective_to"].strip(),
            "retroactive": int(r["retroactive"]),
        })
    districts = []
    for r in read_csv_dicts(os.path.join(spec, "districts.csv")):
        districts.append({
            "district_code": r["district_code"].strip(), "version": int(r["version"]),
            "district_name": r["district_name"].strip(), "parent_code": r["parent_code"].strip(),
            "effective_from": r["effective_from"].strip(),
            "effective_to": r["effective_to"].strip(),
        })
    merges = []
    for r in read_csv_dicts(os.path.join(spec, "district_merge.csv")):
        merges.append({"old_code": r["old_code"].strip(), "new_code": r["new_code"].strip(),
                       "effective_from": r["effective_from"].strip()})
    depts = {}
    for r in read_csv_dicts(os.path.join(spec, "depts.csv")):
        depts[r["dept_code"].strip()] = r["dept_name"].strip()
    status_map = {}
    for r in read_csv_dicts(os.path.join(spec, "status_map.csv")):
        status_map[r["source_status"].strip()] = r["normalized_status"].strip()
    calendar = {}
    for r in read_csv_dicts(os.path.join(spec, "calendar.csv")):
        dt = r["date"].strip()
        if r["day_type"].strip() in ("workday", "holiday"):
            calendar[dt] = r["day_type"].strip()
    with open(os.path.join(spec, "masking.json"), encoding="utf-8") as fh:
        masking = json.load(fh)
    as_of = None
    p = os.path.join(spec, "as_of.txt")
    if os.path.isfile(p):
        with open(p, encoding="utf-8") as fh:
            as_of = parse_date(fh.read().strip())
    return {"items": items, "districts": districts, "merges": merges, "depts": depts,
            "status_map": status_map, "calendar": calendar, "masking": masking, "as_of": as_of}


class WorkCal:
    """Working-day calendar with a prefix index over [start, end] for O(1) counting."""

    def __init__(self, overrides, start="2013-01-01", end="2028-12-31"):
        self.ov = overrides
        self.start = date.fromisoformat(start)
        self.end = date.fromisoformat(end)
        self.prefix = [0]
        d = self.start
        while d <= self.end:
            self.prefix.append(self.prefix[-1] + (1 if self.is_workday(d) else 0))
            d = d + timedelta(days=1)

    def is_workday(self, d):
        iso = d.isoformat()
        if iso in self.ov:
            return self.ov[iso] == "workday"
        return d.weekday() < 5

    def add_days(self, start_iso, n, basis):
        d = date.fromisoformat(start_iso)
        if basis == "calendar":
            return (d + timedelta(days=n)).isoformat()
        left = n
        while left > 0:
            d = d + timedelta(days=1)
            if self.is_workday(d):
                left -= 1
        return d.isoformat()

    def count(self, a_iso, b_iso):
        """Number of working days in (a, b]; negative when b < a."""
        a = date.fromisoformat(a_iso)
        b = date.fromisoformat(b_iso)
        sign = 1
        if b < a:
            a, b, sign = b, a, -1
        ia = (a - self.start).days + 1
        ib = (b - self.start).days + 1
        return sign * (self.prefix[ib] - self.prefix[ia])


def mask_value(value, rule, mchar):
    v = "" if value is None else str(value)
    if v == "":
        return ""
    op = rule.get("op")
    if op == "keep_first":
        k, t = int(rule["keep"]), int(rule["tail"])
        return v[:k] + mchar * t if len(v) > k else v
    if op == "keep_edges":
        p, s = int(rule["prefix"]), int(rule["suffix"])
        if len(v) <= p + s:
            return mchar * len(v)
        return v[:p] + mchar * (len(v) - p - s) + (v[-s:] if s else "")
    if op == "email_local":
        if "@" not in v:
            return mchar * len(v)
        local, dom = v.split("@", 1)
        k, n = int(rule["keep_local_first"]), int(rule["local_mask_len"])
        return local[:k] + mchar * n + "@" + dom
    raise ValueError("unknown mask op %r" % op)


def read_delimited(path, delimiter):
    out = []
    with open(path, encoding="utf-8", newline="") as fh:
        rd = csv.reader(fh, delimiter=delimiter)
        header = None
        prev = 0
        for row in rd:
            start = prev + 1
            prev = rd.line_num
            if header is None:
                header = [c.strip() for c in row]
                continue
            if not row or all(c.strip() == "" for c in row):
                continue
            out.append((start, header, row))
    return out


def canon_from_pairs(pairs, alias_map):
    rec = {}
    for k, v in pairs:
        if k is None:
            continue
        key = str(k).strip()
        c = alias_map.get(key)
        if c is not None and c not in rec:
            rec[c] = "" if v is None else str(v).strip()
    return rec


def read_events_file(path):
    """Return (records, bad) where records = [(row_no, raw_dict)] and bad = [(row_no, reason, detail)]."""
    ext = os.path.splitext(path)[1].lower()
    recs, bad = [], []
    if ext == ".jsonl":
        with open(path, encoding="utf-8", errors="replace") as fh:
            for i, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    bad.append((i, "bad_row", "json parse error"))
                    continue
                if not isinstance(obj, dict):
                    bad.append((i, "bad_row", "json line is not an object"))
                    continue
                recs.append((i, canon_from_pairs(obj.items(), ALIAS_TO_CANON)))
    elif ext in (".csv", ".tsv", ".psv"):
        delim = {".csv": ",", ".tsv": "\t", ".psv": "|"}[ext]
        for row_no, header, row in read_delimited(path, delim):
            if len(row) != len(header):
                bad.append((row_no, "bad_row", "column count %d != header %d" % (len(row), len(header))))
                continue
            recs.append((row_no, canon_from_pairs(zip(header, row), ALIAS_TO_CANON)))
    elif ext == ".xml":
        try:
            tree = ET.parse(path)
        except ET.ParseError:
            bad.append((0, "bad_row", "xml parse error"))
            return recs, bad
        root = tree.getroot()
        for i, el in enumerate(root.iter("case"), 1):
            pairs = list(el.attrib.items())
            for child in el:
                pairs.append((child.tag, child.text if child.text is not None else ""))
            recs.append((i, canon_from_pairs(pairs, ALIAS_TO_CANON)))
    return recs, bad


def read_corrections_file(path):
    ext = os.path.splitext(path)[1].lower()
    recs, bad = [], []
    if ext == ".jsonl":
        with open(path, encoding="utf-8", errors="replace") as fh:
            for i, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    bad.append((i, "bad_correction_row", "json parse error"))
                    continue
                if not isinstance(obj, dict):
                    bad.append((i, "bad_correction_row", "json line is not an object"))
                    continue
                patch = obj.get("patch", {})
                recs.append((i, canon_from_pairs(
                    [(k, json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v)
                     for k, v in obj.items()], CORR_ALIAS_TO_CANON)))
    elif ext in (".csv", ".tsv", ".psv"):
        delim = {".csv": ",", ".tsv": "\t", ".psv": "|"}[ext]
        for row_no, header, row in read_delimited(path, delim):
            if len(row) != len(header):
                bad.append((row_no, "bad_correction_row", "column count mismatch"))
                continue
            recs.append((row_no, canon_from_pairs(zip(header, row), CORR_ALIAS_TO_CANON)))
    return recs, bad


def item_resolve(spec, item_code, accept_date, as_of):
    rows = [r for r in spec["items"] if r["item_code"] == item_code]
    if not rows:
        return None, "unknown_item_code"
    app = [r for r in rows if r["effective_from"] <= accept_date
           and (r["effective_to"] == "" or accept_date <= r["effective_to"])]
    if not app:
        return None, "no_applicable_item_version"
    base = max(app, key=lambda r: (r["effective_from"], r["version"]))
    retro = [r for r in rows if r["retroactive"] == 1 and r["effective_from"] <= as_of
             and (r["effective_from"], r["version"]) > (base["effective_from"], base["version"])]
    if retro:
        base = max(retro, key=lambda r: (r["effective_from"], r["version"]))
    return base, ""


def district_resolve(spec, code, accept_date, as_of):
    by_code = {}
    for r in spec["districts"]:
        by_code.setdefault(r["district_code"], []).append(r)
    if code not in by_code:
        return None, "unknown_district"
    app = [r for r in by_code[code] if r["effective_from"] <= accept_date
           and (r["effective_to"] == "" or accept_date <= r["effective_to"])]
    if not app:
        return None, "no_applicable_district_version"
    acc = max(app, key=lambda r: (r["effective_from"], r["version"]))
    cur = code
    for _ in range(5):
        ms = [m for m in spec["merges"] if m["old_code"] == cur and m["effective_from"] <= as_of]
        if not ms:
            break
        cur = max(ms, key=lambda m: m["effective_from"])["new_code"]
    rows = by_code.get(cur)
    if not rows:
        return None, "district_merge_unresolved"
    capp = [r for r in rows if r["effective_from"] <= as_of
            and (r["effective_to"] == "" or as_of <= r["effective_to"])]
    if not capp:
        return None, "district_merge_unresolved"
    cv = max(capp, key=lambda r: (r["effective_from"], r["version"]))
    return {"accept_code": acc["district_code"], "accept_name": acc["district_name"],
            "current_code": cur, "current_name": cv["district_name"]}, ""


def validate_and_resolve(spec, as_of, f, dept_code):
    """f is the canonical raw field dict.  Returns (resolved, reason, detail)."""
    for k in ("case_no", "item_code", "district_code", "accept_date", "source_status"):
        if not str(f.get(k, "")).strip():
            return None, "missing_required_field", "missing " + k
    ad = parse_date(f.get("accept_date"))
    if ad is None:
        return None, "invalid_date", "accept_date"
    fd_raw = str(f.get("finish_date", "")).strip()
    fd = ""
    if fd_raw:
        fd = parse_date(fd_raw)
        if fd is None:
            return None, "invalid_date", "finish_date"
    sd_raw = str(f.get("suspend_days", "")).strip()
    if sd_raw == "":
        sd = 0
    else:
        if not re.match(r"^\d+$", sd_raw):
            return None, "invalid_suspend_days", "suspend_days"
        sd = int(sd_raw)
    ra_raw = str(f.get("received_at", "")).strip()
    if ra_raw == "":
        ra = ad + "T00:00:00"
    else:
        ra = parse_ts(ra_raw)
        if ra is None:
            return None, "invalid_timestamp", "received_at"
    if dept_code not in spec["depts"]:
        return None, "unknown_dept", dept_code
    if ad > as_of:
        return None, "after_as_of", ""
    if fd and fd < ad:
        return None, "finish_before_accept", ""
    item, why = item_resolve(spec, f["item_code"].strip(), ad, as_of)
    if item is None:
        return None, why, f["item_code"].strip()
    dist, why = district_resolve(spec, f["district_code"].strip(), ad, as_of)
    if dist is None:
        return None, why, f["district_code"].strip()
    st = f["source_status"].strip()
    if st not in spec["status_map"]:
        return None, "unknown_status_word", st
    norm = spec["status_map"][st]
    if norm not in NORMALIZED:
        return None, "unknown_status_word", st
    canon = {"case_no": f["case_no"].strip(), "item_code": f["item_code"].strip(),
             "district_code": f["district_code"].strip(), "accept_date": ad, "finish_date": fd,
             "suspend_days": str(sd), "source_status": st, "received_at": ra,
             "applicant_name": str(f.get("applicant_name", "")).strip(),
             "applicant_id": str(f.get("applicant_id", "")).strip(),
             "phone": str(f.get("phone", "")).strip(), "email": str(f.get("email", "")).strip()}
    return {"case_no": f["case_no"].strip(), "item": item, "district": dist, "dept_code": dept_code,
            "fields": canon,
            "accept_date": ad, "finish_date": fd, "source_status": st, "normalized_status": norm,
            "suspend_days": sd, "received_at": ra,
            "applicant_name": str(f.get("applicant_name", "")).strip(),
            "applicant_id": str(f.get("applicant_id", "")).strip(),
            "phone": str(f.get("phone", "")).strip(),
            "email": str(f.get("email", "")).strip()}, "", ""


def sla_fields(spec, as_of, r, wc):
    item = r["item"]
    basis = item["day_basis"]
    due = wc.add_days(r["accept_date"], item["committed_days"] + r["suspend_days"], basis)
    ref = r["finish_date"] if r["finish_date"] else as_of
    if basis == "calendar":
        used = (date.fromisoformat(ref) - date.fromisoformat(r["accept_date"])).days - r["suspend_days"]
    else:
        used = wc.count(r["accept_date"], ref) - r["suspend_days"]
    if r["normalized_status"] == "void":
        status = "void"
    elif r["finish_date"]:
        status = "closed_on_time" if r["finish_date"] <= due else "closed_overdue"
    elif as_of > due:
        status = "overdue"
    else:
        rem = wc.count(as_of, due) if basis == "workday" else (date.fromisoformat(due) - date.fromisoformat(as_of)).days
        status = "warning" if rem <= item["warn_days"] else "normal"
    return due, str(used), status


def compute(input_dir, as_of=None):
    spec = load_spec(input_dir)
    if as_of is None:
        as_of = spec["as_of"]
    as_of = parse_date(as_of)

    files = []
    for sub, kind in (("spec", "spec"), ("events", "events"), ("corrections", "corrections")):
        base = os.path.join(input_dir, sub)
        for root, _dirs, names in os.walk(base):
            for n in sorted(names):
                if n.startswith("."):
                    continue
                p = os.path.join(root, n)
                rel = os.path.relpath(p, input_dir).replace(os.sep, "/")
                files.append({"file": rel, "kind": kind, "abs": p, "sha256": sha256_file(p)})
    files.sort(key=lambda x: x["file"])

    # duplicate whole input files (same sha256): keep the first by relpath
    seen_sha = {}
    for f in files:
        if f["kind"] == "spec":
            f["duplicate_of"] = ""
            continue
        if f["sha256"] in seen_sha:
            f["duplicate_of"] = seen_sha[f["sha256"]]
        else:
            seen_sha[f["sha256"]] = f["file"]
            f["duplicate_of"] = ""

    rejects = []
    candidates = []
    corr_raw = []
    for f in files:
        f["records"] = 0
        f["into_master"] = 0
        f["rejected"] = 0
        f["deduped"] = 0
        f["after_as_of"] = 0
        if f["duplicate_of"] or f["kind"] == "spec":
            continue
        ext = os.path.splitext(f["file"])[1].lower()
        if ext not in (".jsonl", ".csv", ".tsv", ".psv", ".xml"):
            continue
        dept = os.path.basename(f["file"]).split("_")[0]
        if f["kind"] == "events":
            recs, bad = read_events_file(f["abs"])
            for row_no, why, detail in bad:
                rejects.append([f["file"], row_no, "", why, detail])
                f["rejected"] += 1
            f["records"] += len(bad)
            for row_no, raw in recs:
                f["records"] += 1
                res, why, detail = validate_and_resolve(spec, as_of, raw, dept)
                if res is None:
                    if why == "after_as_of":
                        f["after_as_of"] += 1
                    else:
                        f["rejected"] += 1
                        rejects.append([f["file"], row_no, raw.get("case_no", ""), why, detail])
                    continue
                res["source_file"] = f["file"]
                res["source_row"] = row_no
                candidates.append(res)
        else:
            recs, bad = read_corrections_file(f["abs"])
            for row_no, why, detail in bad:
                rejects.append([f["file"], row_no, "", why, detail])
                f["rejected"] += 1
            f["records"] += len(bad)
            for row_no, raw in recs:
                f["records"] += 1
                corr_raw.append((f["file"], row_no, raw))

    # dedupe candidates by case_no, keep max (received_at, source_file, source_row)
    by_case = {}
    dups = []
    for c in candidates:
        key = c["case_no"]
        if key not in by_case:
            by_case[key] = c
        else:
            old = by_case[key]
            if (c["received_at"], c["source_file"], c["source_row"]) > (old["received_at"], old["source_file"], old["source_row"]):
                dups.append([old["case_no"], old["source_file"], old["source_row"], old["received_at"], c["source_file"], c["source_row"]])
                by_case[key] = c
            else:
                dups.append([c["case_no"], c["source_file"], c["source_row"], c["received_at"], old["source_file"], old["source_row"]])
    for d in dups:
        for f in files:
            if f["file"] == d[1]:
                f["deduped"] += 1
    for f in files:
        for c in by_case.values():
            if c["source_file"] == f["file"]:
                f["into_master"] += 1

    master = dict(by_case)  # case_no -> resolved dict
    for r in master.values():
        r["last_correction_id"] = ""
        r["voided"] = False

    # corrections in (arrived_at, revision_no, correction_id) order
    corr_rows = []
    for rel, row_no, raw in corr_raw:
        cid = str(raw.get("correction_id", "")).strip()
        tgt = str(raw.get("target_case_no", "")).strip()
        arr = parse_ts(raw.get("arrived_at"))
        rev_raw = str(raw.get("revision_no", "")).strip()
        ctype = str(raw.get("correction_type", "")).strip().lower()
        patch_raw = str(raw.get("patch", "")).strip()
        patch = {}
        patch_err = ""
        if patch_raw:
            try:
                patch = json.loads(patch_raw)
                if not isinstance(patch, dict):
                    patch, patch_err = {}, "patch is not an object"
            except ValueError:
                patch, patch_err = {}, "patch json parse error"
        corr_rows.append({"cid": cid, "tgt": tgt, "arrived": arr or "", "rev": rev_raw,
                          "ctype": ctype, "patch": patch, "patch_err": patch_err,
                          "source_file": rel, "row_no": row_no, "raw_patch": patch_raw})
    corr_rows.sort(key=lambda c: (c["arrived"], c["rev"], c["cid"], c["source_file"], c["row_no"]))

    audit = []
    seen_cid = set()
    stacks = {}
    for c in corr_rows:
        def rej(reason, detail=""):
            audit.append([c["cid"], c["tgt"], c["arrived"], c["rev"], c["ctype"], "rejected", "",
                          reason, c["source_file"], c["row_no"]])
            rejects.append([c["source_file"], c["row_no"], c["tgt"], reason, detail])
            for f in files:
                if f["file"] == c["source_file"]:
                    f["rejected"] += 1
        if not c["cid"] or not c["tgt"] or not c["arrived"] or c["ctype"] not in CORR_TYPES or c["patch_err"] or not re.match(r"^\d+$", c["rev"] or ""):
            rej("bad_correction_row", "invalid correction row")
            continue
        if c["cid"] in seen_cid:
            rej("duplicate_correction", "duplicate correction_id")
            continue
        seen_cid.add(c["cid"])
        if c["tgt"] not in master:
            rej("correction_target_not_found", "no such case")
            continue
        r = master[c["tgt"]]
        if r["voided"]:
            rej("case_voided", "case already voided")
            continue
        if c["ctype"] == "amend":
            bad_field = sorted(k for k in c["patch"].keys() if k not in PATCHABLE)
            if bad_field:
                rej("patch_forbidden_field", ",".join(bad_field))
                continue
            fields = dict(r["fields"])
            for k, v in c["patch"].items():
                fields[k] = "" if v is None else str(v).strip()
            res, why, detail = validate_and_resolve(spec, as_of, fields, r["dept_code"])
            if res is None:
                rej("accept_after_as_of" if why == "after_as_of" else why, detail)
                continue
            res["source_file"] = r["source_file"]
            res["source_row"] = r["source_row"]
            res["last_correction_id"] = c["cid"]
            res["voided"] = False
            master[c["tgt"]] = res
            stacks.setdefault(c["tgt"], []).append((c["cid"], dict(r)))
            audit.append([c["cid"], c["tgt"], c["arrived"], c["rev"], c["ctype"], "valid", "", "",
                          c["source_file"], c["row_no"]])
        elif c["ctype"] == "reverse":
            st = stacks.get(c["tgt"]) or []
            if not st:
                rej("reverse_without_target", "no valid amend to reverse")
                continue
            prev_cid, prev_state = st.pop()
            prev_state["last_correction_id"] = c["cid"]
            master[c["tgt"]] = prev_state
            for a in audit:
                if a[0] == prev_cid and a[5] == "valid":
                    a[5] = "invalid"
                    break
            audit.append([c["cid"], c["tgt"], c["arrived"], c["rev"], c["ctype"], "valid", prev_cid,
                          "", c["source_file"], c["row_no"]])
        else:  # void
            r["voided"] = True
            r["normalized_status"] = "void"
            r["last_correction_id"] = c["cid"]
            audit.append([c["cid"], c["tgt"], c["arrived"], c["rev"], c["ctype"], "valid", "",
                          "", c["source_file"], c["row_no"]])

    rows = []
    wc = WorkCal(spec["calendar"])
    mchar = spec["masking"].get("mask_char", "*")
    rules = spec["masking"].get("rules", {})
    for cn in sorted(master.keys()):
        r = master[cn]
        due, used, sla = sla_fields(spec, as_of, r, wc)
        item = r["item"]
        dist = r["district"]
        rows.append([
            cn, item["item_code"], item["item_name"], str(item["version"]), r["dept_code"],
            spec["depts"][r["dept_code"]], item["dept_code"], spec["depts"].get(item["dept_code"], ""),
            dist["accept_code"], dist["accept_name"], dist["current_code"], dist["current_name"],
            r["accept_date"], r["finish_date"], r["source_status"], r["normalized_status"],
            str(item["committed_days"]), item["day_basis"], str(r["suspend_days"]), due, used, sla,
            mask_value(r["applicant_name"], rules.get("applicant_name", {"op": "keep_first", "keep": 1, "tail": 2}), mchar),
            mask_value(r["applicant_id"], rules.get("applicant_id", {"op": "keep_edges", "prefix": 4, "suffix": 2}), mchar),
            mask_value(r["phone"], rules.get("phone", {"op": "keep_edges", "prefix": 3, "suffix": 4}), mchar),
            mask_value(r["email"], rules.get("email", {"op": "email_local", "keep_local_first": 2, "local_mask_len": 3}), mchar),
            r["last_correction_id"], r["source_file"], str(r["source_row"]),
        ])

    # SCD2 dims
    item_dim = []
    for code in sorted(set(i["item_code"] for i in spec["items"])):
        vs = sorted([i for i in spec["items"] if i["item_code"] == code],
                    key=lambda i: (i["effective_from"], i["version"]))
        for idx, v in enumerate(vs):
            if v["effective_to"]:
                valid_to = v["effective_to"]
            elif idx + 1 < len(vs):
                valid_to = (date.fromisoformat(vs[idx + 1]["effective_from"]) - timedelta(days=1)).isoformat()
            else:
                valid_to = ""
            cur = "1" if (v["effective_from"] <= as_of and (valid_to == "" or as_of <= valid_to)) else "0"
            item_dim.append([v["item_code"], str(v["version"]), v["item_name"], v["dept_code"],
                             spec["depts"].get(v["dept_code"], ""), str(v["committed_days"]),
                             v["day_basis"], str(v["warn_days"]), str(v["retroactive"]),
                             v["effective_from"], valid_to, cur])
    dist_dim = []
    for code in sorted(set(d["district_code"] for d in spec["districts"])):
        vs = sorted([d for d in spec["districts"] if d["district_code"] == code],
                    key=lambda d: (d["effective_from"], d["version"]))
        for idx, v in enumerate(vs):
            if v["effective_to"]:
                valid_to = v["effective_to"]
            elif idx + 1 < len(vs):
                valid_to = (date.fromisoformat(vs[idx + 1]["effective_from"]) - timedelta(days=1)).isoformat()
            else:
                valid_to = ""
            cur = "1" if (v["effective_from"] <= as_of and (valid_to == "" or as_of <= valid_to)) else "0"
            dist_dim.append([v["district_code"], str(v["version"]), v["district_name"],
                             v["parent_code"], v["effective_from"], valid_to, cur])

    rejects.sort(key=lambda r: (r[0], r[1], r[3]))
    audit.sort(key=lambda a: (a[2], a[3], a[0]))
    dups.sort(key=lambda d: (d[0], d[1], d[2]))

    counts = {
        "records_total": sum(f["records"] for f in files if f["kind"] == "events"),
        "records_deduped": sum(f["deduped"] for f in files if f["kind"] == "events"),
        "records_after_as_of": sum(f["after_as_of"] for f in files if f["kind"] == "events"),
        "records_rejected": sum(f["rejected"] for f in files if f["kind"] == "events"),
        "cases_master": len(rows),
        "cases_closed": sum(1 for r in rows if r[13] and r[15] != "void"),
        "cases_open": sum(1 for r in rows if not r[13] and r[15] != "void"),
        "cases_voided": sum(1 for r in rows if r[15] == "void"),
        "cases_with_corrections": sum(1 for r in rows if r[26]),
        "corrections_total": sum(f["records"] for f in files if f["kind"] == "corrections"),
        "corrections_valid": sum(1 for a in audit if a[5] == "valid"),
        "corrections_invalid": sum(1 for a in audit if a[5] == "invalid"),
        "corrections_rejected": sum(1 for a in audit if a[5] == "rejected"),
    }
    by_sla, by_status, reason_counts = {}, {}, {}
    for r in rows:
        by_sla[r[21]] = by_sla.get(r[21], 0) + 1
        by_status[r[15]] = by_status.get(r[15], 0) + 1
    for r in rejects:
        reason_counts[r[3]] = reason_counts.get(r[3], 0) + 1
    conservation = {
        "records_total": counts["records_total"],
        "sum_components": counts["records_deduped"] + counts["records_after_as_of"]
        + counts["records_rejected"] + counts["cases_master"],
    }
    conservation["ok"] = conservation["records_total"] == conservation["sum_components"]
    files_out = [{"file": f["file"], "kind": f["kind"], "sha256": f["sha256"], "records": f["records"],
                  "into_master": f["into_master"], "rejected": f["rejected"], "deduped": f["deduped"],
                  "after_as_of": f["after_as_of"], "duplicate_of": f["duplicate_of"]} for f in files]
    return {
        "as_of": as_of,
        "master_cols": MASTER_COLS, "master": rows,
        "rejects": [[r[0], r[1], r[2], r[3]] for r in rejects],
        "reject_cols": REJ_COLS,
        "audit": audit, "audit_cols": AUDIT_COLS,
        "dims": {"items": item_dim, "districts": dist_dim,
                 "item_cols": ITEM_DIM_COLS, "district_cols": DIST_DIM_COLS},
        "duplicates": dups, "duplicate_cols": DUP_COLS,
        "counts": counts, "by_sla": by_sla, "by_status": by_status,
        "reason_counts": reason_counts, "conservation": conservation,
        "files": files_out,
    }


def main():
    args = [a for a in sys.argv[1:]]
    as_of = None
    if "--as-of" in args:
        i = args.index("--as-of")
        as_of = args[i + 1]
        del args[i:i + 2]
    res = compute(args[0], as_of)
    with open(args[1], "w", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=1, sort_keys=True)
    print("oracle: as_of=%s master=%d rejects=%d audit=%d" % (res["as_of"], len(res["master"]),
                                                              len(res["rejects"]), len(res["audit"])))


if __name__ == "__main__":
    main()
