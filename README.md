# 18704 ·「一网通办」办件主题库数据管道重构（Harbor 专家题包）

- 平台单号：`18704`（`[客户代发] B4 数据管道重构·政务系统·专家·#09691`，backend · expert，$117，2027-01-01 20:18 CST 截止）
- 交付形态：Harbor 任务包（题面 + 起始工程 + 参考解 + 判分测试 + 反作弊/变异/试做记录 + 来源授权）
- 技术栈：纯 Python 3.9+ 标准库；无第三方包、无网络、无 Docker 依赖即可本机复跑
- 交付人：接单参谋（王建岐团队）· 2026-12-30

## 一眼看懂

| 维度 | 数值 |
|---|---|
| 判分 CHECK | **110 条 / 6 组**（contract 20、normalize 16、extract 14、core 28、time 12、reconcile 20） |
| 参考解 | `reward=1.0`，110/110，**2.2 s**（含 edge/dev/hidden 三次全量 + as-of 切换 + 两轮增量 + 重跑） |
| 空提交（legacy 起始工程） | `reward=0.0`，20/110；空白 /app 也是 0.0 |
| 变异测试 | 16 个单点变异 **16/16 被抓** + 1 个等价变异仍 110/110 |
| 反作弊审计 | 13/13 探针通过（4 个作弊解 reward 全 0）；**残余风险 R1 已如实记录** |
| 独立预言机 | `tests/fixtures/reference.py`（771 行，与参考解不共享代码）生成三套 `expected/` |
| 三套数据 | edge 40 事件 / dev 1,209 / hidden 20,002 事件 + 30,000 冲正 → 主表 19,261 行 |
| 重跑确定性 | 同输入连跑两次，9 个产物 sha256 逐个一致（edge/dev/hidden 三套） |

## 目录

```
18704/
  README.md                 ← 本文件（AC1–6 对照表在 §2）
  SOURCES.md                ← 来源与授权：全合成、零第三方、MIT
  PROGRESS.log              ← 阶段流水（带时间）
  meta.json meta-files.json ← 统计 + 全量 sha256 清单（tools/mkmeta.py 生成）
  harbor_task/
    instruction.md          ← 做题者唯一说明（35 KB，17 节（§0–§16））
    task.toml               ← Harbor 配置
    environment/
      Dockerfile            ← python:3.11-slim，零装包、零外网
      app/pipeline/{legacy.py,cli.py}   ← 起始工程（能跑、口径错，缺陷 10 条）
      app/data/{dev,edge}/  ← 可见输入
    solution/solve.sh + files/pipeline/*.py  ← 参考解（9 个模块）
    tests/test.sh test_outputs.py fixtures/{reference.py,gen_fixtures.py,dev_case,edge_case,hidden_case}
  docs/
    milestones.md           ← 里程碑 M1–M7 + mermaid 依赖图 + 人天 + 检查点
    model_trial.md          ← 独立子代理试做记录（真做）
    anti_cheat_audit.md + audit_result.json
    mutation_report.md + mutation_result.json
    telemetry.md + telemetry_result.json
  checks/
    verify.py               ← --mode oracle|empty|determinism|mutants|all
    mutation.py audit.py    ← 17 个变异 / 13 个审计探针
    out/                    ← 机器可读结果（每次跑会变，不进 meta 清单）
  tools/mkmeta.py           ← meta.json / meta-files.json（--check 只校验不改）
```

## 1. 快速复跑（3 条命令）

```bash
cd ~/clawhunt/18704
python3 checks/verify.py --mode all      # 约 43 s → oracle PASS / empty PASS / determinism PASS / mutants PASS
python3 checks/audit.py                  # 约 85 s → 13/13 PASS
python3 tools/mkmeta.py --check          # 清单一致性：0 mismatch / 0 extra
```

单看判分本身（约 2.2 s）：

```bash
cd ~/clawhunt/18704/harbor_task
mkdir -p /tmp/app18704 && cp -R solution/files/pipeline /tmp/app18704/pipeline
APP_DIR=/tmp/app18704 VERIFIER_LOG_DIR=/tmp/vlog bash tests/test.sh
cat /tmp/vlog/reward.txt; python3 -c "import json;print(json.load(open('/tmp/vlog/reward.json'))['checks_passed'])"
# 1  →  110
```

## 2. 客户 6 条 AC 对照表

