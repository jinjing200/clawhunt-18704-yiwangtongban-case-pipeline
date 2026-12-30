"""Spec loading, calendar arithmetic, dimension resolution and PII masking."""
import csv
import json
import os
import re
from datetime import date, timedelta

EPOCH = date(2013, 1, 1)
EPOCH_END = date(2028, 12, 31)


class SpecError(Exception):
    """Raised when the input contract itself is broken (exit code 2)."""


def parse_date(value):
    if value is None:
        return None
    text = str(value).strip()
    m = re.match(r"^(\d{4})[-/](\d{2})[-/](\d{2})$", text) or re.match(r"^(\d{4})(\d{2})(\d{2})$", text)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
    except ValueError:
        return None


def parse_timestamp(value):
    if value is None:
        return None
    text = str(value).strip().replace(" ", "T")
    m = re.match(r"^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2}):(\d{2})$", text)
    if not m or parse_date(m.group(1)) is None:
        return None
    if int(m.group(2)) > 23 or int(m.group(3)) > 59 or int(m.group(4)) > 59:
        return None
    return "%sT%s:%s:%s" % (m.group(1), m.group(2), m.group(3), m.group(4))


class Calendar:
    """Working-day calendar: explicit overrides win, otherwise Mon-Fri."""

    def __init__(self, overrides):
        self.overrides = overrides
        pref = [0]
        d = EPOCH
        while d <= EPOCH_END:
            pref.append(pref[-1] + (1 if self.is_workday(d) else 0))
            d += timedelta(days=1)
        self._pref = pref

    def is_workday(self, d):
        ov = self.overrides.get(d.isoformat())
        if ov is None:
            return d.weekday() < 5
        return ov == "workday"

    def _idx(self, d):
        return (d - EPOCH).days + 1

    def add(self, start_iso, n, basis):
        d = date.fromisoformat(start_iso)
        if basis == "calendar":
            return (d + timedelta(days=n)).isoformat()
        left = n
        while left > 0:
            d += timedelta(days=1)
            if self.is_workday(d):
                left -= 1
        return d.isoformat()

    def count(self, a_iso, b_iso):
        a = date.fromisoformat(a_iso)
        b = date.fromisoformat(b_iso)
        sign = 1
        if b < a:
            a, b, sign = b, a, -1
        return sign * (self._pref[self._idx(b)] - self._pref[self._idx(a)])


def mask_value(value, rule, mask_char):
    v = "" if value is None else str(value)
    if v == "":
        return ""
    op = rule.get("op")
    if op == "keep_first":
        keep, tail = int(rule["keep"]), int(rule["tail"])
        if len(v) <= keep:
            return v
        return v[:keep] + mask_char * tail
    if op == "keep_edges":
        pre, suf = int(rule["prefix"]), int(rule["suffix"])
        if len(v) <= pre + suf:
            return mask_char * len(v)
        return v[:pre] + mask_char * (len(v) - pre - suf) + (v[-suf:] if suf else "")
    if op == "email_local":
        if "@" not in v:
            return mask_char * len(v)
        local, domain = v.split("@", 1)
        keep, n = int(rule["keep_local_first"]), int(rule["local_mask_len"])
        return local[:keep] + mask_char * n + "@" + domain
    raise SpecError("unknown masking op: %r" % op)


DEFAULT_RULES = {
    "applicant_name": {"op": "keep_first", "keep": 1, "tail": 2},
    "applicant_id": {"op": "keep_edges", "prefix": 4, "suffix": 2},
    "phone": {"op": "keep_edges", "prefix": 3, "suffix": 4},
    "email": {"op": "email_local", "keep_local_first": 2, "local_mask_len": 3},
}


def _read_csv(path, required=True):
    if not os.path.isfile(path):
        if required:
            raise SpecError("missing spec file: %s" % os.path.basename(path))
        return []
    with open(path, encoding="utf-8", newline="") as fh:
        return [dict(r) for r in csv.DictReader(fh)]


