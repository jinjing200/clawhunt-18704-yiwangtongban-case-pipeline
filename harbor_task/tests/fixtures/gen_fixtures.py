#!/usr/bin/env python3
"""Deterministic generator for problem 18704 fixtures (dev / edge / hidden).

    python3 gen_fixtures.py --out DIR --preset dev|edge|hidden

Writes a complete input directory (spec/, events/, corrections/) plus
expected/summary.json computed by the independent oracle reference.py,
expected/meta.json and (edge only) expected/late_rounds.json.

All data is synthetic: names, ID numbers, phones and e-mails are fabricated
from fixed word lists and a seeded RNG.  No real person, case or agency record
is used.  Stdlib only, python3.9 compatible.
"""
import argparse
import csv
import json
import os
import random
import shutil
import sys
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import reference  # noqa: E402

SURNAMES = ["张", "王", "李", "赵", "刘", "陈", "杨", "黄", "周", "吴", "徐", "孙", "马", "朱", "胡", "郭"]
GIVEN = ["伟", "芳", "娜", "敏", "静", "磊", "强", "洋", "艳", "勇", "军", "杰", "娟", "涛", "明", "超"]
DOMAINS = ["example.gov.cn", "example.org.cn", "mail.example.cn"]

DEV_DEPTS = [("mz", "民政局"), ("rs", "人力资源和社会保障局"), ("sc", "市场监督管理局"),
             ("yb", "医疗保障局"), ("zj", "住房和城乡建设委员会"), ("jy", "教育局"),
             ("sw", "税务局"), ("ga", "公安局")]
EDGE_DEPTS = DEV_DEPTS
HIDDEN_DEPTS = [("hmz", "民政局"), ("hrs", "人力资源和社会保障局"), ("hsc", "市场监督管理局"),
                ("hyb", "医疗保障局"), ("hzj", "住房和城乡建设委员会"), ("hjy", "教育局"),
                ("hsw", "税务局"), ("hga", "公安局")]

STATUS_MAP = [("已受理", "accepted"), ("受理", "accepted"), ("办理中", "in_progress"),
              ("在办", "in_progress"), ("待补正", "awaiting_supplement"),
              ("补正材料", "awaiting_supplement"), ("已办结", "completed"), ("办结", "completed"),
              ("不予受理", "rejected"), ("退回", "rejected"), ("已撤销", "cancelled"),
              ("撤回", "cancelled")]
OPEN_WORDS = ["已受理", "受理", "办理中", "在办", "待补正", "补正材料"]
CLOSED_WORDS = ["已办结", "办结", "不予受理", "退回", "已撤销", "撤回"]

DEV_ITEMS = [
    ("IT01", 1, "企业开办一件事", "mz", 7, "workday", 2, "2020-01-01", "2023-12-31", 0),
    ("IT01", 2, "企业开办一件事", "mz", 5, "workday", 2, "2024-01-01", "", 0),
    ("IT02", 1, "食品经营许可", "sc", 12, "workday", 3, "2000-01-01", "2025-06-30", 0),
    ("IT02", 2, "食品经营许可", "sc", 8, "workday", 2, "2025-07-01", "", 1),
    ("IT03", 1, "不动产登记", "zj", 15, "calendar", 3, "2000-01-01", "", 0),
    ("IT04", 1, "社会保障卡申领", "rs", 10, "workday", 2, "2000-01-01", "2024-12-31", 0),
    ("IT04", 2, "社会保障卡申领", "rs", 10, "workday", 2, "2025-03-01", "", 0),
    ("IT05", 1, "住房公积金提取", "zj", 7, "calendar", 2, "2000-01-01", "", 0),
    ("IT06", 1, "户口迁移", "ga", 8, "workday", 2, "2000-01-01", "2025-12-31", 0),
    ("IT06", 2, "户口迁移", "ga", 6, "workday", 2, "2026-01-01", "", 0),
    ("IT07", 1, "学位申请", "jy", 20, "workday", 5, "2000-01-01", "", 0),
    ("IT08", 1, "医疗救助", "yb", 10, "calendar", 3, "2000-01-01", "", 0),
    ("IT09", 1, "退役安置", "rs", 12, "workday", 3, "2000-01-01", "", 0),
]

DEV_DISTRICTS = [
    ("310101", 1, "黄浦区", "310100", "2000-01-01", ""),
    ("310102", 1, "南市区", "310100", "2000-01-01", "2000-06-30"),
    ("310104", 1, "徐汇区", "310100", "2000-01-01", ""),
    ("310106", 1, "静安区", "310100", "2000-01-01", ""),
    ("310107", 1, "普陀区", "310100", "2000-01-01", ""),
    ("310108", 1, "闸北区", "310100", "2000-01-01", "2015-10-31"),
    ("310109", 1, "虹口区", "310100", "2000-01-01", ""),
    ("310110", 1, "杨浦区", "310100", "2000-01-01", "2026-05-31"),
    ("310110", 2, "杨浦区（滨江）", "310100", "2026-06-01", ""),
    ("310112", 1, "闵行区", "310100", "2000-01-01", ""),
    ("310113", 1, "宝山区", "310100", "2000-01-01", ""),
    ("310114", 1, "嘉定区", "310100", "2000-01-01", ""),
    ("310115", 1, "浦东新区", "310100", "2000-01-01", ""),
    ("310116", 1, "金山区", "310100", "2000-01-01", ""),
    ("310117", 1, "松江区", "310100", "2000-01-01", ""),
    ("310118", 1, "青浦区", "310100", "2000-01-01", ""),
    ("310120", 1, "奉贤区", "310100", "2000-01-01", ""),
    ("310151", 1, "崇明区", "310100", "2000-01-01", ""),
    ("310199", 1, "临港新片区", "310100", "2020-01-01", ""),
]
DEV_MERGES = [("310102", "310101", "2000-07-01"), ("310108", "310106", "2015-11-01"),
              ("310199", "310198", "2026-01-01")]

