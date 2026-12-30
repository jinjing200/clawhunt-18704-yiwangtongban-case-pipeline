# 18704 来源与授权说明（SOURCES）

## 结论

| 项 | 结论 |
|---|---|
| 第三方素材 | **零**。没有下载、没有引用、没有内嵌任何第三方代码、数据、字体、图片、文档 |
| 开源依赖 | **零**。纯 Python 3.9+ 标准库（`csv` `json` `hashlib` `datetime` `re` `os` `shutil` `tempfile` `subprocess` `xml.etree.ElementTree` 等） |
| 数据来源 | **全部合成**。由本包自带生成器 `harbor_task/tests/fixtures/gen_fixtures.py`（固定 seed）生成 dev / edge / hidden 三套；`reference.py` 是独立预言机 |
| 真实个人信息 | **零**。姓名/证件号/手机号/邮箱/地址全是程序生成的假值（校验位按国标算法合成但不对应任何真实主体） |
| 生产数据 / 客户数据 | **零**。没有任何真实政务系统、真实办件、真实企业或公民数据被复制、脱敏或改写 |
| 许可证 | MIT（包内全部文件由本次交付原创，可自由使用、修改、再分发） |
| 作者 | 接单参谋（王建岐团队）· 2026-12-30 |

## 数据是怎么生成的

```bash
cd ~/clawhunt/18704/harbor_task/tests/fixtures
python3 gen_fixtures.py            # 重新生成 dev_case / edge_case / hidden_case（含 expected/*.json）
```

- 生成器只用标准库、只用固定种子，**不联网**；两次生成的结果逐字节相同（已由 `checks/verify.py --mode determinism` 与 `docs/telemetry.md` 记录佐证）。
- 三套数据的差异（防过拟合）：

| 集 | 件号前缀 | 事项 / 区划编码域 | 基准日（as_of） | 规模 |
|---|---|---|---|---|
| dev | `DV-######` | `IT01…IT09` / 上海 `31xxxx` | `2026-12-31` | 1,209 事件 / 2,000 冲正 / 1,194 主表 |
| edge | `ED-######` | 同上 | `2026-12-31` | 40 事件 / 20 冲正 / 22 主表（每条规则一个最小例） |
| hidden | `H??-######`（按局前缀 Hmz/Hjy/…） | `H01…H12` / 另一城市 `33xxxx` | `2027-02-28` | 20,002 事件 / 30,000 冲正 / 19,261 主表 |

- `environment/app/data/{dev,edge}/` 是**可见输入**（做题者能读）；`tests/fixtures/*/expected/` 是 oracle 期望值，**不进做题容器**。
- `hidden_case` 不出现在 `environment/` 任何位置（`checks/audit.py` 的 A-LEAK-01/02 已机器核对：hidden 件号 9,396 个在 environment 数据里 0 命中；events/corrections 无同 sha256 文件）。

## 数据字典（合成字段）

| 字段 | 合成方式 | 是否 PII |
|---|---|---|
| `case_no` | `<局前缀>-<6 位序号>` | 否（假编号） |
| `applicant_name` | 百家姓 + 常用名两字随机拼 | 是（假名，输出必脱敏） |
| `applicant_id` | 18 位，地区码 + 生辰 + 顺序码 + 国标校验位 | 是（假证件号） |
| `phone` | `1` + 10 位随机数字 | 是（假号码） |
| `email` | `<字母><序号><字母>@example.gov.cn` | 是（假邮箱，域名用 RFC 2606 保留域 `example.gov.cn`） |
| `item_code` / `district_code` / `dept_code` | 自造编码，不对应真实事项库/行政区划库（上海 31xxxx 是公开行政区划码的通用写法，仅作逻辑演示） | 否 |
| `source_status` | 13 个常见政务状态词的合成词表（`status_map.csv`） | 否 |
| `calendar.csv` | 2014–2027 的合成节假日/调休表（按通用放假规律编造，**不是**官方放假安排，仅作工作日历逻辑演示） | 否 |

## 授权与可用性

- 本包全部内容（题面、起始工程、参考解、判分脚本、数据生成器、文档）为本次交付原创，按 **MIT** 许可提供：
  允许任何用途（含商用）使用、复制、修改、合并、发布、再许可；需保留版权与许可声明；不提供担保。
- 不包含任何需要署名、需要授权、或带有 copyleft 条件的第三方内容，因此不存在授权兼容性问题。
- 包内不联网、不调用任何外部 API、不包含任何密钥或凭据（`grep -rn "cph_\|api_key\|Authorization"` 为 0 命中）。

## 复核命令

```bash
cd ~/clawhunt/18704
grep -rnE "https?://|import (socket|urllib|requests)" harbor_task/ docs/ checks/*.py tools/*.py | head
# 预期：只有 1 条 checks/audit.py 里的正则字面量（审计用的模式串，不是网络调用）；网络 import 0 条
python3 checks/audit.py --skip-cheats | tail -3
# 预期：A-LEAK-01 / A-LEAK-02 / A-NET-01 / A-NET-02 全 PASS
```
