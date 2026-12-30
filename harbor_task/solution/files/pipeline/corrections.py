"""Correction trail: amend / reverse / void applied in arrival order."""
import json
import re

from . import normalize
from . import spec as specmod

TYPES = ("amend", "reverse", "void")


def parse_rows(records):
    """Turn raw correction dicts into ordered work items."""
    items = []
    for rel, row_no, raw in records:
        patch, patch_err = {}, ""
        text = str(raw.get("patch", "")).strip()
        if text:
            try:
                patch = json.loads(text)
                if not isinstance(patch, dict):
                    patch, patch_err = {}, "patch is not an object"
            except ValueError:
                patch, patch_err = {}, "patch json error"
        items.append({
            "cid": str(raw.get("correction_id", "")).strip(),
            "target": str(raw.get("target_case_no", "")).strip(),
            "revision": str(raw.get("revision_no", "")).strip(),
            "arrived": specmod.parse_timestamp(raw.get("arrived_at")) or "",
            "ctype": str(raw.get("correction_type", "")).strip().lower(),
            "patch": patch, "patch_err": patch_err,
            "source_file": rel, "row_no": row_no,
        })
    items.sort(key=lambda c: (c["arrived"], c["revision"], c["cid"], c["source_file"], c["row_no"]))
    return items


def apply(spec, as_of, master, items):
    """Mutate master in place; return (audit_rows, rejects, per_file_rejected)."""
    audit, rejects, per_file = [], [], {}
    seen = set()
    stack = {}

    def rejected(item, reason, detail=""):
        audit.append([item["cid"], item["target"], item["arrived"], item["revision"], item["ctype"],
                      "rejected", "", reason, item["source_file"], item["row_no"]])
        rejects.append([item["source_file"], item["row_no"], item["target"], reason, detail])
        per_file[item["source_file"]] = per_file.get(item["source_file"], 0) + 1

    for item in items:
        cid, target, ctype = item["cid"], item["target"], item["ctype"]
        if (not cid or not target or not item["arrived"] or ctype not in TYPES
                or item["patch_err"] or not re.match(r"^\d+$", item["revision"] or "")):
            rejected(item, "bad_correction_row", "invalid correction row")
            continue
        if cid in seen:
            rejected(item, "duplicate_correction", "duplicate correction_id")
            continue
        seen.add(cid)
        if target not in master:
            rejected(item, "correction_target_not_found", "no such case")
            continue
        row = master[target]
        if row["voided"]:
            rejected(item, "case_voided", "case already voided")
            continue
        if ctype == "amend":
            forbidden = sorted(k for k in item["patch"] if k not in normalize.PATCHABLE)
            if forbidden:
                rejected(item, "patch_forbidden_field", ",".join(forbidden))
                continue
            fields = dict(row["fields"])
            for key, val in item["patch"].items():
                fields[key] = "" if val is None else str(val).strip()
            new_row, why, detail = normalize.resolve(spec, as_of, fields, row["dept_code"])
            if new_row is None:
                rejected(item, "accept_after_as_of" if why == "after_as_of" else why, detail)
                continue
            new_row["source_file"] = row["source_file"]
            new_row["source_row"] = row["source_row"]
            new_row["last_correction_id"] = cid
            stack.setdefault(target, []).append((cid, row))
            master[target] = new_row
            audit.append([cid, target, item["arrived"], item["revision"], ctype, "valid", "", "",
                          item["source_file"], item["row_no"]])
        elif ctype == "reverse":
            pending = stack.get(target) or []
            if not pending:
                rejected(item, "reverse_without_target", "no valid amend to reverse")
                continue
            prev_cid, prev_row = pending.pop()
            prev_row["last_correction_id"] = cid
            master[target] = prev_row
            for entry in audit:
                if entry[0] == prev_cid and entry[5] == "valid":
                    entry[5] = "invalid"
                    break
            audit.append([cid, target, item["arrived"], item["revision"], ctype, "valid", prev_cid, "",
                          item["source_file"], item["row_no"]])
        else:
            row["voided"] = True
            row["normalized_status"] = "void"
            row["last_correction_id"] = cid
            audit.append([cid, target, item["arrived"], item["revision"], ctype, "valid", "", "",
                          item["source_file"], item["row_no"]])
    return audit, rejects, per_file