HIDDEN_ITEMS = [
    ("H01", 1, "企业投资项目备案", "hsc", 6, "workday", 2, "2000-01-01", "2022-12-31", 0),
    ("H01", 2, "企业投资项目备案", "hsc", 4, "workday", 1, "2023-01-01", "", 0),
    ("H02", 1, "药品经营许可", "hsc", 14, "workday", 3, "2000-01-01", "2024-06-30", 0),
    ("H02", 2, "药品经营许可", "hsc", 9, "workday", 2, "2024-07-01", "", 1),
    ("H03", 1, "不动产转移登记", "hzj", 10, "calendar", 2, "2000-01-01", "", 0),
    ("H04", 1, "医保参保登记", "hyb", 8, "workday", 2, "2000-01-01", "2023-12-31", 0),
    ("H04", 2, "医保参保登记", "hyb", 8, "workday", 2, "2024-04-01", "", 0),
    ("H05", 1, "居住证积分核定", "hrs", 20, "workday", 4, "2000-01-01", "", 0),
    ("H06", 1, "户口迁入", "hga", 9, "workday", 2, "2000-01-01", "2025-12-31", 0),
    ("H06", 2, "户口迁入", "hga", 6, "workday", 2, "2026-01-01", "", 0),
    ("H07", 1, "义务教育入学报名", "hjy", 25, "workday", 5, "2000-01-01", "", 0),
    ("H08", 1, "临时救助金核定", "hyb", 12, "calendar", 3, "2000-01-01", "", 0),
]
HIDDEN_DISTRICTS = [
    ("330102", 1, "上城区", "330100", "2000-01-01", "2021-04-08"),
    ("330102", 2, "上城区", "330100", "2021-04-09", ""),
    ("330103", 1, "下城区", "330100", "2000-01-01", "2021-04-08"),
    ("330105", 1, "拱墅区", "330100", "2000-01-01", "2021-04-08"),
    ("330105", 2, "拱墅区", "330100", "2021-04-09", ""),
    ("330106", 1, "西湖区", "330100", "2000-01-01", ""),
    ("330108", 1, "滨江区", "330100", "2000-01-01", ""),
    ("330109", 1, "萧山区", "330100", "2001-03-01", ""),
    ("330110", 1, "余杭区", "330100", "2001-03-01", "2021-04-08"),
    ("330110", 2, "余杭区", "330100", "2021-04-09", ""),
    ("330111", 1, "富阳区", "330100", "2014-12-13", ""),
    ("330112", 1, "临安区", "330100", "2017-08-11", ""),
    ("330113", 1, "临平区", "330100", "2021-04-09", ""),
    ("330114", 1, "钱塘区", "330100", "2021-04-09", ""),
]
HIDDEN_MERGES = [("330103", "330102", "2021-04-09"), ("330110", "330110", "2021-04-09")]

MASK_DEV = {"mask_char": "*", "rules": {
    "applicant_name": {"op": "keep_first", "keep": 1, "tail": 2},
    "applicant_id": {"op": "keep_edges", "prefix": 4, "suffix": 2},
    "phone": {"op": "keep_edges", "prefix": 3, "suffix": 4},
    "email": {"op": "email_local", "keep_local_first": 2, "local_mask_len": 3}}}
MASK_EDGE = {"mask_char": "#", "rules": {
    "applicant_name": {"op": "keep_first", "keep": 1, "tail": 1},
    "applicant_id": {"op": "keep_edges", "prefix": 2, "suffix": 1},
    "phone": {"op": "keep_edges", "prefix": 2, "suffix": 2},
    "email": {"op": "email_local", "keep_local_first": 1, "local_mask_len": 2}}}
MASK_HIDDEN = {"mask_char": "%", "rules": {
    "applicant_name": {"op": "keep_first", "keep": 2, "tail": 1},
    "applicant_id": {"op": "keep_edges", "prefix": 6, "suffix": 4},
    "phone": {"op": "keep_edges", "prefix": 4, "suffix": 3},
    "email": {"op": "email_local", "keep_local_first": 3, "local_mask_len": 4}}}


def calendar_rows():
    rows = {}
    for y in range(2014, 2028):
        for md in ("01-01", "05-01", "10-01", "10-02", "10-03"):
            rows["%d-%s" % (y, md)] = ("holiday", "法定节假日")
        for md in ("02-16", "02-17", "02-18", "02-19", "02-20"):
            rows["%d-%s" % (y, md)] = ("holiday", "春节假期")
    for iso in ("2024-02-04", "2024-09-29", "2024-10-12", "2025-02-08", "2025-09-28",
                "2025-10-11", "2026-02-14", "2026-10-10", "2027-02-06"):
        rows[iso] = ("workday", "调休上班")
    return [[d, rows[d][0], rows[d][1]] for d in sorted(rows)]