class Spec:
    def __init__(self, input_dir):
        spec_dir = os.path.join(input_dir, "spec")
        if not os.path.isdir(spec_dir):
            raise SpecError("missing spec directory")
        self.items = []
        for r in _read_csv(os.path.join(spec_dir, "items.csv")):
            try:
                self.items.append({
                    "item_code": r["item_code"].strip(), "version": int(r["version"]),
                    "item_name": r["item_name"].strip(), "dept_code": r["dept_code"].strip(),
                    "committed_days": int(r["committed_days"]), "day_basis": r["day_basis"].strip(),
                    "warn_days": int(r["warn_days"]), "effective_from": r["effective_from"].strip(),
                    "effective_to": (r.get("effective_to") or "").strip(),
                    "retroactive": int(r["retroactive"]),
                })
            except (KeyError, ValueError) as exc:
                raise SpecError("bad items.csv row: %s" % exc)
        self.districts = []
        for r in _read_csv(os.path.join(spec_dir, "districts.csv")):
            self.districts.append({
                "district_code": r["district_code"].strip(), "version": int(r["version"]),
                "district_name": r["district_name"].strip(), "parent_code": r["parent_code"].strip(),
                "effective_from": r["effective_from"].strip(),
                "effective_to": (r.get("effective_to") or "").strip(),
            })
        self.merges = [{"old_code": r["old_code"].strip(), "new_code": r["new_code"].strip(),
                        "effective_from": r["effective_from"].strip()}
                       for r in _read_csv(os.path.join(spec_dir, "district_merge.csv"), required=False)]
        self.depts = {r["dept_code"].strip(): r["dept_name"].strip()
                      for r in _read_csv(os.path.join(spec_dir, "depts.csv"))}
        self.status_map = {r["source_status"].strip(): r["normalized_status"].strip()
                           for r in _read_csv(os.path.join(spec_dir, "status_map.csv"))}
        overrides = {}
        for r in _read_csv(os.path.join(spec_dir, "calendar.csv"), required=False):
            if r.get("day_type", "").strip() in ("workday", "holiday"):
                overrides[r["date"].strip()] = r["day_type"].strip()
        self.calendar = Calendar(overrides)
        mpath = os.path.join(spec_dir, "masking.json")
        if os.path.isfile(mpath):
            with open(mpath, encoding="utf-8") as fh:
                self.masking = json.load(fh)
        else:
            self.masking = {"mask_char": "*", "rules": {}}
        self.mask_char = self.masking.get("mask_char", "*")
        self.mask_rules = dict(DEFAULT_RULES)
        self.mask_rules.update(self.masking.get("rules", {}))
        self.default_as_of = None
        apath = os.path.join(spec_dir, "as_of.txt")
        if os.path.isfile(apath):
            with open(apath, encoding="utf-8") as fh:
                self.default_as_of = parse_date(fh.read().strip())
        self._by_code_item = {}
        for it in self.items:
            self._by_code_item.setdefault(it["item_code"], []).append(it)
        self._by_code_dist = {}
        for d in self.districts:
            self._by_code_dist.setdefault(d["district_code"], []).append(d)

    def item_for(self, item_code, accept_date, as_of):
        rows = self._by_code_item.get(item_code)
        if not rows:
            return None, "unknown_item_code"
        ok = [r for r in rows if r["effective_from"] <= accept_date
              and (r["effective_to"] == "" or accept_date <= r["effective_to"])]
        if not ok:
            return None, "no_applicable_item_version"
        chosen = max(ok, key=lambda r: (r["effective_from"], r["version"]))
        retro = [r for r in rows if r["retroactive"] == 1 and r["effective_from"] <= as_of
                 and (r["effective_from"], r["version"]) > (chosen["effective_from"], chosen["version"])]
        if retro:
            chosen = max(retro, key=lambda r: (r["effective_from"], r["version"]))
        return chosen, ""

    def district_for(self, code, accept_date, as_of):
        rows = self._by_code_dist.get(code)
        if not rows:
            return None, "unknown_district"
        ok = [r for r in rows if r["effective_from"] <= accept_date
              and (r["effective_to"] == "" or accept_date <= r["effective_to"])]
        if not ok:
            return None, "no_applicable_district_version"
        acc = max(ok, key=lambda r: (r["effective_from"], r["version"]))
        cur = code
        for _ in range(5):
            ms = [m for m in self.merges if m["old_code"] == cur and m["effective_from"] <= as_of]
            if not ms:
                break
            cur = max(ms, key=lambda m: m["effective_from"])["new_code"]
        rows = self._by_code_dist.get(cur)
        if not rows:
            return None, "district_merge_unresolved"
        okc = [r for r in rows if r["effective_from"] <= as_of
               and (r["effective_to"] == "" or as_of <= r["effective_to"])]
        if not okc:
            return None, "district_merge_unresolved"
        cv = max(okc, key=lambda r: (r["effective_from"], r["version"]))
        return {"accept_code": acc["district_code"], "accept_name": acc["district_name"],
                "current_code": cur, "current_name": cv["district_name"]}, ""
