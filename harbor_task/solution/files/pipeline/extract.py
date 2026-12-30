"""Input discovery and multi-format readers (jsonl / csv / tsv / psv / xml)."""
import csv
import hashlib
import json
import os
import xml.etree.ElementTree as ET

KNOWN_EXT = (".jsonl", ".csv", ".tsv", ".psv", ".xml")

CASE_ALIASES = {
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
CORR_ALIASES = {
    "correction_id": ("correction_id", "correctionId", "修订号"),
    "target_case_no": ("target_case_no", "targetCaseNo", "件号"),
    "revision_no": ("revision_no", "revisionNo", "修订次"),
    "arrived_at": ("arrived_at", "arrivedAt", "到达时间"),
    "correction_type": ("correction_type", "correctionType", "类型"),
    "patch": ("patch", "修订内容"),
}
CASE_LOOKUP = {a: c for c, al in CASE_ALIASES.items() for a in al}
CORR_LOOKUP = {a: c for c, al in CORR_ALIASES.items() for a in al}


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def discover(input_dir):
    """Return spec/events/corrections files as dicts sorted by relative path."""
    found = []
    for sub, kind in (("spec", "spec"), ("events", "events"), ("corrections", "corrections")):
        root_dir = os.path.join(input_dir, sub)
        if not os.path.isdir(root_dir):
            continue
        for base, _dirs, names in os.walk(root_dir):
            for name in names:
                if name.startswith("."):
                    continue
                full = os.path.join(base, name)
                rel = os.path.relpath(full, input_dir).replace(os.sep, "/")
                found.append({"file": rel, "kind": kind, "path": full, "sha256": sha256_of(full)})
    found.sort(key=lambda f: f["file"])
    return found


def _pairs_to_record(pairs, lookup):
    rec = {}
    for key, val in pairs:
        if key is None:
            continue
        canon = lookup.get(str(key).strip())
        if canon is not None and canon not in rec:
            rec[canon] = "" if val is None else str(val).strip()
    return rec


def _delimited(path, delim):
    """Yield (start_line, header, row) for every non-blank data row."""
    with open(path, encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh, delimiter=delim)
        header = None
        prev_end = 0
        for row in reader:
            start = prev_end + 1
            prev_end = reader.line_num
            if header is None:
                header = [c.strip() for c in row]
                continue
            if not row or all(not c.strip() for c in row):
                continue
            yield start, header, row


def read_events(path):
    """Return (records, bad) -> records [(row_no, dict)], bad [(row_no, reason, detail)]."""
    ext = os.path.splitext(path)[1].lower()
    records, bad = [], []
    if ext == ".jsonl":
        with open(path, encoding="utf-8", errors="replace") as fh:
            for lineno, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    bad.append((lineno, "bad_row", "invalid json"))
                    continue
                if not isinstance(obj, dict):
                    bad.append((lineno, "bad_row", "json value is not an object"))
                    continue
                records.append((lineno, _pairs_to_record(obj.items(), CASE_LOOKUP)))
    elif ext in (".csv", ".tsv", ".psv"):
        delim = {".csv": ",", ".tsv": "\t", ".psv": "|"}[ext]
        for row_no, header, row in _delimited(path, delim):
            if len(row) != len(header):
                bad.append((row_no, "bad_row", "column count mismatch"))
                continue
            records.append((row_no, _pairs_to_record(zip(header, row), CASE_LOOKUP)))
    elif ext == ".xml":
        try:
            tree = ET.parse(path)
        except ET.ParseError:
            bad.append((0, "bad_row", "invalid xml"))
            return records, bad
        for idx, el in enumerate(tree.getroot().iter("case"), 1):
            pairs = list(el.attrib.items())
            for child in el:
                pairs.append((child.tag, child.text if child.text is not None else ""))
            records.append((idx, _pairs_to_record(pairs, CASE_LOOKUP)))
    return records, bad


def read_corrections(path):
    ext = os.path.splitext(path)[1].lower()
    records, bad = [], []
    if ext == ".jsonl":
        with open(path, encoding="utf-8", errors="replace") as fh:
            for lineno, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    bad.append((lineno, "bad_correction_row", "invalid json"))
                    continue
                if not isinstance(obj, dict):
                    bad.append((lineno, "bad_correction_row", "json value is not an object"))
                    continue
                flat = []
                for k, v in obj.items():
                    if isinstance(v, (dict, list)):
                        v = json.dumps(v, ensure_ascii=False)
                    flat.append((k, v))
                records.append((lineno, _pairs_to_record(flat, CORR_LOOKUP)))
    elif ext in (".csv", ".tsv", ".psv"):
        delim = {".csv": ",", ".tsv": "\t", ".psv": "|"}[ext]
        for row_no, header, row in _delimited(path, delim):
            if len(row) != len(header):
                bad.append((row_no, "bad_correction_row", "column count mismatch"))
                continue
            records.append((row_no, _pairs_to_record(zip(header, row), CORR_LOOKUP)))
    return records, bad
