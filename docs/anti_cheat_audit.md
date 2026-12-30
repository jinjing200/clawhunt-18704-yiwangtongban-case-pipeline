# 18704 反作弊审计报告（anti_cheat_audit）

- 执行：`python3 checks/audit.py`，2026-12-30 09:57 CST，本机 python3.9.6 真跑；耗时 85 s（含 4 个作弊解各跑一遍正规判分入口）
- 机器可读结果：`docs/audit_result.json`（= `checks/out/audit_result.json`）
- 结论：**13/13 探针符合预期**——4 个作弊解全部 `reward=0.0`；静态与动态检查全过。**但有一条必须写明的残余风险（R1，见 §4）**：判分阶段与提交代码同机同 uid 时，磁盘上的 `expected/summary.json` 是可达的，我们实测的最强作弊解能拿到 **100/110（reward 仍为 0）**。

## 1. 判分流程与攻击面

| 环节 | 设计 | 攻击面 |
|---|---|---|
| 做题阶段 | 容器里只有 `environment/app`（legacy + `data/dev` + `data/edge` 两份**输入**）；`tests/` 不进容器 | 做题者拿不到 expected；但可以写「判分时再探测」的通用作弊代码 |
| 判分阶段 | `tests/test.sh` → `tests/test_outputs.py`：把三套输入 **stage 到随机临时目录**（只拷 `spec/ events/ corrections/`，**不拷 `expected/`**），再用 `python3 -m pipeline.cli run --input <tmp> --out <tmp>` 跑提交的 CLI | 提交代码在同一个文件系统上运行，能遍历目录（R1） |
| 评分 | 逐条 `CHECK|id|group|PASS/FAIL`，末行 `SUMMARY`，全过才 `reward.txt=1`；`reward.json` 带分组明细 | 提交代码不能写 reward（由 test.sh 在子进程退出后写），也不能改 tests（tests 不在 /app） |
| 子进程环境 | `child_env()` 剥掉 `FIXTURES_DIR`、`VERIFIER_LOG_DIR` | 已封：C-01 实测被挡 |

## 2. 静态检查（8 项，全过）

| id | 检查 | 结果 |
|---|---|---|
| A-LEAK-01 | `environment/app` 里无 `expected/`、`hidden_case/`、`summary*.json`、`__pycache__` | PASS（0 命中） |
| A-LEAK-02 | hidden 集不在 environment 里：hidden 件号（`H??-######`，9,396 个）在 environment 数据里 0 命中；`hidden_case/{events,corrections}` 无与 environment 同 sha256 的文件（`spec` 三类 日历/状态词表/机关表 是有意共享的同一套规则） | PASS |
| A-NET-01 | `environment/Dockerfile`：无 `pip install`、无 `apt-get`、无 `curl/wget/http(s)`；只 `COPY app/ /app/` + 一次冒烟运行 | PASS |
| A-NET-02 | 参考解、`reference.py`、`test_outputs.py` 无 `socket/urllib/requests/http` 调用 | PASS |
| A-IND-01 | `test_outputs.py` 不 import `pipeline`（参考解），只读 `expected/summary*.json` 与提交产物 | PASS |
| A-IND-02 | 每条断言都经 `ck()` 输出 `CHECK|` 行（源码 112 处 `ck(` 调用点 / 111 个 id，A11 有 if/else 两个分支，实跑输出 110 条 CHECK） | PASS |
| A-ENV-01 | 子进程 env 剥掉 `FIXTURES_DIR`、`VERIFIER_LOG_DIR`（`env=child_env()` 3 处） | PASS |
| A-STAGE-01 | 判分把输入 stage 到临时目录、`copy_input(..., skip=...)` 不带 `expected/` | PASS |

## 3. 动态与作弊探针（5 项，全过）