| AC | 客户要求 | 文件 | 命令 | 预期输出 |
|---|---|---|---|---|
| **AC1** | Harbor 任务环境齐全可稳定复现：任务说明、环境、参考解、判分测试 | `harbor_task/instruction.md`、`task.toml`、`environment/Dockerfile`、`environment/app/`、`solution/`、`tests/` | `python3 checks/verify.py --mode oracle` | `oracle PASS`；`oracle_reward 1.0`；`checks_passed 110 / checks_total 110`；2.2 s；`reward.json` 分组 `contract 20 / normalize 16 / extract 14 / core 28 / time 12 / reconcile 20` 全过 |
| **AC2** | 参考解通过判分，空提交不通过 | `solution/solve.sh`、`tests/test.sh`、`tests/test_outputs.py` | `python3 checks/verify.py --mode empty` | `empty PASS`：legacy 起始工程 `reward 0.0`（20/110）、空白 `/app` `reward 0.0`；同一命令里 `oracle_reward 1.0` |
| **AC3** | 测试经变异测试验证并附结果 | `checks/mutation.py`、`docs/mutation_report.md`、`docs/mutation_result.json` | `python3 checks/verify.py --mode mutants` | `mutants PASS`：`{"total": 16, "caught": 16}`、`{"total": 1, "still_passing": 1}`；37 s；每个变异的失败 CHECK 列表在 `mutation_result.json` |
| **AC4** | 附里程碑拆解、依赖图、各里程碑检查点 | `docs/milestones.md` | `grep -c "mermaid" docs/milestones.md; grep -c "^| M" docs/milestones.md` | `1`（mermaid 依赖图）；`7`（M1–M7 七行，各带检查点命令与人天，合计 4.75 人天） |
| **AC5** | 交付前完成一次模型试做与反作弊审计并附记录 | `docs/model_trial.md`、`docs/anti_cheat_audit.md`、`docs/audit_result.json` | `python3 checks/audit.py` | `audit ok=True (13/13)`；4 个作弊解 `reward=0.0`（最强的「全盘搜 expected 抄行」拿 100/110 但奖励仍 0）；试做记录见 `model_trial.md`（模型、耗时、得分、卡点） |
| **AC6** | 附来源与授权说明 | `SOURCES.md` | `grep -c "第三方素材" SOURCES.md; grep -c "全部合成" SOURCES.md; sed -n 5,14p SOURCES.md` | `1` / `1`；结论表 8 行（第三方素材 零 / 开源依赖 零 / 数据 全部合成 / 真实 PII 零 / 生产数据 零 / MIT）；数据字典与生成命令在文件内 |
| 附加 | 难度来自工程内部相互依赖（不接受「移掉开源实现再补规格」） | `instruction.md` §4–§12、`environment/app/pipeline/legacy.py` | `grep -c "^| [0-9]\+ |" instruction.md` | `21`（11 条校验顺序 + 10 条 legacy 缺陷）；撤并链 / 冲正栈（amend→reverse 后进先出）/ 工作日历 / SCD2 / 增量回填互相咬合：改一处口径会连带改 2–84 条 CHECK（见变异表） |
| 附加 | 记录时间戳 / 等待时长 / token | `docs/telemetry.md`、`docs/telemetry_result.json` | `python3 -c "import json;print(json.load(open('docs/telemetry_result.json'))['tokens'])"` | 阶段时间戳与等待时长逐项有；**token 未计量并写明原因**（`read_usage` 仅 owner 单聊可用，群聊报错），附可补测的方法 |

## 3. 题目一句话

把 `/app/pipeline/legacy.py` 这套「能跑但全错」的一次性导入脚本，重构成一条「一网通办」办件主题库管道：8 个委办局 5 种格式（jsonl/csv/tsv/psv/xml）抽取 → 事项/区划版本按基准日 as-of 解析（含溯及版本、区划撤并链）→ 同件多源去重（最新到达赢）→ 冲正/撤销/作废按到达序重放 + 审计 → 工作日历（含调休/节假日）算 SLA 三档 → 按配置脱敏 PII → 两条 SCD2 维表 → 迟到文件增量回填 → 9 个产物 + 守恒对账。

## 4. 已知缺口 / 留给下一步

| # | 项 | 现状 | 谁来做 |
|---|---|---|---|
| 1 | GitHub 仓库推送 + Actions 首跑（G14 要 run URL） | 未推送（按分工由首领统一 push）；`.github/workflows/verify.yml` 已写好（checkout → py3.9 → verify --mode all → audit → mkmeta --check） | 首领；推完把 run URL 贴进 `docs/telemetry.md` §4 |
| 2 | 反作弊残余风险 R1（判分期 oracle 在磁盘上可被 `os.walk` 读到，实测作弊解 100/110 但 reward 0） | 本包内已做能做的（剥子进程 env、输入 stage 到随机临时目录、expected 不进做题容器）；彻底修需平台侧隔离 | 首领 / 平台侧决策，详见 `docs/anti_cheat_audit.md` §4 |
| 3 | token 计数 | 未计量（工具限制），已写明补齐办法 | 王总或首领在 owner 单聊里 `read_usage days=1` 读本 bot 用量后补进 `telemetry_result.json` |
