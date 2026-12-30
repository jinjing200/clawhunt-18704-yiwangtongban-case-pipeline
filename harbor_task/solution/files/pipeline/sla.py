"""Working-day SLA computation."""
from datetime import date


def compute(spec, as_of, row):
    """Return (due_date, days_used, sla_status) for a resolved row."""
    cal = spec.calendar
    item = row["item"]
    basis = item["day_basis"]
    due = cal.add(row["accept_date"], item["committed_days"] + row["suspend_days"], basis)
    ref = row["finish_date"] if row["finish_date"] else as_of
    if basis == "calendar":
        used = (date.fromisoformat(ref) - date.fromisoformat(row["accept_date"])).days - row["suspend_days"]
    else:
        used = cal.count(row["accept_date"], ref) - row["suspend_days"]
    if row["normalized_status"] == "void":
        status = "void"
    elif row["finish_date"]:
        status = "closed_on_time" if row["finish_date"] <= due else "closed_overdue"
    elif as_of > due:
        status = "overdue"
    else:
        if basis == "workday":
            remaining = cal.count(as_of, due)
        else:
            remaining = (date.fromisoformat(due) - date.fromisoformat(as_of)).days
        status = "warning" if remaining <= item["warn_days"] else "normal"
    return due, used, status
