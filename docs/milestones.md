# 18704 里程碑拆解（milestones）

题目：`18704`「一网通办」办件主题库数据管道重构（B4 · 政务系统 · expert · `#09691`）。
拆解原则：每个里程碑都有**可跑出来的检查点**（命令 → 预期数字），人能照着复核。

## 依赖图

```mermaid
graph TD
  M1["M1 契约与数据模型<br/>29 列主表 / 9 产物 / 20 reason_code<br/>0.5 人天"] --> M2["M2 三套合成数据 + 独立预言机<br/>dev / edge / hidden<br/>1.0 人天"]
  M1 --> M3["M3 起始工程 legacy（有真实缺陷）<br/>0.5 人天"]
  M2 --> M4["M4 参考解 pipeline（8 模块）<br/>1.0 人天"]
  M3 --> M5["M5 判分脚本 test_outputs.py 110 CHECK<br/>0.75 人天"]
  M4 --> M5
  M5 --> M6["M6 反作弊审计 + 变异 + 模型试做 + 文档<br/>0.75 人天"]
  M4 --> M6
  M6 --> M7["M7 交付：meta 清单 / README / SOURCES<br/>0.25 人天"]
  M6 -.->|"R1 残余风险给平台侧"| P["平台/首领复核：判分期隔离 tests/"]
```

人天合计：**约 4.75 人天**（专家 6h 估时的 6 倍工程量，因为要同时交付数据生成器、独立预言机、判分器、起始工程与四份审计记录；做题者只做 M4 那一格，估 6 小时）。

## 里程碑与检查点

| # | 里程碑 | 产出 | 检查点（命令 → 预期） | 人天 |
|---|---|---|---|---|
| M1 | 契约冻结 | `instruction.md`（35 KB，17 节（§0–§16））、`task.toml`；9 个产物名、7 张表列序、20 个 reason_code 闭集、13 个 counts 键、CLI 退出码 | `python3 -c "import tomllib"`（3.9 无，用 `grep -c '^\[' task.toml`）→ 7 个段；`grep -c 'reason_code' instruction.md` → 出现在 §4.1 闭集；`wc -c instruction.md` → 35,279 | 0.5 |
| M2 | 数据与预言机 | `tests/fixtures/reference.py`（771 行，**独立实现**，不 import solution）、`gen_fixtures.py`（726 行，seeded）、三套数据 + expected | 见下表「三套数据规模」；`python3 -c` 读 `expected/summary.json` → `conservation.ok is True` | 1.0 |
| M3 | 起始工程 | `environment/app/pipeline/{legacy.py,cli.py}`（能跑、口径全错，缺陷 10 条与题面 §15 一一对应）、`data/dev` + `data/edge` 输入、`Dockerfile` | `docker`/本机 `python3 -m pipeline.cli run --input data/dev --out /tmp/x` → 退出 0，但只出 13 列；test_outputs 在 legacy 上 20/110、reward 0 | 0.5 |
| M4 | 参考解 | `solution/files/pipeline/` 9 个模块（spec/sla/extract/normalize/corrections/reconcile/export/cli/__init__）、`solution/solve.sh` | `APP_DIR=… bash tests/test.sh` → `reward.txt=1`，`reward.json: checks_passed=110`；edge 0.04 s、dev 0.09 s、hidden 1.35 s | 1.0 |
| M5 | 判分脚本 | `tests/test_outputs.py`（47 KB，110 条 CHECK，6 组）、`tests/test.sh`（写 `reward.txt`/`reward.json`） | `python3 checks/verify.py --mode oracle` → PASS，reward 1.0、110/110、2.2 s；`--mode empty` → reward 0.0 | 0.75 |
| M6 | 审计三件 | `checks/verify.py`（4 模式）、`checks/mutation.py`（17 个变异）、`checks/audit.py`（13 个探针）、`docs/mutation_report.md`+json、`docs/anti_cheat_audit.md`+json、`docs/model_trial.md`、`docs/telemetry.md`+json | `python3 checks/verify.py --mode all` → 四段 PASS（oracle 1.0 / empty 0.0 / 16/16 变异被抓 / 1/1 等价仍过 / 三套数据重跑哈希一致）；`python3 checks/audit.py` → 13/13 | 0.75 |
| M7 | 交付物 | `README.md`（AC1–6 对照表）、`SOURCES.md`、`meta.json`、`meta-files.json`、`PROGRESS.log`、`.github/workflows/verify.yml` | `python3 tools/mkmeta.py` → 读回逐文件 sha256 一致（0 mismatch） | 0.25 |

## 三套数据规模（真跑，写进 expected/meta.json 与 summary.json）

| 集 | 事件记录 | 冲正记录 | 主表行 | rejects | 审计行 | 文件数（含 spec） | 可见性 |
|---|---|---|---|---|---|---|---|
| edge | 40 | 20 | 22 | 21 | 20 | 23 | 可见（`environment/app/data/edge` 与 `fixtures/edge_case` 同源） |
| dev | 1,209 | 2,000 | 1,194 | 13 | 2,000 | 19 | 可见（`environment/app/data/dev`） |
| hidden | 20,002 | 30,000 | 19,261 | — | 30,000 | 20 | 不可见（只在 `tests/fixtures/hidden_case`） |

- 基准日：dev / edge 为 `2026-12-31`；hidden 为 `2027-02-28`（三套不同，防硬编码）。
- 区划/事项编码：dev、edge 用 `IT01…`/`31xxxx`，hidden 用 `H01…`/`33xxxx`（另一座城市的域，防抄 dev 答案）。

## 逐里程碑「怎么算过」

1. **M1 过**：`instruction.md` 里能查到每一条判分断言对应的规则；G0 门禁 G01/G02 两项。
2. **M2 过**：`reference.py` 生成的 expected 与参考解产物逐字段 0 差异（F02–F19 在 dev/edge/hidden 三套都比了）；预言机与参考解是两份独立代码，互相印证。
3. **M3 过**：legacy 在 dev 上能跑（Dockerfile 里就做了冒烟），但 `checks/verify.py --mode empty` 给出 `reward 0.0`。
4. **M4 过**：`checks/verify.py --mode oracle` PASS。
5. **M5 过**：`checks/verify.py --mode empty` PASS 且 `--mode determinism` PASS。
6. **M6 过**：`checks/verify.py --mode all` 与 `checks/audit.py` 都退出 0。
7. **M7 过**：`tools/mkmeta.py` 读回 0 mismatch；`README.md` AC1–6 六行都有「文件 → 命令 → 预期」。

## 关键路径与风险

| 风险 | 影响 | 处置 |
|---|---|---|
| 预言机与参考解同源 → 一起算错也判过 | 判分失效 | 两份代码分开写、只共享契约（`reference.py` 771 行独立实现；MUT/EQ 变异测试额外验证判分敏感度） |
| 三套数据同 seed → 过拟合 | hidden 白放 | hidden 用不同前缀（H）、不同基准日（2027-02-28）、不同规模（20k×30k）、不同区划编码（33xxxx） |
| 判分期 oracle 在磁盘上可达 | 作弊解高分（实测 100/110 但 reward 0） | 已写进 `docs/anti_cheat_audit.md` R1，给出两条平台侧修法；本包内已做的：剥 env、输入 stage 到随机临时目录 |
| 时间预算：12-31 12:00 要可复核包 | 迟交 | M1–M5 在 09:30 前完成；09:37 时点只剩 M6 文档与 M7 清单 |
