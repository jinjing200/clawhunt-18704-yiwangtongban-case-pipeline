"""Record validation and dimension resolution."""
import re

from . import spec as specmod

REQUIRED = ("case_no", "item_code", "district_code", "accept_date", "source_status")
PATCHABLE = ("item_code", "district_code", "applicant_name", "applicant_id", "phone", "email",
             "accept_date", "finish_date", "source_status", "suspend_days")
NORMALIZED = ("accepted", "in_progress", "awaiting_supplement", "completed", "rejected",
              "cancelled", "void")


def resolve(spec, as_of, fields, dept_code):
    """Validate canonical string fields and resolve item/district/status.

    Returns (row, "", "") on success or (None, reason_code, detail).
    """
    for key in REQUIRED:
        if not str(fields.get(key, "")).strip():
            return None, "missing_required_field", "missing " + key
    accept = specmod.parse_date(fields.get("accept_date"))
    if accept is None:
        return None, "invalid_date", "accept_date"
    finish_raw = str(fields.get("finish_date", "")).strip()
    finish = ""
    if finish_raw:
        finish = specmod.parse_date(finish_raw)
        if finish is None:
            return None, "invalid_date", "finish_date"
    suspend_raw = str(fields.get("suspend_days", "")).strip()
    if suspend_raw == "":
        suspend = 0
    elif re.match(r"^\d+$", suspend_raw):
        suspend = int(suspend_raw)
    else:
        return None, "invalid_suspend_days", "suspend_days"
    recv_raw = str(fields.get("received_at", "")).strip()
    if recv_raw == "":
        received = accept + "T00:00:00"
    else:
        received = specmod.parse_timestamp(recv_raw)
        if received is None:
            return None, "invalid_timestamp", "received_at"
    if dept_code not in spec.depts:
        return None, "unknown_dept", dept_code
    if accept > as_of:
        return None, "after_as_of", ""
    if finish and finish < accept:
        return None, "finish_before_accept", ""
    item, why = spec.item_for(str(fields["item_code"]).strip(), accept, as_of)
    if item is None:
        return None, why, str(fields["item_code"]).strip()
    dist, why = spec.district_for(str(fields["district_code"]).strip(), accept, as_of)
    if dist is None:
        return None, why, str(fields["district_code"]).strip()
    status_word = str(fields["source_status"]).strip()
    normalized = spec.status_map.get(status_word)
    if normalized is None or normalized not in NORMALIZED:
        return None, "unknown_status_word", status_word
    canon = {
        "case_no": str(fields["case_no"]).strip(), "item_code": str(fields["item_code"]).strip(),
        "district_code": str(fields["district_code"]).strip(), "accept_date": accept,
        "finish_date": finish, "suspend_days": str(suspend), "source_status": status_word,
        "received_at": received, "applicant_name": str(fields.get("applicant_name", "")).strip(),
        "applicant_id": str(fields.get("applicant_id", "")).strip(),
        "phone": str(fields.get("phone", "")).strip(), "email": str(fields.get("email", "")).strip(),
    }
    return {"case_no": canon["case_no"], "item": item, "district": dist, "dept_code": dept_code,
            "accept_date": accept, "finish_date": finish, "source_status": status_word,
            "normalized_status": normalized, "suspend_days": suspend, "received_at": received,
            "applicant_name": canon["applicant_name"], "applicant_id": canon["applicant_id"],
            "phone": canon["phone"], "email": canon["email"], "fields": canon,
            "source_file": "", "source_row": 0, "last_correction_id": "", "voided": False}, "", ""
