"""旧版一次性导入脚本（能跑，但结果不对）。

已知缺陷（重构时必须逐条修掉，题面 §8 有对照）：
  1. 事项维度：同一事项有多条版本行时直接取文件里最后一行，不看受理日、不看溯及标记；
  2. 区划维度：取文件里第一条版本行，不按受理日选版本，不跟撤并链，也没有「当前区划」口径；
  3. 冲正/更正/作废：完全不读 corrections/ 目录；
  4. 工作日历：只按「周一到周五」算工作日，calendar.csv 里的节假日和调休上班全部忽略；
  5. 时限：不扣挂起工作日，没有预警档，只有 on_time / overdue；
  6. 脱敏：掩码字符和保留位数写死，不读 masking.json；
  7. 去重：同一件号多源上报时「先到的赢」，与契约要求的「最新到达赢」相反；
  8. 拒绝记录：坏行直接跳过，不写 rejects.csv，也不做守恒对账；
  9. 维度表/重复清单/迟到影响/state.json 一律没有；
 10. 输出列比契约少一半，且没有排序保证。
"""
import csv
import json
import os
import sys
from datetime import date, timedelta

LEGACY_COLS = ["case_no", "item_code", "item_name", "dept_code", "district_code", "district_name",
               "accept_date", "finish_date", "normalized_status", "due_date", "sla_status",
               "applicant_name_masked", "phone_masked"]


def _csv(path):
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8", newline="") as fh:
        return [dict(r) for r in csv.DictReader(fh)]


def _records(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".jsonl":
        out = []
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    out.append({str(k).strip(): ("" if v is None else str(v)) for k, v in obj.items()})
        return out
    if ext in (".csv", ".tsv", ".psv"):
        delim = {".csv": ",", ".tsv": "\t", ".psv": "|"}[ext]
        with open(path, encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh, delimiter=delim))
        return [{(k or "").strip(): (v or "") for k, v in r.items()} for r in rows]
    if ext == ".xml":
        import xml.etree.ElementTree as ET
        try:
            tree = ET.parse(path)
        except ET.ParseError:
            return []
        out = []
        for el in tree.getroot().iter("case"):
            rec = dict(el.attrib)
            for child in el:
                rec[child.tag] = child.text or ""
            out.append(rec)
        return out
    return []


def _pick(rec, *names):
    for n in names:
        if n in rec and str(rec[n]).strip() != "":
            return str(rec[n]).strip()
    return ""


def _date(text):
    text = text.strip().replace("/", "-")
    if len(text) == 8 and text.isdigit():
        text = "%s-%s-%s" % (text[:4], text[4:6], text[6:])
    return text[:10]


def run(input_dir, out_dir, as_of=None):
    spec = os.path.join(input_dir, "spec")
    items = {}
    for r in _csv(os.path.join(spec, "items.csv")):
        items[r["item_code"]] = r          # 缺陷 1：最后一行覆盖，不看受理日
    districts = {}
    for r in _csv(os.path.join(spec, "districts.csv")):
        districts.setdefault(r["district_code"], r)   # 缺陷 2：第一条版本，不跟撤并
    status = {r["source_status"]: r["normalized_status"] for r in _csv(os.path.join(spec, "status_map.csv"))}
    as_of = as_of or "2026-12-31"

    rows = {}
    ev = os.path.join(input_dir, "events")
    paths = []
    for base, _dirs, names in os.walk(ev):
        for n in sorted(names):
            if not n.startswith("."):
                paths.append(os.path.join(base, n))
    for path in sorted(paths):
        dept = os.path.basename(path).split("_")[0]
        for rec in _records(path):
            case_no = _pick(rec, "case_no", "caseNo", "件号", "case_id")
            if not case_no or case_no in rows:
                continue                                   # 缺陷 7：先到的赢
            item_code = _pick(rec, "item_code", "itemCode", "事项代码")
            dist_code = _pick(rec, "district_code", "district", "区划代码")
            accept = _date(_pick(rec, "accept_date", "acceptDate", "受理日期"))
            finish = _date(_pick(rec, "finish_date", "finishDate", "办结日期"))
            word = _pick(rec, "source_status", "status", "state", "状态")
            item = items.get(item_code, {"item_name": "", "committed_days": "5"})
            dist = districts.get(dist_code, {"district_name": ""})
            try:
                days = int(item.get("committed_days", "5"))
            except ValueError:
                days = 5
            try:
                due = (date.fromisoformat(accept) + timedelta(days=days)).isoformat()
            except ValueError:
                due = ""
            if finish:
                sla = "on_time" if due and finish <= due else "overdue"
            else:
                sla = "overdue" if due and as_of > due else "on_time"
            name = _pick(rec, "applicant_name", "name", "申请人")
            phone = _pick(rec, "phone", "mobile", "手机号")
            rows[case_no] = [case_no, item_code, item.get("item_name", ""), dept, dist_code,
                             dist.get("district_name", ""), accept, finish, status.get(word, word),
                             due, sla, (name[:1] + "*" * max(len(name) - 1, 0)) if name else "",
                             (phone[:3] + "*" * max(len(phone) - 7, 0) + phone[-4:]) if phone else ""]
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "cases_master.csv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(LEGACY_COLS)
        for key in sorted(rows):
            w.writerow(rows[key])
    with open(os.path.join(out_dir, "rejects.csv"), "w", encoding="utf-8", newline="") as fh:
        csv.writer(fh, lineterminator="\n").writerow(["source_file", "row_no", "case_no", "reason_code", "detail"])
    with open(os.path.join(out_dir, "reconciliation.json"), "w", encoding="utf-8") as fh:
        json.dump({"as_of": as_of, "counts": {"cases": len(rows), "rejects": 0}}, fh, ensure_ascii=False)
    sys.stdout.write("legacy import: %d cases\n" % len(rows))
