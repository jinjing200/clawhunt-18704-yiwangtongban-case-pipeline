"""Deterministic, atomic output writers."""
import csv
import io
import json
import os
import shutil

MASTER_COLS = [
    "case_no", "item_code", "item_name", "item_version", "dept_code", "dept_name",
    "item_dept_code", "item_dept_name", "district_code", "district_name",
    "current_district_code", "current_district_name", "accept_date", "finish_date",
    "source_status", "normalized_status", "committed_days", "day_basis", "suspend_days",
    "due_date", "days_used", "sla_status", "applicant_name_masked", "applicant_id_masked",
    "phone_masked", "email_masked", "last_correction_id", "source_file", "source_row",
]
REJECT_COLS = ["source_file", "row_no", "case_no", "reason_code", "detail"]
AUDIT_COLS = ["correction_id", "target_case_no", "arrived_at", "revision_no", "correction_type",
              "status", "reverses", "reason_code", "source_file", "row_no"]
DUP_COLS = ["case_no", "source_file", "row_no", "received_at", "kept_source_file", "kept_row"]
LATE_COLS = ["case_no", "late_file", "change_type", "fields_changed"]
ITEM_DIM_COLS = ["item_code", "version", "item_name", "dept_code", "dept_name", "committed_days",
                 "day_basis", "warn_days", "retroactive", "valid_from", "valid_to", "is_current"]
DIST_DIM_COLS = ["district_code", "version", "district_name", "parent_code",
                 "valid_from", "valid_to", "is_current"]

OUTPUT_NAMES = ["cases_master.csv", "rejects.csv", "corrections_audit.csv", "dim_items_scd2.csv",
                "dim_districts_scd2.csv", "duplicates.csv", "late_impact.csv",
                "reconciliation.json", "state.json"]


def csv_text(header, rows):
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(header)
    for row in rows:
        writer.writerow(row)
    return buf.getvalue()


def json_text(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


class Writer:
    """Writes files via <out>/.tmp then os.replace, skipping byte-identical rewrites."""

    def __init__(self, out_dir):
        self.out_dir = out_dir
        self.tmp_dir = os.path.join(out_dir, ".tmp")
        self.written = []

    def cleanup_stale(self):
        if os.path.isdir(self.tmp_dir):
            shutil.rmtree(self.tmp_dir)
        for name in os.listdir(self.out_dir):
            if name.endswith(".tmp") or name.endswith(".partial"):
                os.remove(os.path.join(self.out_dir, name))

    def write(self, name, text):
        data = text.encode("utf-8")
        target = os.path.join(self.out_dir, name)
        if os.path.isfile(target):
            with open(target, "rb") as fh:
                if fh.read() == data:
                    return False
        if not os.path.isdir(self.tmp_dir):
            os.makedirs(self.tmp_dir)
        tmp = os.path.join(self.tmp_dir, name + ".tmp")
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, target)
        self.written.append(name)
        return True

    def finish(self):
        if os.path.isdir(self.tmp_dir):
            shutil.rmtree(self.tmp_dir)
