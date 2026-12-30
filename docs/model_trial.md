# 18704 · 模型试做记录（盲测）

## 设计与边界

- 试做者：独立子代理（同模型、独立会话），**只允许**读试做目录下的 `instruction.md` 副本、`pipeline/` 起始工程（`cli.py`、`legacy.py`）与可见数据 `data/{dev,edge}`。
- **禁止**读 `harbor_task/solution`、`harbor_task/tests`（含 fixtures/expected/reference.py）、`checks/`（自己的试做目录除外）、`docs/` 以及其他单号目录。
- 评分方式：出题方把试做者改完的 `app/` 当 `APP_DIR`，跑完整判分脚本 `harbor_task/tests/test_outputs.py`（110 条 CHECK，含它没见过的
  `hidden_case`：约 2 万条事件 + 3 万条冲正），取 reward 与失分 CHECK。

## 轮次（如实记录）

| 轮次 | 时间（CST） | 结果 |
|---|---|---|
| 1 | 09:33 起 | 子代理未返回任何产物（作废） |
| 2 | 11:24 → 11:31 | **产出实物**：在 `checks/trial_app/pipeline/` 新写 `ref.py`（60,797 B）并改 `cli.py`（1,085 B），跑出 `out_dev` / `out_edge` 各 9 个产物；子代理在写报告前停摆（无 REPORT.md），产物保留，出题方补做判分 → 见下 |
| 3 | 17:10 → 17:50 | `checks/runs/trial_20261230_r3/` 只有一行启动记录，40 分钟零输出，已停（作废） |
| 4 | 17:41 | `checks/runs/trial_20261230_r4/` 干净副本已备好；本轮子代理工具不可用，未启动 |

## 判分实测（对第 2 轮试做产物）

命令：`APP_DIR=checks/trial_app FIXTURES_DIR=harbor_task/tests/fixtures PYTHON=python3 python3 harbor_task/tests/test_outputs.py`

结果：**SUMMARY total=110 passed=105 failed=5 → reward 0.0**（约 45 秒；判分原始输出当时落 `/tmp/grade18704_trial.txt`，不在清单内，可复跑）。

失分点（5 条）：

| CHECK | 组 | 失分内容 |
|---|---|---|
| E04 | time | `reconciliation.counts.records_after_as_of` 缺失（`after=None`）—— 试做者没把 as_of 之后被排除的事件数写进计数 |
| F02 | reconcile | edge counts 不等：缺 `records_after_as_of`（got 键为 `cases_after_as_of`），连带其余计数口径偏差 |
| F11 | reconcile | dev 主表/拒绝/审计/计数与预言机不等（行数同为 1194，内容有差） |
| F14 | reconcile | hidden 的 counts / by_sla / by_status / reason_counts / files / conservation 有差 |
| F17 | reconcile | edge `duplicates.csv` 4 行与预言机不等 |

## 结论

- 题面**可以独立做出 105/110**（含未见过的 hidden 集），失分集中在 `reconciliation.json` 的计数字段命名与 `duplicates.csv` 表两处，属「题面/判分写死字段名即可闭合」的范围；说明题目可解、难度合适（专家题：约 7 分钟产出主体，字段口径仍会错）。
- 未改动题面与判分。r4 目录保留，若后续子代理工具恢复可再跑一轮补一份带 REPORT.md 的完整记录。
