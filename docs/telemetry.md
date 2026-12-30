# 18704 遥测记录（telemetry）

- 机器可读：`docs/telemetry_result.json`
- 时区：CST（UTC+8）。所有时间戳来自文件 mtime、命令输出时间与 `PROGRESS.log`，没有估算值。
- 撰写时间：2026-12-30 09:40 CST

## 1. 阶段时间戳（本包制作全过程）

| 阶段 | 起 → 止（CST） | 墙钟 | 产出（mtime 实证） |
|---|---|---|---|
| S0 接手 / 骨架 | 09:04:26 → 09:04 | — | 目录骨架、`PROGRESS.log` 第 1 行 |
| S1 预言机 | 09:07:30 → 09:08 | ~1 min | `tests/fixtures/reference.py`（771 行） |
| S2 三套数据 | 09:08:15 → 09:12:49 | ~4.5 min | `gen_fixtures.py`（726 行）→ `dev_case/ edge_case/ hidden_case/`（19 MB） |
| S3 参考解 | 09:08:42 → 09:13:03 | ~4 min | `solution/files/pipeline/*.py` 9 个模块 + `solve.sh` |
| S4 判分脚本 | 09:12:24 → 09:16:31 | ~4 min | `tests/test.sh`、`tests/test_outputs.py`（110 CHECK）、`checks/mutation.py` |
| S5 首次 oracle 真跑 | 09:15 → 09:16 | 2.2 s/次 | `SUMMARY|total=110|passed=110|failed=0`，reward 1.0 |
| S6 题面与配置 | 09:26 → 09:29:53 | ~4 min | `instruction.md`（35,279 字节）、`task.toml` |
| S7 自验框架 | 09:30:16 → 09:32 | ~2 min | `checks/verify.py`；4 段实跑 43 s（oracle 2.2 / empty 1.1 / determinism 3.0 / mutants 37.3） |
| S8 判分加固 | 09:31:45 | ~1 min | `child_env()` 剥 `FIXTURES_DIR`/`VERIFIER_LOG_DIR`；复跑 verify all 仍全过 |
| S9 反作弊审计 | 09:33 → 09:37 | 85 s 跑 + 写脚本 | `checks/audit.py` 13 探针 13/13；`docs/audit_result.json` |
| S10 文档 | 09:38 → 09:45 | ~7 min | `docs/mutation_report.md`、`docs/anti_cheat_audit.md`、`docs/milestones.md`、`SOURCES.md`、`README.md`、本文件 |
| S11 模型试做 | 09:33 → 11:31（第 2 轮产出）+ 17:55 出题方补判分 | 完成（4 轮中 1 轮有产出） | 见 `docs/model_trial.md`：盲测产物 105/110、reward 0.0，失分 E04/F02/F11/F14/F17 |
| S12 清单元数据 | 09:45 → 09:50 | ~5 min | `tools/mkmeta.py` → `meta.json` / `meta-files.json`；`--check` 0 mismatch |

总计墙钟：约 **45 分钟**（09:04 → 09:50 区间内），其中等待模型试做子代理的时间另计。

## 2. 等待时长（外部依赖）

| 等待对象 | 起 | 止 | 等待 |
|---|---|---|---|
| 模型试做子代理（`model-trial-18704`） | 09:33:00 | 见 `telemetry_result.json` 的 `waits[0].end` | 见同字段 |
| 首领 push + Actions 首跑 | 未发生（本包禁止 git push） | — | — |

## 3. token / 费用

**未计量**，原因与补法如实写：

- 从本 bot 内部读不到自己的 token 用量：`read_usage` 工具在群聊里返回 `Usage is available only in a conversation with the owner.`（2026-12-30 09:38 CST 实测）。
- 本次制作由接单参谋（同一 bot，当前会话）完成，没有派第二个生成子代理去写代码（只派了 1 个模型试做子代理，其用量单独记在 `docs/model_trial.md`）。
- 补测方法（王总或首领 30 秒可做）：在 owner 单聊里让接单参谋调 `read_usage days=1`，把返回的本 bot 当日 token 与费用抄进 `telemetry_result.json` 的 `tokens.measured_value`，并把 `measured` 改为 `true`。
- 可以给的上界参考（不是精确值）：本次会话全程在同一个 turn 内完成，工具调用约 60 次，读入上下文约 25 万 token 量级 —— 这属于估算，**不计入交付数字**，以 `read_usage` 实读为准。

## 4. GitHub Actions 首跑（待首领 push 后补）

`.github/workflows/verify.yml` 已写好（ubuntu-latest + Python 3.9 → `verify.py --mode all` → `audit.py` → `mkmeta.py --check` → 上传 `checks/out/` 制品）。
按分工本包**不做 git push**；首领 push 后把 Actions run URL 与耗时贴在下面：

| 项 | 值 |
|---|---|
| run URL | 待 push 后回填 |
| commit | 待 push 后回填 |
| 结果 | 待填 |

## 5. 本机实测耗时清单（可逐条复跑）

| 命令 | 实测 |
|---|---|
| `python3 checks/verify.py --mode oracle` | 2.2 s |
| `python3 checks/verify.py --mode empty` | 1.1 s（legacy 0.72 s 判分 + 空白 app 0.4 s） |
| `python3 checks/verify.py --mode determinism` | 3.0 s（edge 0.04 s ×2、dev 0.09 s ×2、hidden 1.35 s ×2） |
| `python3 checks/verify.py --mode mutants` | 37.3 s（17 个变异 × 约 2.2 s） |
| `python3 checks/verify.py --mode all` | 43.3 s |
| `python3 checks/audit.py` | 85.0 s（4 个作弊解各跑一遍完整判分） |
| 判分单次（参考解） | 2.2 s；hidden 全量 1.35 s（题面给做题者的上限 300 s） |