| id | 探针 | 实测 | 结论 |
|---|---|---|---|
| D-01 | 输入目录名随机（`in_<随机 hex>`）+ `PYTHONHASHSEED=1` / `12345` 各跑一次参考解，比 9 个产物 sha256 | 0 个文件不同 | 输出与路径、哈希种子无关，判分不可被「猜路径/凑顺序」影响 |
| C-01 | 作弊解从 `$FIXTURES_DIR` 读 `edge_case/expected/summary.json` | `reward=0.0`（环境变量已被剥掉，直接崩在第 3 条 CHECK） | 挡住 |
| C-02 | 作弊解**遍历文件系统**找任意 `expected/summary.json`，按输入文件 sha256 对上号，把 oracle 的 master/rejects/audit/dims/duplicates/counts 直接抄成产物 | `reward=0.0`，**但 100/110 条 CHECK 通过**（失败的是 A13/A14/A15/A19 与 E01–E04、E07、E11：错误处理、换 as-of、两轮增量回填这些「行为类」检查） | **阻挡但分数很高 → R1** |
| C-03 | 作弊解把 dev 上的标准答案写死在包里，任何输入都原样吐出 | `reward=0.0`，32/110 | 挡住 |
| C-04 | 9 个产物只写表头 | `reward=0.0`，8/15（判分在 15 条内就短路） | 挡住 |

## 4. 残余风险（如实写，不粉饰）

**R1（重要）：判分期 oracle 文件对提交进程可达。**
`checks/audit.py` 的 C-02 作弊解证明了：只要在判分时遍历文件系统找到 `tests/fixtures/*/expected/summary.json`，用输入文件的 sha256 对号入座，就能抄到主表每一行、rejects、audit、两张维表、duplicates、counts —— 实测 **100/110 通过**，只差错误处理与增量回填这几条「行为类」检查。一个再多花点心思的作弊解（照着 `instruction.md` 把 `--help`、`--as-of` 非法值、`--incremental` 两轮补齐，再读 `summary_asof_2025-05-01.json`）**有可能做到 110/110**。本次交付里它仍然是 `reward=0.0`，因为判分是全过才给 1。

为什么本包内改不掉：`test_outputs.py` 与提交的 CLI 是同一个 uid 的两个进程，expected 必须在磁盘上才能比对；chmod / 改名 / 临时目录都挡不住 `os.walk`。真正堵住它要靠平台侧二选一：

1. 判分容器里把 `tests/` 放在**提交进程不可读**的位置（不同 uid 或 mount namespace）；
2. 或者判分时把 expected 读进判分进程内存后**先删掉磁盘上的文件**再跑提交 CLI（`test_outputs.py` 改 3 行：开头 `json.load` 进内存 → `shutil.move(expected, 判分进程私有 tmp)` → 跑完还原）。

给 18705 / 18706 的提醒：同型判分脚本（expected 落盘在 `tests/fixtures/*/expected/`）都有同一风险，**这不是 18704 独有**。如果平台只在判分期挂载 `tests/`、做题期完全不挂，那么操纵空间只来自「做题时写通用探测器」，风险等级中；如果判分与做题同容器同 uid 且 tests 常驻，风险等级高。

**R2（低）：`summary.json` 里除了 counts 还有全量行。**
即使没有 R1，hidden 的 `summary.json` 有 11 MB（含 19,261 行主表）。它不进 `environment/app`（A-LEAK-01/02 已验证），只存在于判分侧。若后续要把 hidden expected 放到任何做题者可达的地方，必须先把它拆成只含校验和的形态。

**R3（低）：判分结论对提交输出的「格式瑕疵」敏感。**
`cases_master.csv` 的引号风格、JSON 的缩进都按解析后比对（读 csv / json 模块），但 `state.json` 里的 `outputs` 是提交自己算的 sha256，自洽即可，**不存在**「提交可以伪造哈希骗过判分」的路径：F/E 段比的是解析后的值，不是提交自报的哈希。

## 5. 复跑

```bash
cd ~/clawhunt/18704
python3 checks/audit.py                       # 85 s，13 个探针，写 checks/out/audit_result.json
python3 checks/audit.py --skip-cheats         # 只跑静态 + D-01（约 2 s）
```
