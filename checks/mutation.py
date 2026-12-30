#!/usr/bin/env python3
"""Single-point mutation suite for the 18704 reference solution.

Each mutant patches exactly one line/expression in solution/files/pipeline/*.py,
re-installs it over a copy of environment/app and re-runs tests/test_outputs.py.
A mutant is "caught" when at least one check fails (reward 0).
The equivalence mutant must still pass 110/110.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TASK = os.path.join(ROOT, "harbor_task")
FIXTURES = os.path.join(TASK, "tests", "fixtures")
TEST = os.path.join(TASK, "tests", "test_outputs.py")
ENV_APP = os.path.join(TASK, "environment", "app")
SOL = os.path.join(TASK, "solution", "files", "pipeline")

# (id, file, old, new, expect, description)
MUTANTS = [
    ("MUT-01", "sla.py",
     'status = "warning" if remaining <= item["warn_days"] else "normal"',
     'status = "warning" if remaining < item["warn_days"] else "normal"',
     "fail", "预警边界 off-by-one：剩余天数 == 预警阈值时判 normal"),
    ("MUT-02", "sla.py",
     'due = cal.add(row["accept_date"], item["committed_days"] + row["suspend_days"], basis)',
     'due = cal.add(row["accept_date"], item["committed_days"], basis)',
     "fail", "到期日不减挂起工作日"),
    ("MUT-03", "spec.py",
     'ov = self.overrides.get(d.isoformat())\n        if ov is None:\n            return d.weekday() < 5\n        return ov == "workday"',
     'return d.weekday() < 5',
     "fail", "日历忽略 calendar.csv 的节假日与调休上班"),
    ("MUT-04", "spec.py",
     'if retro:\n            chosen = max(retro, key=lambda r: (r["effective_from"], r["version"]))',
     'if False:\n            chosen = max(retro, key=lambda r: (r["effective_from"], r["version"]))',
     "fail", "忽略溯及版本，永远只用受理日版本"),
    ("MUT-05", "normalize.py",
     'if dept_code not in spec.depts:\n        return None, "unknown_dept", dept_code',
     'if False:\n        return None, "unknown_dept", dept_code',
     "fail", "未登记的委办局文件前缀不再被拒（会直接进主表）"),
    ("MUT-06", "spec.py",
     'for _ in range(5):\n            ms = [m for m in self.merges',
     'for _ in range(0):\n            ms = [m for m in self.merges',
     "fail", "区划撤并不跟随，current_district 永远是受理时区划"),
    ("MUT-07", "spec.py",
     'return v[:pre] + mask_char * (len(v) - pre - suf) + (v[-suf:] if suf else "")',
     'return v[:pre] + mask_char * (len(v) - pre - suf + 1) + (v[-suf:] if suf else "")',
     "fail", "脱敏长度多一位"),
    ("MUT-08", "normalize.py",
     'if finish and finish < accept:\n        return None, "finish_before_accept", ""',
     'if False and finish and finish < accept:\n        return None, "finish_before_accept", ""',
     "fail", "办结早于受理的脏数据不再被拒"),
    ("MUT-09", "cli.py",
     'for row in sorted(candidates, key=lambda r: (r["received_at"], r["source_file"], r["source_row"])):',
     'for row in sorted(candidates, key=lambda r: (r["received_at"], r["source_file"], r["source_row"]), reverse=True):',
     "fail", "同件号多源上报去重改成「先到的赢」"),
    ("MUT-10", "corrections.py",
     'prev_row["last_correction_id"] = cid',
     'prev_row["last_correction_id"] = prev_cid',
     "fail", "冲正后 last_correction_id 指回被冲正那条"),
    ("MUT-11", "corrections.py",
     'if cid in seen:\n            rejected(item, "duplicate_correction", "duplicate correction_id")\n            continue',
     'if False:\n            rejected(item, "duplicate_correction", "duplicate correction_id")\n            continue',
     "fail", "重复 correction_id 不再被拒"),
    ("MUT-12", "cli.py",
     'dups.append([key, old["source_file"], old["source_row"], old["received_at"],\n                         row["source_file"], row["source_row"]])',
     'pass',
     "fail", "duplicates.csv 不再记录被覆盖的落选行"),
    ("MUT-13", "reconcile.py",
     '"cases_closed": sum(1 for r in master_rows if r[13] and r[15] != "void"),',
     '"cases_closed": sum(1 for r in master_rows if r[13]),',
     "fail", "作废件被计入已办结"),
    ("MUT-14", "cli.py",
     'change, fields = "updated", ",".join(sorted(changed))',
     'change, fields = "updated", ",".join(changed)',
     "fail", "迟到影响清单的字段列表不再按字母序"),
    ("MUT-15", "extract.py",
     '"phone": ("phone", "mobile", "手机号"),',
     '"phone": ("phone", "手机号"),',
     "fail", "camelCase 别名 mobile 丢失，jy 来源手机号脱敏为空"),
    ("MUT-16", "normalize.py",
     'if normalized is None or normalized not in NORMALIZED:\n        return None, "unknown_status_word", status_word',
     'if normalized is None:\n        normalized = status_word',
     "fail", "未知状态词直接透传而不是进 rejects"),
    ("EQ-01", "cli.py",
     'for name in sorted(texts):',
     'for name in sorted(texts, key=lambda n: n):',
     "pass", "等价变异：排序键等价写法，产物必须逐字节不变"),
]


def run_suite(app_dir):
    env = dict(os.environ, APP_DIR=app_dir, FIXTURES_DIR=FIXTURES, PYTHON=sys.executable)
    t0 = time.time()
    p = subprocess.run([sys.executable, TEST], env=env, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True)
    total = passed = failed = None
    failed_ids = []
    for line in p.stdout.splitlines():
        if line.startswith("SUMMARY|"):
            fields = dict(kv.split("=", 1) for kv in line.split("|")[1:])
            total, passed, failed = int(fields["total"]), int(fields["passed"]), int(fields["failed"])
        elif line.startswith("CHECK|"):
            parts = line.split("|")
            if len(parts) > 3 and parts[3] != "PASS":
                failed_ids.append(parts[1])
    return {"rc": p.returncode, "total": total, "passed": passed, "failed": failed,
            "failed_ids": failed_ids, "secs": round(time.time() - t0, 2),
            "tail": "\n".join(p.stdout.splitlines()[-3:])}


def make_app(workdir, mutate=None):
    app = os.path.join(workdir, "app")
    shutil.copytree(ENV_APP, app)
    shutil.rmtree(os.path.join(app, "pipeline"))
    shutil.copytree(SOL, os.path.join(app, "pipeline"))
    if mutate is not None:
        mid, fname, old, new, expect, desc = mutate
        path = os.path.join(app, "pipeline", fname)
        src = open(path, encoding="utf-8").read()
        n = src.count(old)
        if n != 1:
            raise SystemExit("mutant %s: pattern occurs %d times in %s" % (mid, n, fname))
        open(path, "w", encoding="utf-8").write(src.replace(old, new))
    return app


def run_all():
    results = []
    for mut in MUTANTS:
        work = tempfile.mkdtemp(prefix="mut_%s_" % mut[0])
        try:
            app = make_app(work, mut)
            res = run_suite(app)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        if mut[4] == "fail":
            caught = res["rc"] != 0 and res["failed"] and res["failed"] > 0
        else:
            caught = res["rc"] == 0 and res["failed"] == 0
        results.append({
            "id": mut[0], "file": mut[1], "description": mut[5], "expected": mut[4],
            "verdict": "pass" if caught else "fail",
            "rc": res["rc"], "checks_total": res["total"], "checks_passed": res["passed"],
            "checks_failed": res["failed"], "failed_check_ids": res["failed_ids"][:8],
            "seconds": res["secs"],
        })
    return results


if __name__ == "__main__":
    import json
    res = run_all()
    for r in res:
        print("%s %s %s failing=%s" % (r["id"], r["verdict"], r["checks_passed"], r["checks_failed"]))
    print(json.dumps(res, ensure_ascii=False, indent=1))
