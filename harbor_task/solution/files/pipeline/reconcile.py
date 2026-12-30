"""Reconciliation counts and conservation identities."""


def build(as_of, master_rows, rejects, audit, files):
    counts = {
        "records_total": sum(f["records"] for f in files if f["kind"] == "events"),
        "records_deduped": sum(f["deduped"] for f in files if f["kind"] == "events"),
        "records_after_as_of": sum(f["after_as_of"] for f in files if f["kind"] == "events"),
        "records_rejected": sum(f["rejected"] for f in files if f["kind"] == "events"),
        "cases_master": len(master_rows),
        "cases_closed": sum(1 for r in master_rows if r[13] and r[15] != "void"),
        "cases_open": sum(1 for r in master_rows if not r[13] and r[15] != "void"),
        "cases_voided": sum(1 for r in master_rows if r[15] == "void"),
        "cases_with_corrections": sum(1 for r in master_rows if r[26]),
        "corrections_total": sum(f["records"] for f in files if f["kind"] == "corrections"),
        "corrections_valid": sum(1 for a in audit if a[5] == "valid"),
        "corrections_invalid": sum(1 for a in audit if a[5] == "invalid"),
        "corrections_rejected": sum(1 for a in audit if a[5] == "rejected"),
    }
    by_sla, by_status, reason_counts = {}, {}, {}
    for row in master_rows:
        by_sla[row[21]] = by_sla.get(row[21], 0) + 1
        by_status[row[15]] = by_status.get(row[15], 0) + 1
    for rej in rejects:
        reason_counts[rej[3]] = reason_counts.get(rej[3], 0) + 1
    conservation = {
        "records_total": counts["records_total"],
        "sum_components": (counts["records_deduped"] + counts["records_after_as_of"]
                           + counts["records_rejected"] + counts["cases_master"]),
    }
    conservation["ok"] = conservation["records_total"] == conservation["sum_components"]
    return {"as_of": as_of, "counts": counts, "by_sla": by_sla, "by_status": by_status,
            "reason_counts": reason_counts, "files": files, "conservation": conservation}
