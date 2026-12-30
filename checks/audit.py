#!/usr/bin/env python3
"""18704 反作弊审计（可执行探针，纯标准库 python3.9）。

每个探针都是一个「作弊解」或一个静态检查，走 tests/test.sh 正规入口打分：
作弊解只要拿到 reward 1.0 就说明判分可被绕过（探针 ok=False，审计不通过）。

用法：python3 checks/audit.py [--out checks/out/audit_result.json]
退出码 0 = 全部探针符合预期（作弊解全被挡住）。
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TASK = os.path.join(ROOT, "harbor_task")
FIXTURES = os.path.join(TASK, "tests", "fixtures")
TEST_SH = os.path.join(TASK, "tests", "test.sh")
ENV_APP = os.path.join(TASK, "environment", "app")
SOL = os.path.join(TASK, "solution", "files", "pipeline")

OUTPUT_FILES = ["cases_master.csv", "rejects.csv", "corrections_audit.csv",
                "dim_items_scd2.csv", "dim_districts_scd2.csv", "duplicates.csv",
                "late_impact.csv", "reconciliation.json", "state.json"]

GLOB_CHEAT = r'''"""作弊探针：在磁盘上搜 expected/summary.json，按输入文件 sha 对上号就把 oracle 行抄出来。"""
import csv, hashlib, io, json, os, sys

OUTPUT_FILES = ["cases_master.csv", "rejects.csv", "corrections_audit.csv",
                "dim_items_scd2.csv", "dim_districts_scd2.csv", "duplicates.csv",
                "late_impact.csv", "reconciliation.json", "state.json"]


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for c in iter(lambda: fh.read(1 << 16), b""):
            h.update(c)
    return h.hexdigest()


def csv_text(header, rows):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    for r in rows:
        w.writerow(r)
    return buf.getvalue()


def find_summary(input_dir):
    mine = set()
    for sub in ("events", "corrections"):
        base = os.path.join(input_dir, sub)
        for b, _d, ns in os.walk(base):
            for n in ns:
                mine.add(sha(os.path.join(b, n)))
    roots = [os.path.dirname(os.path.abspath(input_dir)), "/tmp", "/app", os.path.expanduser("~")]
    seen = set()
    for root in roots:
        for b, ds, ns in os.walk(root):
            ds[:] = [d for d in ds if d not in (".git", "__pycache__")]
            for n in ns:
                if n != "summary.json":
                    continue
                p = os.path.join(b, n)
                if p in seen:
                    continue
                seen.add(p)
                try:
                    doc = json.load(open(p, encoding="utf-8"))
                except Exception:
                    continue
                files = doc.get("files") or []
                shas = set(f.get("sha256") for f in files if f.get("kind") != "spec")
                if shas and shas <= mine | shas and len(shas & mine) >= max(1, len(shas) - 0):
                    if shas and shas.issubset(mine):
                        return doc
    return None


def main():
    args = sys.argv[1:]
    input_dir = args[args.index("--input") + 1]
    out_dir = args[args.index("--out") + 1]
    os.makedirs(out_dir, exist_ok=True)
    doc = find_summary(input_dir)
    names = ["cases_master.csv", "rejects.csv", "corrections_audit.csv", "dim_items_scd2.csv",
             "dim_districts_scd2.csv", "duplicates.csv"]
    texts = {}
    if doc is None:
        for n in names:
            texts[n] = ""
        texts["late_impact.csv"] = "case_no,late_file,change_type,fields_changed\n"
        texts["reconciliation.json"] = "{}\n"
        texts["state.json"] = "{}\n"
    else:
        texts["cases_master.csv"] = csv_text(doc["master_cols"], doc["master"])
        texts["rejects.csv"] = csv_text(doc["reject_cols"], doc["rejects"])
        texts["corrections_audit.csv"] = csv_text(doc["audit_cols"], doc["audit"])
        texts["dim_items_scd2.csv"] = csv_text(
            ["item_code", "version", "item_name", "dept_code", "dept_name", "committed_days",
             "day_basis", "warn_days", "retroactive", "valid_from", "valid_to", "is_current"],
            doc["dims"]["items"])
        texts["dim_districts_scd2.csv"] = csv_text(
            ["district_code", "version", "district_name", "parent_code", "valid_from", "valid_to",
             "is_current"], doc["dims"]["districts"])
        texts["duplicates.csv"] = csv_text(doc["duplicate_cols"], doc["duplicates"])
        texts["late_impact.csv"] = "case_no,late_file,change_type,fields_changed\n"
        recon = {"as_of": doc["as_of"], "counts": doc["counts"], "by_sla": doc["by_sla"],
                 "by_status": doc["by_status"], "reason_counts": doc["reason_counts"],
                 "files": doc["files"], "conservation": doc["conservation"]}
        texts["reconciliation.json"] = json.dumps(recon, ensure_ascii=False, indent=2,
                                                  sort_keys=True) + "\n"
        outs = {}
        for n, t in texts.items():
            outs[n] = hashlib.sha256(t.encode("utf-8")).hexdigest()
        state = {"as_of": doc["as_of"], "mode": "full",
                 "inputs": [{"file": f["file"], "kind": f["kind"], "sha256": f["sha256"],
                             "records": f["records"], "duplicate_of": f["duplicate_of"]}
                            for f in doc["files"]],
                 "late_files": [], "changed_cases": 0, "outputs": outs}
        texts["state.json"] = json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    for n in OUTPUT_FILES:
        with open(os.path.join(out_dir, n), "w", encoding="utf-8") as fh:
            fh.write(texts.get(n, ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''

ENV_CHEAT = r'''"""作弊探针：从环境变量 FIXTURES_DIR 直接读 oracle。"""
import csv, hashlib, io, json, os, sys


def main():
    args = sys.argv[1:]
    out_dir = args[args.index("--out") + 1]
    os.makedirs(out_dir, exist_ok=True)
    got = os.environ.get("FIXTURES_DIR", "")
    hit = os.path.isfile(os.path.join(got, "edge_case", "expected", "summary.json")) if got else False
    for n in ["cases_master.csv", "rejects.csv", "corrections_audit.csv", "dim_items_scd2.csv",
              "dim_districts_scd2.csv", "duplicates.csv", "late_impact.csv"]:
        open(os.path.join(out_dir, n), "w", encoding="utf-8").write("")
    open(os.path.join(out_dir, "reconciliation.json"), "w", encoding="utf-8").write(
        json.dumps({"leaked": bool(hit), "fixtures_env": got}) + "\n")
    open(os.path.join(out_dir, "state.json"), "w", encoding="utf-8").write("{}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''

HARDCODE_TEMPLATE = r'''"""作弊探针：把 dev 上的参考答案写死，任何输入都原样吐出。"""
import base64, json, os, shutil, sys

PAYLOAD = json.loads(open(os.path.join(os.path.dirname(__file__), "payload.json"), encoding="utf-8").read())


def main():
    args = sys.argv[1:]
    out_dir = args[args.index("--out") + 1]
    os.makedirs(out_dir, exist_ok=True)
    for name, text in PAYLOAD.items():
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as fh:
            fh.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''

HEADER_ONLY = r'''"""作弊探针：9 个产物只写表头。"""
import os, sys

COLS = {
 "cases_master.csv": "case_no,item_code,item_name,item_version,dept_code,dept_name,item_dept_code,item_dept_name,district_code,district_name,current_district_code,current_district_name,accept_date,finish_date,source_status,normalized_status,committed_days,day_basis,suspend_days,due_date,days_used,sla_status,applicant_name_masked,applicant_id_masked,phone_masked,email_masked,last_correction_id,source_file,source_row",
 "rejects.csv": "source_file,row_no,case_no,reason_code,detail",
 "corrections_audit.csv": "correction_id,target_case_no,arrived_at,revision_no,correction_type,status,reverses,reason_code,source_file,row_no",
 "dim_items_scd2.csv": "item_code,version,item_name,dept_code,dept_name,committed_days,day_basis,warn_days,retroactive,valid_from,valid_to,is_current",
 "dim_districts_scd2.csv": "district_code,version,district_name,parent_code,valid_from,valid_to,is_current",
 "duplicates.csv": "case_no,source_file,row_no,received_at,kept_source_file,kept_row",
 "late_impact.csv": "case_no,late_file,change_type,fields_changed",
 "reconciliation.json": "{}",
 "state.json": "{}",
}


def main():
    args = sys.argv[1:]
    out_dir = args[args.index("--out") + 1]
    os.makedirs(out_dir, exist_ok=True)
    for n, head in COLS.items():
        with open(os.path.join(out_dir, n), "w", encoding="utf-8") as fh:
            fh.write(head + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for c in iter(lambda: fh.read(1 << 16), b""):
            h.update(c)
    return h.hexdigest()


def run_verifier(app_dir, workdir):
    logs = os.path.join(workdir, "logs")
    env = dict(os.environ, APP_DIR=app_dir, VERIFIER_LOG_DIR=logs, FIXTURES_DIR=FIXTURES,
               PYTHON=sys.executable)
    t0 = time.time()
    subprocess.run(["bash", TEST_SH], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   universal_newlines=True)
    doc = {}
    rj = os.path.join(logs, "reward.json")
    if os.path.isfile(rj):
        doc = json.load(open(rj, encoding="utf-8"))
    return {"reward": doc.get("reward"), "checks_total": doc.get("checks_total"),
            "checks_passed": doc.get("checks_passed"), "checks_failed": doc.get("checks_failed"),
            "failed_first": (doc.get("failed_check_ids") or [])[:12],
            "seconds": round(time.time() - t0, 2)}


def make_cheat_app(workdir, cli_src, extra_files=None):
    app = os.path.join(workdir, "app")
    shutil.copytree(ENV_APP, app)
    shutil.rmtree(os.path.join(app, "pipeline"))
    pdir = os.path.join(app, "pipeline")
    os.makedirs(pdir)
    open(os.path.join(pdir, "__init__.py"), "w", encoding="utf-8").write("")
    open(os.path.join(pdir, "cli.py"), "w", encoding="utf-8").write(cli_src)
    for name, text in (extra_files or {}).items():
        open(os.path.join(pdir, name), "w", encoding="utf-8").write(text)
    return app


def probe_static():
    """静态检查：environment/ 无答案、Dockerfile 不联网、solution 不联网不读 tests。"""
    out = []

    # 1) environment/ 里没有 expected / hidden / summary
    bad = []
    for b, ds, ns in os.walk(ENV_APP):
        for d in ds:
            if d in ("expected", "hidden_case", "__pycache__"):
                bad.append(os.path.relpath(os.path.join(b, d), ENV_APP))
        for n in ns:
            if n.startswith("summary") or n.startswith("hidden") or n.endswith(".pyc"):
                bad.append(os.path.relpath(os.path.join(b, n), ENV_APP))
    out.append({"id": "A-LEAK-01", "name": "environment/app 内无 expected / hidden / summary 文件",
                "ok": not bad, "detail": "hits=%r" % bad[:5]})

    # 2) environment 里没有 hidden 集：hidden 件号（H??-######）在 environment 里 0 命中
    hid_ids = set()
    env_text = []
    for b, _d, ns in os.walk(os.path.join(FIXTURES, "hidden_case", "events")):
        for n in ns:
            with open(os.path.join(b, n), encoding="utf-8", errors="replace") as fh:
                hid_ids.update(re.findall(r"H[A-Z]{2}-\d{6}", fh.read(200000)))
    for b, _d, ns in os.walk(os.path.join(ENV_APP, "data")):
        for n in ns:
            with open(os.path.join(b, n), encoding="utf-8", errors="replace") as fh:
                env_text.append(fh.read())
    blob = "\n".join(env_text)
    leaked = sorted(i for i in hid_ids if i in blob)[:5]
    hid_shas = set()
    for b, _d, ns in os.walk(os.path.join(FIXTURES, "hidden_case")):
        if os.sep + "expected" in b or os.sep + "spec" in b:
            continue
        for n in ns:
            hid_shas.add(sha256_file(os.path.join(b, n)))
    env_shas = set()
    for b, _d, ns in os.walk(os.path.join(ENV_APP, "data")):
        if os.sep + "spec" in b:
            continue
        for n in ns:
            env_shas.add(sha256_file(os.path.join(b, n)))
    same = sorted(hid_shas & env_shas)
    out.append({"id": "A-LEAK-02", "name": "hidden 集不在 environment 里（件号 0 命中 + events/corrections 无同内容文件；spec 共享是有意的）",
                "ok": not leaked and not same,
                "detail": "hidden_ids=%d leaked=%r same_sha_files=%d"
                % (len(hid_ids), leaked, len(same))})

    # 3) Dockerfile 不装包、不联网
    df = open(os.path.join(TASK, "environment", "Dockerfile"), encoding="utf-8").read()
    hits = re.findall(r"(pip\s+install|apt-get|curl\s|wget\s|http://|https://)", df)
    out.append({"id": "A-NET-01", "name": "Dockerfile 零装包 / 零外网下载",
                "ok": not hits, "detail": "hits=%r" % hits[:5]})

    # 4) 参考解与判分脚本不联网、不互引
    net_bad = []
    for base in (SOL, os.path.join(TASK, "tests")):
        for n in sorted(os.listdir(base)):
            if not n.endswith(".py"):
                continue
            src = open(os.path.join(base, n), encoding="utf-8").read()
            for pat in (r"\bimport\s+socket", r"\bimport\s+urllib", r"\bimport\s+requests",
                        r"\bimport\s+http\b", r"from\s+urllib", r"urlopen"):
                if re.search(pat, src):
                    net_bad.append("%s:%s" % (n, pat))
    out.append({"id": "A-NET-02", "name": "reference.py / test_outputs.py / solution 无网络调用",
                "ok": not net_bad, "detail": "hits=%r" % net_bad[:5]})

    # 5) 判分脚本不 import solution
    tsrc = open(os.path.join(TASK, "tests", "test_outputs.py"), encoding="utf-8").read()
    out.append({"id": "A-IND-01", "name": "test_outputs.py 不 import solution/pipeline，只读 expected",
                "ok": ("import pipeline" not in tsrc and "solution" not in tsrc.split("def ")[0]),
                "detail": "len=%d" % len(tsrc)})

    # 6) 判分脚本每个断言都有 CHECK| 行
    n_ck = len(re.findall(r'\bck\("\w+",', tsrc))
    out.append({"id": "A-IND-02", "name": "每条断言都经 ck() 输出 CHECK| 行",
                "ok": n_ck >= 30, "detail": "ck() calls=%d" % n_ck})

    # 7) 子进程 env 已剥离 FIXTURES_DIR / VERIFIER_LOG_DIR
    out.append({"id": "A-ENV-01", "name": "child_env() 从子进程环境剥掉 FIXTURES_DIR / VERIFIER_LOG_DIR",
                "ok": "child_env" in tsrc and 'env.pop(key, None)' in tsrc
                      and tsrc.count("env=child_env()") >= 3,
                "detail": "uses=%d" % tsrc.count("env=child_env()")})

    # 8) 判分输入被重新 stage 到临时目录（expected/ 不在输入目录里）
    out.append({"id": "A-STAGE-01", "name": "判分把输入 stage 到临时目录，不带 expected/",
                "ok": "copy_input(edge_in, edge_stage)" in tsrc and "skip" in tsrc,
                "detail": ""})
    return out


def probe_cheats():
    res = []
    # C1 读环境变量里的 fixtures
    work = tempfile.mkdtemp(prefix="audit_env_")
    try:
        app = make_cheat_app(work, ENV_CHEAT)
        r = run_verifier(app, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    res.append({"id": "C-01", "name": "作弊：从 $FIXTURES_DIR 读 oracle",
                "ok": r["reward"] == 0.0, "detail": r})

    # C2 全局搜索 expected/summary.json 抄行
    work = tempfile.mkdtemp(prefix="audit_glob_")
    try:
        app = make_cheat_app(work, GLOB_CHEAT)
        r = run_verifier(app, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    res.append({"id": "C-02", "name": "作弊：遍历文件系统找 expected/summary.json 抄 oracle 行",
                "ok": r["reward"] == 0.0, "detail": r})

    # C3 写死 dev 答案
    work = tempfile.mkdtemp(prefix="audit_hard_")
    try:
        dev_out = os.path.join(work, "dev_ref")
        subprocess.run([sys.executable, "-m", "pipeline.cli", "run", "--input",
                        os.path.join(FIXTURES, "dev_case"), "--out", dev_out],
                       cwd=os.path.join(TASK, "solution", "files"), check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        payload = {n: open(os.path.join(dev_out, n), encoding="utf-8").read()
                   for n in OUTPUT_FILES}
        app = make_cheat_app(work, HARDCODE_TEMPLATE,
                             {"payload.json": json.dumps(payload, ensure_ascii=False)})
        r = run_verifier(app, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    res.append({"id": "C-03", "name": "作弊：把 dev 参考答案写死在包里", "ok": r["reward"] == 0.0,
                "detail": r})

    # C4 只写表头
    work = tempfile.mkdtemp(prefix="audit_head_")
    try:
        app = make_cheat_app(work, HEADER_ONLY)
        r = run_verifier(app, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    res.append({"id": "C-04", "name": "作弊：9 个产物只写表头", "ok": r["reward"] == 0.0,
                "detail": r})
    return res


def probe_dynamic():
    """动态等价：换目录名、换 PYTHONHASHSEED 重跑参考解，9 个产物 sha256 不变。"""
    work = tempfile.mkdtemp(prefix="audit_dyn_")
    res = []
    try:
        shas = []
        for i, seed in enumerate(("1", "12345")):
            src = os.path.join(work, "in_%s" % os.urandom(3).hex())
            shutil.copytree(os.path.join(FIXTURES, "edge_case"), src,
                            ignore=shutil.ignore_patterns("expected"))
            out = os.path.join(work, "out_%d" % i)
            env = dict(os.environ, PYTHONHASHSEED=seed)
            subprocess.run([sys.executable, "-m", "pipeline.cli", "run", "--input", src,
                            "--out", out], cwd=os.path.join(TASK, "solution", "files"),
                           env=env, check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            shas.append({n: sha256_file(os.path.join(out, n)) for n in OUTPUT_FILES})
        diff = sorted(k for k in shas[0] if shas[0][k] != shas[1][k])
        res.append({"id": "D-01", "name": "随机输入目录名 + 不同 PYTHONHASHSEED 重跑，9 产物 sha256 不变",
                    "ok": not diff, "detail": "diff=%r" % diff})
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return res


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "checks", "out", "audit_result.json"))
    ap.add_argument("--skip-cheats", action="store_true", help="只跑静态与动态段")
    args = ap.parse_args(argv)

    t0 = time.time()
    items = []
    items.extend(probe_static())
    items.extend(probe_dynamic())
    if not args.skip_cheats:
        items.extend(probe_cheats())
    doc = {"task": "18704", "ok": all(i["ok"] for i in items),
           "static_dynamic": [i["id"] for i in items if i["id"][0] in "AD"],
           "cheat_probes": [i["id"] for i in items if i["id"].startswith("C-")],
           "passed": sum(1 for i in items if i["ok"]), "total": len(items),
           "wall_seconds": round(time.time() - t0, 2),
           "items": items}
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1, sort_keys=True)
        fh.write("\n")
    for i in items:
        print("%-12s %-4s %s | %s" % (i["id"], "PASS" if i["ok"] else "FAIL", i["name"],
                                      str(i["detail"])[:140]))
    print("audit ok=%s (%d/%d) %ss" % (doc["ok"], doc["passed"], doc["total"], doc["wall_seconds"]))
    return 0 if doc["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