def write_spec(outdir, as_of, items, districts, merges, depts, masking):
    spec = os.path.join(outdir, "spec")
    os.makedirs(spec, exist_ok=True)

    def wcsv(name, header, rows):
        with open(os.path.join(spec, name), "w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(header)
            for r in rows:
                w.writerow(r)

    wcsv("items.csv", ["item_code", "version", "item_name", "dept_code", "committed_days",
                       "day_basis", "warn_days", "effective_from", "effective_to", "retroactive"],
         [list(x) for x in items])
    wcsv("districts.csv", ["district_code", "version", "district_name", "parent_code",
                           "effective_from", "effective_to"], [list(x) for x in districts])
    wcsv("district_merge.csv", ["old_code", "new_code", "effective_from"], [list(x) for x in merges])
    wcsv("depts.csv", ["dept_code", "dept_name"], [list(x) for x in depts])
    wcsv("status_map.csv", ["source_status", "normalized_status"], [list(x) for x in STATUS_MAP])
    wcsv("calendar.csv", ["date", "day_type", "note"], calendar_rows())
    with open(os.path.join(spec, "masking.json"), "w", encoding="utf-8") as fh:
        json.dump(masking, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")
    with open(os.path.join(spec, "as_of.txt"), "w", encoding="utf-8") as fh:
        fh.write(as_of + "\n")


# --------------------------------------------------------------------------- writers

def case_row(dept, c, fmt):
    """Return the per-format representation of a canonical case dict."""
    if fmt == "jsonl":
        return json.dumps({"case_no": c["case_no"], "item_code": c["item_code"],
                           "district_code": c["district_code"], "applicant_name": c["applicant_name"],
                           "applicant_id": c["applicant_id"], "phone": c["phone"], "email": c["email"],
                           "accept_date": c["accept_date"], "finish_date": c["finish_date"],
                           "status": c["source_status"], "suspend_days": c["suspend_days"],
                           "received_at": c["received_at"]}, ensure_ascii=False)
    if fmt == "jsonl_camel":
        return json.dumps({"caseNo": c["case_no"], "itemCode": c["item_code"],
                           "district": c["district_code"], "name": c["applicant_name"],
                           "idNo": c["applicant_id"], "mobile": c["phone"], "mail": c["email"],
                           "acceptDate": c["accept_date"], "finishDate": c["finish_date"],
                           "state": c["source_status"], "suspendDays": c["suspend_days"],
                           "receivedAt": c["received_at"]}, ensure_ascii=False)
    return c


RS_HEADER = ["件号", "事项代码", "区划代码", "申请人", "证件号", "手机号", "邮箱", "受理日期",
             "办结日期", "状态", "挂起工作日", "上报时间"]


def rs_row(c):
    def slash(d):
        return d.replace("-", "/") if d else ""
    return [c["case_no"], c["item_code"], c["district_code"], c["applicant_name"], c["applicant_id"],
            c["phone"], c["email"], slash(c["accept_date"]), slash(c["finish_date"]),
            c["source_status"], c["suspend_days"], c["received_at"]]


def compact(d):
    return d.replace("-", "") if d else ""


def write_events(outdir, dept, fmt, cases, bad_lines=()):
    ev = os.path.join(outdir, "events")
    os.makedirs(ev, exist_ok=True)
    if fmt in ("jsonl", "jsonl_camel"):
        path = os.path.join(ev, "%s_cases.jsonl" % dept)
        lines = [case_row(dept, c, fmt) for c in cases]
        for idx, bad in bad_lines:
            lines.insert(min(idx, len(lines)), bad)
        with open(path, "w", encoding="utf-8") as fh:
            for ln in lines:
                fh.write(ln + "\n")
        return path
    if fmt == "csv_cn":
        path = os.path.join(ev, "%s_cases.csv" % dept)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
            w.writerow(RS_HEADER)
            for c in cases:
                w.writerow(rs_row(c))
        return path
    if fmt == "csv_quoted":
        path = os.path.join(ev, "%s_cases.csv" % dept)
        cols = ["case_no", "item_code", "district_code", "applicant_name", "applicant_id", "phone",
                "email", "accept_date", "finish_date", "source_status", "suspend_days", "received_at"]
        with open(path, "w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, lineterminator="\n", quoting=csv.QUOTE_ALL)
            w.writerow(cols)
            for c in cases:
                w.writerow([c[k] for k in cols])
        return path
    if fmt == "tsv":
        path = os.path.join(ev, "%s_cases.tsv" % dept)
        cols = ["case_no", "item_code", "district_code", "applicant_name", "applicant_id", "phone",
                "email", "accept_date", "finish_date", "source_status", "suspend_days", "received_at"]
        with open(path, "w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t", lineterminator="\n")
            w.writerow(cols)
            for c in cases:
                row = [c[k] for k in cols]
                row[7] = compact(c["accept_date"])
                row[8] = compact(c["finish_date"])
                w.writerow(row)
        return path
    if fmt == "psv":
        path = os.path.join(ev, "%s_cases.psv" % dept)
        cols = ["case_no", "item_code", "district_code", "applicant_name", "applicant_id", "phone",
                "email", "accept_date", "finish_date", "source_status", "suspend_days", "received_at"]
        with open(path, "w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="|", lineterminator="\n")
            w.writerow(cols)
            for c in cases:
                w.writerow([c[k] for k in cols])
        return path
    if fmt == "psv_extra":
        path = os.path.join(ev, "%s_cases.psv" % dept)
        cols = ["case_no", "item_code", "district_code", "applicant_name", "applicant_id", "phone",
                "email", "accept_date", "finish_date", "source_status", "suspend_days", "received_at",
                "note"]
        with open(path, "w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="|", lineterminator="\n")
            w.writerow(cols)
            for c in cases:
                w.writerow([c[k] for k in cols[:12]] + ["extra note, ignored"])
        return path
    if fmt == "xml":
        path = os.path.join(ev, "%s_cases.xml" % dept)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<cases>\n")
            for c in cases:
                fh.write("  <case case_no=\"%s\">\n" % c["case_no"])
                for k in ("item_code", "district_code", "applicant_name", "applicant_id", "phone",
                          "email", "accept_date", "finish_date", "source_status", "suspend_days",
                          "received_at"):
                    fh.write("    <%s>%s</%s>\n" % (k, c[k], k))
                fh.write("  </case>\n")
            fh.write("</cases>\n")
        return path
    raise ValueError(fmt)


def write_corrections(outdir, name, fmt, rows):
    """rows: list of dicts with correction_id, target_case_no, revision_no, arrived_at,
    correction_type, patch (dict or str)."""
    d = os.path.join(outdir, "corrections")
    os.makedirs(d, exist_ok=True)
    cols = ["correction_id", "target_case_no", "revision_no", "arrived_at", "correction_type", "patch"]
    if fmt == "jsonl":
        with open(os.path.join(d, name), "w", encoding="utf-8") as fh:
            for r in rows:
                obj = dict(r)
                if isinstance(obj.get("patch"), str):
                    try:
                        obj["patch"] = json.loads(obj["patch"])
                    except ValueError:
                        pass
                fh.write(json.dumps(obj, ensure_ascii=False) + "\n")
        return os.path.join(d, name)
    delim = "," if fmt == "csv" else "|"
    with open(os.path.join(d, name), "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter=delim, lineterminator="\n")
        w.writerow(cols)
        for r in rows:
            patch = r.get("patch", "")
            if not isinstance(patch, str):
                patch = json.dumps(patch, ensure_ascii=False)
            w.writerow([r.get("correction_id", ""), r.get("target_case_no", ""), r.get("revision_no", ""),
                        r.get("arrived_at", ""), r.get("correction_type", ""), patch])
    return os.path.join(d, name)


# --------------------------------------------------------------------------- random helpers

def fake_person(rng, idx):
    name = rng.choice(SURNAMES) + rng.choice(GIVEN) + (rng.choice(GIVEN) if rng.random() < 0.4 else "")
    y = rng.randint(1960, 2004)
    m = rng.randint(1, 12)
    d = rng.randint(1, 28)
    area = rng.choice(["310101", "310104", "310115", "330106", "330102"])
    seq = rng.randint(1, 999)
    sex = rng.choice("02468")
    pid = "%s%04d%02d%02d%03d%s" % (area, y, m, d, seq, sex)
    phone = "1%s%08d" % (rng.choice(["38", "39", "58", "86", "77"]), rng.randint(0, 99999999))
    email = "u%d%s@%s" % (idx, rng.choice("abcdef"), rng.choice(DOMAINS))
    return name, pid, phone, email


def rand_case(rng, dept, idx, items, districts, accept_lo, accept_hi, as_of):
    item = rng.choice(items)
    dist = rng.choice(districts)
    lo = date.fromisoformat(accept_lo)
    hi = date.fromisoformat(accept_hi)
    span = (hi - lo).days
    if rng.random() < 0.22:
        ad = date.fromisoformat(as_of) - timedelta(days=rng.randint(1, 45))
    else:
        ad = lo + timedelta(days=rng.randint(0, span))
    name, pid, phone, email = fake_person(rng, idx)
    finished = rng.random() < 0.62
    fd = ""
    if finished:
        fd = (ad + timedelta(days=rng.randint(1, 35))).isoformat()
    suspend = rng.choice([0, 0, 0, 0, 0, 0, 0, 1, 2, 3])
    word = rng.choice(CLOSED_WORDS if finished else OPEN_WORDS)
    c = {"case_no": "%s-%06d" % (dept.upper(), idx), "item_code": item, "district_code": dist,
         "applicant_name": name, "applicant_id": pid, "phone": phone, "email": email,
         "accept_date": ad.isoformat(), "finish_date": fd, "source_status": word,
         "suspend_days": str(suspend),
         "received_at": ad.isoformat() + "T%02d:%02d:%02d" % (rng.randint(0, 23), rng.randint(0, 59), rng.randint(0, 59))}
    return c


# --------------------------------------------------------------------------- dev preset

def gen_dev(outdir, as_of):
    rng = random.Random(187041)
    write_spec(outdir, as_of, DEV_ITEMS, DEV_DISTRICTS, DEV_MERGES, DEV_DEPTS, MASK_DEV)
    items = ["IT01", "IT02", "IT03", "IT04", "IT05", "IT06", "IT07", "IT08"]
    dists = [d[0] for d in DEV_DISTRICTS if d[0] not in ("310199", "310102", "310108")]
    fmts = {"mz": "jsonl", "rs": "csv_cn", "sc": "tsv", "yb": "psv", "zj": "xml", "jy": "jsonl_camel",
            "sw": "csv_quoted", "ga": "psv_extra"}
    good = []
    idx = 0
    for dept, _nm in DEV_DEPTS:
        cases = []
        for _ in range(150):
            idx += 1
            c = rand_case(rng, dept, idx, items, dists, "2024-01-02", "2026-12-20", as_of)
            cases.append(c)
            good.append(c)
        # a few deliberately broken records per dept (deterministic slice)
        if dept == "mz":
            cases.append(dict(cases[0], case_no="MZ-900001", source_status="已挂起"))
            cases.append(dict(cases[1], case_no="MZ-900002", accept_date="2026-02-30"))
            cases.append(dict(cases[2], case_no="MZ-900003", item_code="XX99"))
            cases.append(dict(cases[3], case_no="MZ-900004", accept_date="2027-01-05", finish_date=""))
        if dept == "rs":
            cases.append(dict(cases[0], case_no="RS-900001", district_code="999999"))
            cases.append(dict(cases[1], case_no="RS-900002", suspend_days="abc"))
            cases.append(dict(cases[2], case_no="RS-900003", finish_date="2020-01-01"))
        write_events(outdir, dept, fmts[dept], cases, bad_lines=[(20, '{"case_no": "MZ-900009", "item_code"')] if dept == "mz" else ())
    # duplicate of one case with a later received_at (same case_no, another dept file)
    dup = dict(good[10])
    dup["received_at"] = "2026-12-29T09:00:00"
    dup["source_status"] = "已办结"
    write_events(outdir, "rs", "csv_cn", [dup]) if False else None
    with open(os.path.join(outdir, "events", "rs_cases.csv"), "a", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(rs_row(dup))
    # corrections: 2000 rows in 3 files, increasing arrived_at
    valid_nos = [c["case_no"] for c in good]
    amends_by_case = {}
    rows_all = []
    base = date(2026, 12, 1)
    for i in range(2000):
        ts = "%sT%02d:%02d:%02d" % ((base + timedelta(days=i // 180)).isoformat(), (i % 24), (i * 7) % 60, (i * 13) % 60)
        tgt = valid_nos[rng.randrange(len(valid_nos))]
        r = rng.random()
        if r < 0.62:
            patch = {}
            if rng.random() < 0.5:
                patch["finish_date"] = (date(2026, 12, 1) + timedelta(days=rng.randint(0, 29))).isoformat()
            if rng.random() < 0.5:
                patch["source_status"] = rng.choice(CLOSED_WORDS)
            if rng.random() < 0.3:
                patch["phone"] = "1%s%08d" % (rng.choice(["38", "39", "58"]), rng.randint(0, 99999999))
            if not patch:
                patch["suspend_days"] = str(rng.randint(0, 2))
            rows_all.append({"correction_id": "C%05d" % i, "target_case_no": tgt, "revision_no": 1,
                             "arrived_at": ts, "correction_type": "amend", "patch": patch})
            amends_by_case.setdefault(tgt, []).append("C%05d" % i)
        elif r < 0.72 and amends_by_case.get(tgt):
            rows_all.append({"correction_id": "C%05d" % i, "target_case_no": tgt, "revision_no": 2,
                             "arrived_at": ts, "correction_type": "reverse", "patch": {}})
        elif r < 0.80:
            rows_all.append({"correction_id": "C%05d" % i, "target_case_no": tgt, "revision_no": 1,
                             "arrived_at": ts, "correction_type": "void", "patch": {}})
        elif r < 0.84:
            rows_all.append({"correction_id": "C%05d" % i, "target_case_no": tgt, "revision_no": 1,
                             "arrived_at": ts, "correction_type": "reverse", "patch": {}})
        elif r < 0.87:
            rows_all.append({"correction_id": "C%05d" % i, "target_case_no": "NO-SUCH-CASE", "revision_no": 1,
                             "arrived_at": ts, "correction_type": "amend", "patch": {"suspend_days": "1"}})
        elif r < 0.90:
            rows_all.append({"correction_id": "C%05d" % i, "target_case_no": tgt, "revision_no": 1,
                             "arrived_at": ts, "correction_type": "amend", "patch": {"case_no": "X"}})
        elif r < 0.93:
            rows_all.append({"correction_id": "C%05d" % i, "target_case_no": tgt, "revision_no": 1,
                             "arrived_at": ts, "correction_type": "fix", "patch": {}})
        else:
            rows_all.append({"correction_id": "C%05d" % i, "target_case_no": tgt, "revision_no": 1,
                             "arrived_at": ts, "correction_type": "amend",
                             "patch": {"source_status": rng.choice(["已挂起", "办理中", "已办结"])}})
    write_corrections(outdir, "corr_a.jsonl", "jsonl", rows_all[:700])
    write_corrections(outdir, "corr_b.csv", "csv", rows_all[700:1400])
    write_corrections(outdir, "corr_c.psv", "psv", rows_all[1400:])
    return {"late_rounds": []}


# --------------------------------------------------------------------------- edge preset

def gen_edge(outdir, as_of):
    write_spec(outdir, as_of, DEV_ITEMS, DEV_DISTRICTS, DEV_MERGES, EDGE_DEPTS, MASK_EDGE)

    def C(no, item, dist, ad, fd, word, suspend=0, dept="mz", name="张伟", pid="310101198803121234",
          phone="13800001234", email="zhang.wei@example.gov.cn", received=None):
        return {"case_no": no, "item_code": item, "district_code": dist, "applicant_name": name,
                "applicant_id": pid, "phone": phone, "email": email, "accept_date": ad,
                "finish_date": fd, "source_status": word, "suspend_days": str(suspend),
                "received_at": received or (ad + "T09:30:00")}

    mz = [
        C("ED-0001", "IT01", "310101", "2023-06-05", "2023-06-20", "已办结", 0, name="李娜",
          pid="310101199001011234", phone="13912345678", email="li.na@example.gov.cn"),
        C("ED-0002", "IT01", "310101", "2024-03-01", "2024-03-08", "办结", 0, name="王芳",
          pid="310104198505054321", phone="13787654321", email="wang.fang@example.org.cn"),
        C("ED-0003", "IT02", "310104", "2025-03-03", "", "办理中", 0, name="赵敏",
          pid="310115199212120011", phone="13611112222", email="zhao.min@mail.example.cn"),
        C("ED-0004", "IT03", "310115", "2026-12-01", "", "已受理", 0),
        C("ED-0005", "IT05", "310101", "2026-12-10", "", "在办", 2),
        C("ED-0006", "IT01", "310101", "2026-12-24", "", "办理中", 0, name="孙强",
          pid="310101198008082222", phone="13522223333", email="sun.qiang@example.gov.cn"),
        C("ED-0007", "IT07", "310104", "2026-12-01", "", "待补正", 1),
        C("ED-0008", "IT01", "310101", "2026-02-12", "2026-02-26", "已办结", 0),
        C("ED-0009", "IT02", "310106", "2025-08-01", "2025-08-15", "已办结", 3),
        C("ED-0010", "IT06", "310108", "2014-05-06", "2014-05-20", "已办结", 0, dept="rs"),
        C("ED-0011", "IT01", "310110", "2026-03-02", "2026-03-10", "已办结", 0, dept="rs"),
        C("ED-0012", "IT03", "310102", "2000-05-08", "2000-05-20", "已办结", 0, dept="rs"),
        C("ED-0013", "IT08", "310115", "2026-11-10", "", "已受理", 0, dept="yb"),
        C("ED-0014", "IT06", "310101", "2025-05-06", "2025-05-16", "已办结", 0, dept="ga"),
        C("ED-0015", "IT03", "310101", "2026-09-28", "2026-10-08", "已办结", 0, dept="zj"),
        C("ED-0016", "IT07", "310104", "2026-09-28", "", "办理中", 0, dept="jy"),
        C("ED-0017", "IT04", "310101", "2024-11-01", "2024-11-12", "已办结", 0, dept="sw"),
        C("ED-0018", "IT06", "310101", "2026-02-02", "2026-02-12", "已办结", 0, dept="ga"),
        C("ED-0019", "IT07", "310115", "2026-12-28", "", "已受理", 0, dept="zj"),
        C("ED-0020", "IT06", "310101", "2015-06-01", "2015-06-15", "已办结", 0, dept="mz"),
    ]
    rej = [
        C("ED-9001", "XX99", "310101", "2026-05-06", "", "已受理"),              # unknown item
        C("ED-9002", "IT04", "310101", "2025-01-15", "", "已受理"),              # item version gap
        C("ED-9003", "IT01", "999999", "2026-05-06", "", "已受理"),              # unknown district
        C("ED-9004", "IT01", "310101", "2026-05-06", "", "已挂起"),              # unknown status word
        C("ED-9005", "IT01", "310101", "", "", "已受理"),                        # missing accept_date
        C("ED-9006", "IT01", "310101", "2026-02-30", "", "已受理"),              # invalid date
        C("ED-9007", "IT01", "310101", "2026-05-06", "", "已受理", 0),           # invalid suspend (patched below)
        C("ED-9008", "IT01", "310101", "2026-05-06", "", "已受理", 0),           # invalid timestamp
        C("ED-9009", "IT01", "310101", "2026-05-06", "2026-05-01", "已办结"),    # finish < accept
        C("ED-9010", "IT01", "310101", "2027-01-05", "", "已受理"),              # after as_of
        C("ED-9011", "IT01", "310199", "2026-05-06", "", "已受理"),              # merge unresolved
        C("ED-9012", "IT03", "310104", "2026-05-06", "", "已受理", 0),           # duplicate case_no pair (kept below)
    ]
    rej[6]["suspend_days"] = "abc"
    rej[7]["received_at"] = "2026-13-01T25:00:00"
    # duplicate case_no: two records, the later received_at wins (in sc tsv)
    dup_old = C("ED-0014", "IT06", "310101", "2025-05-06", "2025-05-16", "已办结", 0, dept="sc",
                received="2025-05-16T08:00:00")
    dup_new = C("ED-0014", "IT06", "310101", "2025-05-06", "2025-05-17", "已办结", 1, dept="sc",
                received="2025-05-18T10:00:00")
    # second duplicate: identical record in sw and zj (earlier arrival loses)
    dup2_a = C("ED-0015", "IT03", "310101", "2026-09-28", "2026-10-08", "已办结", 0, dept="sw",
               received="2026-10-08T12:00:00")
    mz_all = [c for c in mz if c["case_no"] <= "ED-0009" or c["case_no"] == "ED-0020"] + rej
    write_events(outdir, "mz", "jsonl", mz_all, bad_lines=[(3, '{"case_no": "ED-BAD-1", "item_code": ')])
    write_events(outdir, "rs", "csv_cn", [])
    rs_cases = [c for c in mz if c["case_no"] in ("ED-0010", "ED-0011", "ED-0012")]
    write_events(outdir, "rs", "csv_cn", rs_cases)
    write_events(outdir, "sc", "tsv", [dup_old, dup_new])
    write_events(outdir, "yb", "psv", [c for c in mz if c["case_no"] == "ED-0013"])
    write_events(outdir, "zj", "xml", [c for c in mz if c["case_no"] in ("ED-0015", "ED-0019")])
    write_events(outdir, "jy", "jsonl_camel", [c for c in mz if c["case_no"] == "ED-0016"])
    write_events(outdir, "sw", "csv_quoted", [c for c in mz if c["case_no"] in ("ED-0017",)] + [dup2_a])
    write_events(outdir, "ga", "psv_extra", [c for c in mz if c["case_no"] in ("ED-0014", "ED-0018")])
    write_events(outdir, "zz", "jsonl", [C("ZZ-0001", "IT01", "310101", "2026-05-06", "", "已受理", dept="zz"),
                                         C("ZZ-0002", "IT01", "310101", "2026-05-07", "", "已受理", dept="zz")])
    # byte-identical duplicate input file (same sha256, different name)
    shutil.copyfile(os.path.join(outdir, "events", "jy_cases.jsonl"),
                    os.path.join(outdir, "events", "jy_cases_copy.jsonl"))

    corr_a = [
        {"correction_id": "EC01", "target_case_no": "ED-0001", "revision_no": 1,
         "arrived_at": "2026-12-20T10:00:00", "correction_type": "amend",
         "patch": {"finish_date": "2023-06-13", "source_status": "已办结"}},
        {"correction_id": "EC02", "target_case_no": "ED-0002", "revision_no": 1,
         "arrived_at": "2026-12-20T10:05:00", "correction_type": "amend",
         "patch": {"phone": "13000009999"}},
        {"correction_id": "EC03", "target_case_no": "ED-0001", "revision_no": 2,
         "arrived_at": "2026-12-20T11:00:00", "correction_type": "amend",
         "patch": {"suspend_days": "1"}},
        {"correction_id": "EC04", "target_case_no": "ED-0001", "revision_no": 3,
         "arrived_at": "2026-12-20T12:00:00", "correction_type": "reverse", "patch": {}},
        {"correction_id": "EC05", "target_case_no": "ED-0003", "revision_no": 1,
         "arrived_at": "2026-12-20T12:30:00", "correction_type": "reverse", "patch": {}},
        {"correction_id": "EC06", "target_case_no": "ED-0012", "revision_no": 1,
         "arrived_at": "2026-12-20T13:00:00", "correction_type": "void", "patch": {}},
    ]
    corr_b = [
        {"correction_id": "EC07", "target_case_no": "ED-0012", "revision_no": 2,
         "arrived_at": "2026-12-20T14:00:00", "correction_type": "amend", "patch": {"suspend_days": "1"}},
        {"correction_id": "EC08", "target_case_no": "ED-0004", "revision_no": 1,
         "arrived_at": "2026-12-20T14:10:00", "correction_type": "amend", "patch": {"case_no": "ED-XXXX"}},
        {"correction_id": "EC01", "target_case_no": "ED-0002", "revision_no": 9,
         "arrived_at": "2026-12-20T14:20:00", "correction_type": "amend", "patch": {"suspend_days": "2"}},
        {"correction_id": "EC10", "target_case_no": "NO-SUCH-CASE", "revision_no": 1,
         "arrived_at": "2026-12-20T14:30:00", "correction_type": "amend", "patch": {"suspend_days": "1"}},
        {"correction_id": "EC11", "target_case_no": "ED-0003", "revision_no": 1,
         "arrived_at": "2026-12-20T14:40:00", "correction_type": "fix", "patch": {}},
        {"correction_id": "EC12", "target_case_no": "ED-0003", "revision_no": 2,
         "arrived_at": "2026-12-20T14:50:00", "correction_type": "amend",
         "patch": {"source_status": "已挂起"}},
    ]
    corr_c = [
        {"correction_id": "EC13", "target_case_no": "ED-0003", "revision_no": 3,
         "arrived_at": "2026-12-20T15:00:00", "correction_type": "amend",
         "patch": {"item_code": "IT04", "accept_date": "2025-01-15"}},
        {"correction_id": "EC14", "target_case_no": "ED-0005", "revision_no": 1,
         "arrived_at": "2026-12-20T15:10:00", "correction_type": "amend",
         "patch": {"finish_date": "2026-12-18", "source_status": "已办结"}},
        {"correction_id": "EC15", "target_case_no": "ED-0020", "revision_no": 1,
         "arrived_at": "2026-12-20T15:20:00", "correction_type": "amend",
         "patch": {"district_code": "310108"}},
        {"correction_id": "EC16", "target_case_no": "ED-0011", "revision_no": 1,
         "arrived_at": "2026-12-20T15:30:00", "correction_type": "amend", "patch": {"suspend_days": "2"}},
        {"correction_id": "EC17", "target_case_no": "ED-0006", "revision_no": 1,
         "arrived_at": "2026-12-20T15:40:00", "correction_type": "amend",
         "patch": {"applicant_name": "欧阳明月"}},
        {"correction_id": "EC18", "target_case_no": "ED-0006", "revision_no": 2,
         "arrived_at": "2026-12-20T15:50:00", "correction_type": "reverse", "patch": {}},
    ]
    write_corrections(outdir, "corr_a.jsonl", "jsonl", corr_a)
    write_corrections(outdir, "corr_b.csv", "csv", corr_b)
    write_corrections(outdir, "corr_c.psv", "psv", corr_c)

    # late arrivals (kept in the directory but listed in expected/late_rounds.json)
    late1 = [
        {"correction_id": "EL01", "target_case_no": "ED-0007", "revision_no": 1,
         "arrived_at": "2026-12-28T09:00:00", "correction_type": "amend",
         "patch": {"finish_date": "2026-12-27", "source_status": "已办结"}},
        {"correction_id": "EL02", "target_case_no": "ED-0013", "revision_no": 1,
         "arrived_at": "2026-12-28T09:05:00", "correction_type": "void", "patch": {}},
    ]
    write_corrections(outdir, "corr_late1.jsonl", "jsonl", late1)
    late2 = [C("ED-0030", "IT01", "310101", "2026-12-26", "", "已受理", 0, dept="mz",
               received="2026-12-28T10:00:00"),
             C("ED-0018", "IT06", "310101", "2026-02-02", "2026-02-11", "已办结", 2, dept="mz",
               received="2026-12-28T10:05:00")]
    write_events(outdir, "mz", "jsonl", late2) if False else None
    with open(os.path.join(outdir, "events", "mz_late.jsonl"), "w", encoding="utf-8") as fh:
        for c in late2:
            fh.write(json.dumps({"case_no": c["case_no"], "item_code": c["item_code"],
                                 "district_code": c["district_code"], "applicant_name": c["applicant_name"],
                                 "applicant_id": c["applicant_id"], "phone": c["phone"],
                                 "email": c["email"], "accept_date": c["accept_date"],
                                 "finish_date": c["finish_date"], "status": c["source_status"],
                                 "suspend_days": c["suspend_days"], "received_at": c["received_at"]},
                                ensure_ascii=False) + "\n")
    return {"late_rounds": [["corrections/corr_late1.jsonl"], ["events/mz_late.jsonl"]]}


# --------------------------------------------------------------------------- hidden preset

def gen_hidden(outdir, as_of):
    rng = random.Random(187043)
    write_spec(outdir, as_of, HIDDEN_ITEMS, HIDDEN_DISTRICTS, HIDDEN_MERGES, HIDDEN_DEPTS, MASK_HIDDEN)
    items = ["H01", "H02", "H03", "H04", "H05", "H06", "H07", "H08"]
    dists = [d[0] for d in HIDDEN_DISTRICTS if d[0] != "330103"]
    fmts = {"hmz": "jsonl", "hrs": "csv_cn", "hsc": "tsv", "hyb": "psv", "hzj": "xml",
            "hjy": "jsonl_camel", "hsw": "csv_quoted", "hga": "psv_extra"}
    good = []
    idx = 0
    for dept, _nm in HIDDEN_DEPTS:
        cases = []
        for _ in range(2500):
            idx += 1
            c = rand_case(rng, dept, idx, items, dists, "2022-01-03", "2027-02-20", as_of)
            r = rng.random()
            if r < 0.012:
                c["source_status"] = "已挂起"
            elif r < 0.020:
                c["item_code"] = "ZZ99"
            elif r < 0.026:
                c["district_code"] = "999999"
            elif r < 0.030:
                c["accept_date"] = "2027-03-05"
                c["finish_date"] = ""
            else:
                good.append(c)
            cases.append(c)
        bad = [(50, '{"case_no": "BAD-%s"' % dept)] if dept in ("hmz", "hjy") else ()
        write_events(outdir, dept, fmts[dept], cases, bad_lines=bad)
    valid_nos = [c["case_no"] for c in good]
    rows_all = []
    base = date(2027, 1, 1)
    for i in range(30000):
        ts = "%sT%02d:%02d:%02d" % ((base + timedelta(days=i // 500)).isoformat(), i % 24, (i * 7) % 60, (i * 13) % 60)
        tgt = valid_nos[rng.randrange(len(valid_nos))]
        r = rng.random()
        if r < 0.60:
            patch = {"finish_date": (date(2027, 1, 1) + timedelta(days=rng.randint(0, 50))).isoformat(),
                     "source_status": rng.choice(CLOSED_WORDS)} if rng.random() < 0.6 else {"suspend_days": str(rng.randint(0, 3))}
            rows_all.append({"correction_id": "HC%06d" % i, "target_case_no": tgt, "revision_no": 1,
                             "arrived_at": ts, "correction_type": "amend", "patch": patch})
        elif r < 0.70:
            rows_all.append({"correction_id": "HC%06d" % i, "target_case_no": tgt, "revision_no": 2,
                             "arrived_at": ts, "correction_type": "reverse", "patch": {}})
        elif r < 0.77:
            rows_all.append({"correction_id": "HC%06d" % i, "target_case_no": tgt, "revision_no": 1,
                             "arrived_at": ts, "correction_type": "void", "patch": {}})
        elif r < 0.84:
            rows_all.append({"correction_id": "HC%06d" % i, "target_case_no": "NO-SUCH-%d" % (i % 97),
                             "revision_no": 1, "arrived_at": ts, "correction_type": "amend",
                             "patch": {"suspend_days": "1"}})
        elif r < 0.90:
            rows_all.append({"correction_id": "HC%06d" % i, "target_case_no": tgt, "revision_no": 1,
                             "arrived_at": ts, "correction_type": "amend", "patch": {"case_no": "X"}})
        elif r < 0.95:
            rows_all.append({"correction_id": "HC%06d" % i, "target_case_no": tgt, "revision_no": 1,
                             "arrived_at": ts, "correction_type": "fix", "patch": {}})
        else:
            rows_all.append({"correction_id": "HC%06d" % i, "target_case_no": tgt, "revision_no": 1,
                             "arrived_at": ts, "correction_type": "amend",
                             "patch": {"source_status": rng.choice(["已挂起", "办理中"])}})
    write_corrections(outdir, "corr_a.jsonl", "jsonl", rows_all[:9000])
    write_corrections(outdir, "corr_b.csv", "csv", rows_all[9000:17000])
    write_corrections(outdir, "corr_c.psv", "psv", rows_all[17000:23000])
    write_corrections(outdir, "corr_d.jsonl", "jsonl", rows_all[23000:])
    return {"late_rounds": []}


PRESETS = {
    "dev": {"as_of": "2026-12-31", "gen": gen_dev},
    "edge": {"as_of": "2026-12-31", "gen": gen_edge, "alt_as_of": ["2025-05-01"]},
    "hidden": {"as_of": "2027-02-28", "gen": gen_hidden},
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--preset", required=True, choices=sorted(PRESETS))
    ap.add_argument("--keep", action="store_true", help="do not wipe --out first")
    args = ap.parse_args()
    cfg = PRESETS[args.preset]
    outdir = os.path.abspath(args.out)
    if not args.keep and os.path.isdir(outdir):
        shutil.rmtree(outdir)
    os.makedirs(outdir, exist_ok=True)
    extra = cfg["gen"](outdir, cfg["as_of"])
    res = reference.compute(outdir)
    exp = os.path.join(outdir, "expected")
    os.makedirs(exp, exist_ok=True)
    with open(os.path.join(exp, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    meta = {"preset": args.preset, "as_of": cfg["as_of"], "counts": res["counts"],
            "reason_counts": res["reason_counts"], "by_sla": res["by_sla"],
            "by_status": res["by_status"], "files": len(res["files"]),
            "late_rounds": extra.get("late_rounds", [])}
    with open(os.path.join(exp, "meta.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")
    if extra.get("late_rounds"):
        with open(os.path.join(exp, "late_rounds.json"), "w", encoding="utf-8") as fh:
            json.dump(extra["late_rounds"], fh, ensure_ascii=False, indent=2)
            fh.write("\n")
    for alt in cfg.get("alt_as_of", []):
        alt_res = reference.compute(outdir, alt)
        with open(os.path.join(exp, "summary_asof_%s.json" % alt), "w", encoding="utf-8") as fh:
            json.dump(alt_res, fh, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        print("alt as_of=%s master=%d rejects=%d" % (alt, len(alt_res["master"]), len(alt_res["rejects"])))
    print("preset=%s as_of=%s master=%d rejects=%d audit=%d counts=%s" % (
        args.preset, res["as_of"], len(res["master"]), len(res["rejects"]), len(res["audit"]),
        json.dumps(res["counts"], sort_keys=True)))


if __name__ == "__main__":
    main()
