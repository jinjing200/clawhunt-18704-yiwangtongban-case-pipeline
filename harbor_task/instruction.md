# 「一网通办」办件主题库数据管道重构（政务系统 · 数据管道 · 专家）

## 0. 任务目标

`/app/pipeline` 里是一套历史遗留的一次性导入脚本（`legacy.py`），它把 8 个委办局的办件报送文件糊在一起，口径全错、产物残缺、不可复算。你的任务是在**同一个 CLI 契约**下把这套管道重新做对，让它成为一条可复算、可审计、可增量回算的「办件主题库」数据管道。

验收时会在三套数据上运行你的管道并逐单元格比对输出：

| 数据集 | 位置 | 说明 |
|---|---|---|
| dev（可见） | `/app/data/dev/` | 小规模样例（1,209 条事件、2,000 条冲正、8 个委办局文件），日常自测用 |
| edge（可见） | `/app/data/edge/` | 40 条事件 / 20 条冲正的最小边界集，每条规则都有一个最小例（判分用的是同一份数据的副本） |
| hidden（不可见） | 判分时提供，结构与 dev 相同 | 约 2 万条事件、3 万条冲正、9 个事件文件，规模与随机的脏数据分布都不同 |

三套数据 schema 完全相同，只换数据不换契约：**任何基于 dev 数据的硬编码、任何「只对着 dev 能跑」的写法都会在 hidden 上崩掉**。

约束：Python 3.9+，**只用标准库**（没有 pandas、没有 pytest、没有网络），输出必须逐字节确定（同输入两次运行哈希一致）。

---

## 1. 输入目录结构

```
<input>/
  spec/                       # 规格：维度版本、日历、状态词表、脱敏配置、默认基准日
    as_of.txt                 # 可选：默认基准日 YYYY-MM-DD（只有一行）
    items.csv                 # 事项版本表
    districts.csv             # 区划版本表
    district_merge.csv        # 区划撤并表（可选）
    depts.csv                 # 委办局代码 → 名称
    status_map.csv            # 源状态词 → 归一状态
    calendar.csv              # 工作日历覆盖（可选）
    masking.json              # 脱敏配置（可选）
  events/                     # 8 个委办局各 1 个文件，文件名形如 <dept>_cases.<ext>
  corrections/               # 冲正/更正/作废记录，文件名任意
```

发现规则：递归遍历 `spec/`、`events/`、`corrections/` 三个目录（子目录可以有、可以没有），**跳过以 `.` 开头的文件**；同一文件用「相对 `<input>` 的 POSIX 相对路径」作为标识（如 `events/mz_cases.jsonl`、`corrections/corr_a.jsonl`）。所有文件按该相对路径升序排列后再处理。

**委办局代码 = 文件名第一个 `_` 之前的部分**（`events/mz_cases.jsonl` → `mz`；`corrections/corr_a.jsonl` 不参与机关判定）。

支持的文件格式（按扩展名）：`.jsonl` `.csv` `.tsv` `.psv` `.xml`。events 与 corrections 下其他扩展名的文件会被发现并登记，但**不解析**（记录数 0）。

---

## 2. 规格文件（`spec/`）

### 2.1 `items.csv`（必需）— 事项版本

| 列 | 说明 |
|---|---|
| `item_code` | 事项代码，如 `IT01` |
| `version` | 版本号，整数，从 1 起 |
| `item_name` | 事项名称 |
| `dept_code` | 事项主管部门代码（可与报送机关不同） |
| `committed_days` | 承诺时限（天，整数） |
| `day_basis` | `workday`（按工作日）或 `calendar`（按自然日） |
| `warn_days` | 预警阈值（前瞻天数，整数） |
| `effective_from` | 版本生效日 `YYYY-MM-DD`（闭区间起点） |
| `effective_to` | 版本失效日 `YYYY-MM-DD`（闭区间终点），空 = 无终点 |
| `retroactive` | `1` = 该版本为溯及版本，`0` = 不溯及 |

`items.csv` 缺行/缺列/整型列无法转整数 → 规格损坏，退出码 2。

### 2.2 `districts.csv`（必需）— 区划版本

`district_code, version, district_name, parent_code, effective_from, effective_to`
（`effective_to` 空 = 无终点；有效区间为闭区间）

### 2.3 `district_merge.csv`（可选）— 区划撤并

`old_code, new_code, effective_from`：自 `effective_from` 起，`old_code` 并入 `new_code`。

### 2.4 `depts.csv`（必需）— 委办局

`dept_code, dept_name`

### 2.5 `status_map.csv`（必需）— 状态词归一

`source_status, normalized_status`：源词 → 归一状态。归一状态枚举固定为 7 个：

`accepted` / `in_progress` / `awaiting_supplement` / `completed` / `rejected` / `cancelled` / `void`

`void` 只能由 `corrections/` 的作废动作产生；`status_map.csv` 里如果映射到 7 个枚举以外的值，该条记录按 `unknown_status_word` 拒绝。

### 2.6 `calendar.csv`（可选）— 工作日历覆盖

`date, day_type, note`，`day_type` 取 `holiday`（法定节假日，非工作日）或 `workday`（调休上班，工作日）。其他值忽略。

**工作日判定**：若日期在 `calendar.csv` 里有覆盖 → 取覆盖值（`workday` 为工作日，`holiday` 为非工作日）；否则 `周一至周五` 为工作日、周六日为非工作日。**一年内的日历都要能算对（2014–2027 的事件日期都可能出现），跨年、跨节假日都必须正确。**

### 2.7 `masking.json`（可选）— 脱敏配置

```json
{"mask_char": "#",
 "rules": {
   "applicant_name":  {"op": "keep_first",  "keep": 1, "tail": 1},
   "applicant_id":    {"op": "keep_edges",  "prefix": 2, "suffix": 1},
   "phone":           {"op": "keep_edges",  "prefix": 2, "suffix": 2},
   "email":           {"op": "email_local", "keep_local_first": 1, "local_mask_len": 2}
 }}
```

- `mask_char`：掩码字符，**必须从配置读，不允许写死 `*` 或 `#`**。
- 缺失的规则键用内置默认值补齐：`applicant_name` = keep_first(keep=1, tail=2)；`applicant_id` = keep_edges(prefix=4, suffix=2)；`phone` = keep_edges(prefix=3, suffix=4)；`email` = email_local(keep_local_first=2, local_mask_len=3)；`mask_char` 缺省 `*`。
- `masking.json` 整个文件缺失时用同一套默认值。
- 三个 `op` 的精确语义见 §9。

### 2.8 `as_of.txt`（可选）

一行 `YYYY-MM-DD`，作为未传 `--as-of` 时的基准日。

### 2.9 基准日（as-of）与日期解析

- 基准日优先级：命令行 `--as-of` > `spec/as_of.txt`；两者都没有或解析失败 → **退出码 2，不写任何产物**。
- 日期解析接受 `YYYY-MM-DD`、`YYYY/MM/DD`、`YYYYMMDD` 三种写法，统一规范成 `YYYY-MM-DD`；非法日历日期（如 `2025-02-30`）视为非法日期。
- 时间戳解析接受 `YYYY-MM-DD HH:MM:SS` 与 `YYYY-MM-DDTHH:MM:SS`，统一规范成 `YYYY-MM-DDTHH:MM:SS`；时分秒越界视为非法。

---

## 3. 事件源文件：解析与字段归一

### 3.1 各格式的读法

| 扩展名 | 读法 | `row_no` 取法 |
|---|---|---|
| `.jsonl` | 一行一个 JSON 对象；空行跳过；行不是合法 JSON 或不是对象 → `bad_row` | **物理行号**（从 1 起，空行也占行号） |
| `.csv` | 首行是表头；`,` 分隔；标准 CSV 引号转义（字段里含逗号/换行/引号不破行）；整行空白跳过 | 该记录**起始的物理行号**（1 起） |
| `.tsv` | 同上，`\t` 分隔 | 同上 |
| `.psv` | 同上，`\|` 分隔 | 同上 |
| `.xml` | 解析 XML，根节点下**所有** `<case>` 元素（文档顺序）；元素的属性 + 子元素（子元素标签 → 其文本）都当作字段 | `<case>` 元素的**序号**（1 起，不是物理行） |

- 列数不等于表头列数的分隔文件行 → `bad_row`（整行拒绝，不尝试截断/补齐）。
- XML 解析失败 → 整个文件只产生一条 `bad_row`（`row_no` = 0）。
- 字段值一律 `strip()`；`null` 当空串。
- **未知列直接忽略，不因未知列拒绝该行。**
- 同一个规范字段有多个别名时，按出现顺序取第一个命中的。

### 3.2 字段别名表（events）

| 规范字段 | 可接受的源字段名 |
|---|---|
| `case_no` | `case_no`, `caseNo`, `件号`, `case_id` |
| `item_code` | `item_code`, `itemCode`, `事项代码` |
| `district_code` | `district_code`, `district`, `区划代码` |
| `applicant_name` | `applicant_name`, `name`, `申请人` |
| `applicant_id` | `applicant_id`, `idNo`, `证件号` |
| `phone` | `phone`, `mobile`, `手机号` |
| `email` | `email`, `mail`, `邮箱` |
| `accept_date` | `accept_date`, `acceptDate`, `受理日期` |
| `finish_date` | `finish_date`, `finishDate`, `办结日期` |
| `source_status` | `source_status`, `status`, `state`, `状态` |
| `suspend_days` | `suspend_days`, `suspendDays`, `挂起工作日` |
| `received_at` | `received_at`, `receivedAt`, `上报时间` |

> 8 个委办局的写法各不相同（有的 camelCase、有的中文表头、有的带额外列），别名表是必须全覆盖的。

### 3.3 冲正文件的字段（corrections）

`.jsonl` / `.csv` / `.tsv` / `.psv`（不支持 `.xml`）。别名：

| 规范字段 | 可接受的源字段名 |
|---|---|
| `correction_id` | `correction_id`, `correctionId`, `修订号` |
| `target_case_no` | `target_case_no`, `targetCaseNo`, `件号` |
| `revision_no` | `revision_no`, `revisionNo`, `修订次` |
| `arrived_at` | `arrived_at`, `arrivedAt`, `到达时间` |
| `correction_type` | `correction_type`, `correctionType`, `类型` |
| `patch` | `patch`, `修订内容` |

- `patch` 是一个 **JSON 对象的字符串**（csv/psv 里会被引号转义成 `"{""phone"": ""…""}"`，必须按 CSV 规则解出字符串后再 `json.loads`）。JSONL 里 `patch` 如果是嵌套对象，先 `json.dumps` 成字符串再按同一规则解析。
- 冲正文件的行解析失败（列数不符、JSON 非法、不是对象）→ 记 `bad_correction_row`（`row_no` = 该行号，`case_no` 留空）。

---

## 4. 记录规范化：校验顺序与拒绝原因码

每条事件记录按**下面这个固定顺序**逐条校验，**命中第一条不通过的规则即定型**（后续规则不再判）：

| # | 规则 | 不通过时的 `reason_code` |
|---|---|---|
| 1 | 必填字段 `case_no`、`item_code`、`district_code`、`accept_date`、`source_status` 均非空 | `missing_required_field` |
| 2 | `accept_date` 可解析 | `invalid_date` |
| 3 | `finish_date` 为空，或可解析 | `invalid_date` |
| 4 | `suspend_days` 为空（按 0）或为纯非负整数 | `invalid_suspend_days` |
| 5 | `received_at` 为空（= `accept_date` + `T00:00:00`）或时间戳合法 | `invalid_timestamp` |
| 6 | 文件机关前缀在 `depts.csv` 里登记过 | `unknown_dept` |
| 7 | `accept_date` ≤ 基准日 | （**不进 rejects**，见下） |
| 8 | `finish_date` 为空或 ≥ `accept_date` | `finish_before_accept` |
| 9 | 事项解析成功（§5.1） | `unknown_item_code` / `no_applicable_item_version` |
| 10 | 区划解析成功（§5.2） | `unknown_district` / `no_applicable_district_version` / `district_merge_unresolved` |
| 11 | `source_status` 在 `status_map.csv` 里且归一值合法 | `unknown_status_word` |

- 第 6 步：**未登记机关的文件，整份文件的每一条记录都进 rejects**（`unknown_dept`，`detail` 写机关代码）。
- 第 7 步：`accept_date` 晚于基准日的记录**不算脏数据**，不写 `rejects.csv`，只计入该文件的 `after_as_of` 计数（以及 `reconciliation.json` 的 `records_after_as_of`）。
- `rejects.csv` 的 `detail` 列是自由文本（不参与逐字比对，但**不能回显原始 PII**）。

### 4.1 `reason_code` 闭集（共 20 个，不得发明新的）

`bad_row` / `missing_required_field` / `invalid_date` / `invalid_suspend_days` / `invalid_timestamp` / `unknown_dept` / `finish_before_accept` / `unknown_item_code` / `no_applicable_item_version` / `unknown_district` / `no_applicable_district_version` / `district_merge_unresolved` / `unknown_status_word` / `accept_after_as_of` / `correction_target_not_found` / `duplicate_correction` / `reverse_without_target` / `case_voided` / `patch_forbidden_field` / `bad_correction_row`

其中 `accept_after_as_of` 只出现在「冲正把受理日改到基准日之后」这一类（补丁重解析时命中第 7 步）。

---

## 5. 维度解析（全部按基准日 as-of）

### 5.1 事项版本

1. `item_code` 不在 `items.csv` → `unknown_item_code`。
2. 适用版本 = `effective_from <= accept_date <= effective_to`（`effective_to` 空视为无穷）。无适用版本 → `no_applicable_item_version`。
3. 基准 = 适用版本里 `(effective_from, version)` 最大的一条。
4. **溯及覆盖**：若存在 `retroactive = 1` 且 `effective_from <= as_of`、且 `(effective_from, version)` 大于基准的版本，取其中最大的一条作为最终版本（即「新政策溯及既往」：受理日在旧版本区间内，但只要新版本已生效且标了溯及，历史件也按新版本口径重算）。
5. 该版本决定：`item_name`、`item_version`、`committed_days`、`day_basis`、`warn_days`、`item_dept_code`（及其名称）。

### 5.2 区划版本与撤并

1. `district_code` 不在 `districts.csv` → `unknown_district`。
2. 受理时点区划 = 适用 `accept_date` 的版本里 `(effective_from, version)` 最大的一条；无 → `no_applicable_district_version`。它的 `district_code` 与 `district_name` 就是主表的 `district_code` / `district_name`（**受理时点的名字**，后续改名不回头改历史件的这两列）。
3. **当前区划**：从受理时点的区划代码出发，反复应用撤并链：每轮在 `district_merge.csv` 里找 `old_code == 当前代码` 且 `effective_from <= as_of` 的条目，取 `effective_from` 最大的一条，把当前代码换成 `new_code`；最多 5 跳，无条目即停。
4. 当前代码必须在 `districts.csv` 里、且存在 `effective_from <= as_of <= effective_to` 的版本；取其中 `(effective_from, version)` 最大的一条 → `current_district_code` = 当前代码、`current_district_name` = 该版本名称。找不到任一条 → `district_merge_unresolved`。
5. 撤并生效日恰为基准日当天算已并入（`<= as_of`）；受理日当天生效的版本算新版本（闭区间）。

### 5.3 状态归一与部门名

- `normalized_status` = `status_map[source_status]`；`source_status` 原样保留进主表。
- `dept_code` / `dept_name`：报送机关（文件名前缀）与 `depts.csv` 的名称。
- `item_dept_code` / `item_dept_name`：事项版本上挂的主管部门与名称（可以和报送机关不同）。

---

## 6. 同一件多源上报：去重

同一 `case_no` 出现在多个来源（或同一文件多行）时：

1. 把全部通过 §4 校验的候选行按 `(received_at, source_file, source_row)` **升序**排序（`received_at` 为规范化后的 `YYYY-MM-DDTHH:MM:SS` 字符串，`source_file` 为相对路径，`source_row` 为整数）。
2. **最后一条赢**（最新到达的覆盖先到的）。每被覆盖一次，就在 `duplicates.csv` 里记一行被覆盖的那条：`case_no`、`source_file`、`row_no`、`received_at` 为**落选行**；`kept_source_file`、`kept_row` 为**保留行**。
3. 被覆盖的行计入其所属文件的 `deduped` 计数。
4. 幂等：**字节完全相同的输入文件**（sha256 相同）只处理相对路径排序在前的那一份，后一份登记 `duplicate_of` = 前一份的相对路径（`spec` 类文件不参与此判定），且其内容完全不处理。

> 起始工程的 legacy 是「先到的赢」，方向相反，必须改过来。

---

## 7. 冲正 / 更正 / 作废（`corrections/`）

### 7.1 处理顺序

所有冲正记录（来自全部 corrections 文件）统一按 `(arrived_at, revision_no, correction_id, source_file, row_no)` 升序逐条应用（`arrived_at`、`revision_no` 按规范化后的字符串比较；`arrived_at` 解析失败的排在前面）。

### 7.2 逐条校验顺序

1. `correction_id` 非空、`target_case_no` 非空、`arrived_at` 能解析成时间戳、`correction_type` ∈ {`amend`, `reverse`, `void`}、`revision_no` 为纯数字、`patch` 能解析成 JSON 对象 → 否则 `bad_correction_row`（该条直接拒，不占用 `correction_id`）。
2. 同一个 `correction_id` 之前已被**受理**过 → `duplicate_correction`。
3. `target_case_no` 不在主表 → `correction_target_not_found`。
4. 该件已被作废 → `case_voided`（之后针对该件的任何冲正一律拒）。

### 7.3 `amend`（更正）

- `patch` 的键必须全部属于可改字段闭集：`item_code`、`district_code`、`applicant_name`、`applicant_id`、`phone`、`email`、`accept_date`、`finish_date`、`source_status`、`suspend_days`。出现其它键（如 `case_no`、`received_at`）→ `patch_forbidden_field`（`detail` = 被禁止的键按字母序用逗号连接；`case_no` 是主键，永不可改）。
- 做法：取该件当前规范字段（含之前 amend 的结果），用 `patch` 覆盖（`null` → 空串），**再走一遍 §4 的校验（第 1–5、8–11 步；第 6 步机关前缀沿用原件的机关，第 7 步 `accept_date > as_of` 时记为 `accept_after_as_of`）**。校验不通过 → 拒绝（原因码 = 校验里的那个），**该件保持原样不动**。
- 成功：主表该件的 `last_correction_id` = 本 `correction_id`；`source_file` / `source_row` 仍指向原始事件行（不是冲正文件）；把「被替换前的旧行」压入该件的栈（供 `reverse` 用）。
- `suspend_days`、`accept_date`、`item_code`、`district_code` 被改后，所有派生列（事项版本、区划、时限、脱敏）都要按新值重算。

### 7.4 `reverse`（撤销上一笔 amend）

- 弹出该件栈顶（最近一笔仍有效的 amend）；栈空 → `reverse_without_target`。
- 恢复成那笔 amend 之前的行（逐字段还原，包括 `last_correction_id` —— 被还原的那一行 `last_correction_id` 记为**本 `correction_id`**）。
- 被撤销的那笔 amend 的审计行状态由 `valid` 改为 `invalid`；本 reverse 审计行 `status=valid`、`reverses` = 被撤销 amend 的 `correction_id`。
- 同一件可以第二笔 amend、再 reverse（`reverse` 必须逐笔回退，后进先出）。

### 7.5 `void`（作废）

- 该件 `normalized_status` 置 `void`（`sla_status` 也置 `void`，见 §8），`last_correction_id` = 本 `correction_id`。原行保留不删。
- 之后该件的任何冲正 → `case_voided`。

### 7.6 审计表 `corrections_audit.csv` 的行

| 列 | 说明 |
|---|---|
| `correction_id` | 冲正号 |
| `target_case_no` | 目标件号 |
| `arrived_at` | 规范化时间戳（解析失败可留空） |
| `revision_no` | 修订次（源值） |
| `correction_type` | `amend` / `reverse` / `void` |
| `status` | `valid` / `invalid`（被 reverse 掉） / `rejected` |
| `reverses` | 仅 `valid` 且 `reverse` 行填被撤销 amend 的 `correction_id`，其余留空 |
| `reason_code` | 仅 `rejected` 行填原因码 |
| `source_file` | 冲正文件相对路径 |
| `row_no` | 冲正文件里的行号 / 元素序数 |

被拒绝的冲正**同时**写一行 `rejects.csv`（`source_file`=冲正文件，`row_no`=冲正行号，`case_no`=目标件号，`reason_code`=原因码）。
审计表按 `(arrived_at, revision_no, correction_id)` 升序输出。

---

## 8. 时限（SLA）计算

对主表每一件：

1. 到期日 `due_date = add(accept_date, committed_days + suspend_days, day_basis)`
   - `add(start, n, calendar)` = `start + n` 个自然日；
   - `add(start, n, workday)` = 从 `start` 的**次日**起逐日前进，只数工作日，数满 `n` 个工作日的那个日期（起始日不计）。
2. 参照日 `ref = finish_date`（空则 `as_of`）。
3. `days_used`：
   - `calendar`：`(ref - accept_date).days - suspend_days`
   - `workday`：`accept_date` 之后到 `ref`（含 `ref`）之间的工作日天数，再减 `suspend_days`；即区间 `(accept_date, ref]` 内的工作日数
4. `sla_status`（按顺序判定）：
   - `normalized_status == void` → `void`
   - 有 `finish_date` → `finish_date <= due_date` 为 `closed_on_time`，否则 `closed_overdue`
   - 无 `finish_date` 且 `as_of > due_date` → `overdue`
   - 否则：`remaining` = `workday` 口径下 `(as_of, due_date]` 的工作日数、`calendar` 口径下 `(due_date - as_of).days`；`remaining <= warn_days` → `warning`，否则 `normal`（**等于阈值算 warning**）

提示：`suspend_days` 同时延长到期日、扣减已用天数；`calendar.csv` 里的调休上班（周六也算工作日）和法定节假日都会改变结果；事件日期跨 2014–2027，不能用「周一至周五」硬算。

---

## 9. 脱敏

对主表 4 个 PII 字段，按 `masking.json` 的 `mask_char` 与规则逐字段变换（空值保持空串）：

| op | 参数 | 语义 |
|---|---|---|
| `keep_first` | `keep`, `tail` | 值长度 `<= keep` → 原样返回；否则 `v[:keep] + mask_char * tail` |
| `keep_edges` | `prefix`, `suffix` | 值长度 `<= prefix + suffix` → `mask_char * len(v)`；否则 `v[:prefix] + mask_char * (len(v) - prefix - suffix) + v[-suffix:]`（`suffix=0` 时不保留尾巴） |
| `email_local` | `keep_local_first`, `local_mask_len` | 没有 `@` → `mask_char * len(v)`；否则 `local[:keep_local_first] + mask_char * local_mask_len + "@" + domain`（`@` 后的域名原样保留） |

- 掩码字符、保留位数、掩码长度**全部来自配置**，不得硬编码字符或长度。
- **原始 PII 不得出现在任何产物里**（主表只有 4 个 masked 列；`rejects.csv` / `corrections_audit.csv` / `duplicates.csv` / `reconciliation.json` / `state.json` 都不许回显原值），stdout / stderr 也不许打印原始 PII。

---

## 10. 输出契约：`<out>/` 下 9 个文件

| 文件 | 说明 |
|---|---|
| `cases_master.csv` | 主表，29 列，每件一行，按 `case_no` 升序 |
| `rejects.csv` | 被拒记录，5 列 |
| `corrections_audit.csv` | 冲正审计流水，10 列 |
| `dim_items_scd2.csv` | 事项版本 SCD2 维表，12 列 |
| `dim_districts_scd2.csv` | 区划版本 SCD2 维表，7 列 |
| `duplicates.csv` | 多源重复的落选行，6 列 |
| `late_impact.csv` | 迟到影响清单，4 列（非增量运行时只有表头） |
| `reconciliation.json` | 对账（含守恒等式） |
| `state.json` | 运行状态与输入/输出摘要（增量依据） |

### 10.1 `cases_master.csv`（29 列，顺序固定）

```
case_no, item_code, item_name, item_version, dept_code, dept_name,
item_dept_code, item_dept_name, district_code, district_name,
current_district_code, current_district_name, accept_date, finish_date,
source_status, normalized_status, committed_days, day_basis, suspend_days,
due_date, days_used, sla_status, applicant_name_masked, applicant_id_masked,
phone_masked, email_masked, last_correction_id, source_file, source_row
```

| 列 | 取值 |
|---|---|
| `case_no` | 件号（主键，唯一，按字节序升序） |
| `item_code` / `item_name` / `item_version` | §5.1 最终版本的代码 / 名称 / 版本号 |
| `dept_code` / `dept_name` | 报送机关（文件名前缀）及其名称 |
| `item_dept_code` / `item_dept_name` | 事项版本上的主管部门及名称 |
| `district_code` / `district_name` | **受理时点**区划代码（= 输入值）与当时的名称 |
| `current_district_code` / `current_district_name` | 基准日时点的区划代码（跟完撤并链）与名称 |
| `accept_date` / `finish_date` | `YYYY-MM-DD`（未办结为空串） |
| `source_status` / `normalized_status` | §5.3 |
| `committed_days` / `day_basis` / `suspend_days` | 最终版本与最终挂起天数 |
| `due_date` / `days_used` / `sla_status` | §8 |
| `applicant_name_masked` / `applicant_id_masked` / `phone_masked` / `email_masked` | §9 |
| `last_correction_id` | 最后一次改变该件的冲正号（没有则空串；被 reverse 还原时记 reverse 的号，见 §7.4） |
| `source_file` / `source_row` | 原始事件行的相对路径与行号（**永远指向事件文件，不是冲正文件**） |

### 10.2 `rejects.csv`（5 列）

`source_file, row_no, case_no, reason_code, detail`
按 `(source_file, row_no, reason_code)` 升序。事件行的 `case_no` 取源值（没有则空串）；冲正拒绝行填目标件号。

### 10.3 `corrections_audit.csv`（10 列）

`correction_id, target_case_no, arrived_at, revision_no, correction_type, status, reverses, reason_code, source_file, row_no`
（§7.6；按 `(arrived_at, revision_no, correction_id)` 升序）

### 10.4 `dim_items_scd2.csv`（12 列）

`item_code, version, item_name, dept_code, dept_name, committed_days, day_basis, warn_days, retroactive, valid_from, valid_to, is_current`

- 每个事项的每个版本一行（全量 `items.csv`，与基准日无关的版本也列）。
- `valid_from` = `effective_from`；`valid_to` = `effective_to`，若为空且**同代码存在更晚的版本** → 取下一个版本 `effective_from` 的**前一天**；最晚版本且 `effective_to` 为空 → 空串。
- `is_current` = `1` 当 `valid_from <= as_of <= valid_to`（`valid_to` 空视为无穷），否则 `0`；每个代码最多一个 `1`（版本断档时为 0 个）。
- 输出顺序：`item_code` 升序，同一代码内按 `(effective_from, version)` 升序。

### 10.5 `dim_districts_scd2.csv`（7 列）

`district_code, version, district_name, parent_code, valid_from, valid_to, is_current`，`valid_from`/`valid_to`/`is_current` 规则同 §10.4，顺序 `district_code` 升序 + `(effective_from, version)` 升序。

### 10.6 `duplicates.csv`（6 列）

`case_no, source_file, row_no, received_at, kept_source_file, kept_row`（§6；按 `(case_no, source_file, row_no)` 升序）

### 10.7 `late_impact.csv`（4 列）

`case_no, late_file, change_type, fields_changed`（§12；按 `(case_no, late_file)` 升序；非增量或没有新文件时只有表头）

### 10.8 `reconciliation.json`

顶层 7 个键：`as_of`、`counts`、`by_sla`、`by_status`、`reason_counts`、`files`、`conservation`。

`counts`（13 个键）：

| 键 | 含义 |
|---|---|
| `records_total` | events 类文件的记录总数（= 各 events 文件 `records` 之和；含坏行与 after_as_of） |
| `records_deduped` | events 类文件被覆盖的重复行总数 |
| `records_after_as_of` | events 类文件里 `accept_date > as_of` 的记录数 |
| `records_rejected` | events 类文件被拒行数（`unknown_dept`、`bad_row` 等都算） |
| `cases_master` | 主表行数 |
| `cases_closed` | 有 `finish_date` 且 `normalized_status != void` 的件数 |
| `cases_open` | 无 `finish_date` 且 `normalized_status != void` 的件数 |
| `cases_voided` | `normalized_status == void` 的件数 |
| `cases_with_corrections` | `last_correction_id` 非空的件数 |
| `corrections_total` | corrections 类文件的记录总数 |
| `corrections_valid` | 审计表中 `status == valid` 的行数 |
| `corrections_invalid` | 审计表中 `status == invalid` 的行数 |
| `corrections_rejected` | 审计表中 `status == rejected` 的行数 |

- `by_sla`：主表按 `sla_status` 计数（只写出现过的键）；`by_status`：主表按 `normalized_status` 计数（同上）；`reason_counts`：`rejects.csv` 按 `reason_code` 计数（同上）。
- `files`：**全部被发现的文件**（含 `spec` 类），按相对路径升序，每项：

```json
{"file": "events/mz_cases.jsonl", "kind": "events", "sha256": "<文件内容 sha256>",
 "records": 412, "into_master": 401, "rejected": 7, "deduped": 3,
 "after_as_of": 1, "duplicate_of": ""}
```
  - `kind` ∈ `spec` / `events` / `corrections`；`spec` 文件各项计数全 0、`duplicate_of` 空串。
  - `duplicate_of` 非空的文件不处理（计数全 0，`records` 也为 0）。
  - **events 文件逐文件恒等式：`records = into_master + rejected + deduped + after_as_of`**（`into_master` = 最终留在主表里的行数，即按该文件为 `source_file` 的主表行数）。
  - corrections 文件的 `records` / `rejected` 只统计冲正自身的坏行与被拒冲正。
- `conservation`：`{"records_total": …, "sum_components": records_deduped + records_after_as_of + records_rejected + cases_master, "ok": records_total == sum_components}`。

### 10.9 `state.json`

```json
{"as_of": "2026-12-31", "mode": "full",
 "inputs": [{"file": "corrections/corr_a.jsonl", "kind": "corrections", "sha256": "…", "records": 520, "duplicate_of": ""}],
 "late_files": [], "changed_cases": 0,
 "outputs": {"cases_master.csv": "…", "rejects.csv": "…"}}
```

- `as_of`：本次实际使用的基准日；`mode`：`full` / `incremental` / `resume`。
- `inputs`：全部被发现文件，按 `file` 升序（`file`/`kind`/`sha256`/`records`/`duplicate_of`）。
- `outputs`：**除 `state.json` 自身以外** 8 个产物的 sha256（文件名 → 十六进制摘要）。
- `late_files` / `changed_cases` 见 §12。

---

## 11. 文件格式与书写规约

- 所有文本产物：**UTF-8 无 BOM、行尾只用 `\n`（LF）**，CSV 用最小引号（含分隔符/引号/换行的字段才加引号）。
- JSON：`json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True)`，末尾一个换行。
- 数值列（`item_version`、`committed_days`、`suspend_days`、`days_used`、`source_row`、`version`、`warn_days`、`retroactive`、`row_no`）一律输出整数文本，不带小数点。
- 日期列 `YYYY-MM-DD`；空值就是空串（不要写 `NULL` / `None` / `nan`）。
- **原子写**：先写 `<out>/.tmp/<name>.tmp` 再 `os.replace` 到目标；内容与现有文件逐字节相同的产物不重写；成功结束后不得留下 `.tmp` / `.partial` 文件或 `.tmp/` 目录。
- 输出必须**确定**：同输入两次运行，9 个产物逐个 sha256 相同（不要用集合迭代顺序、dict 插入顺序、当前时间、随机数、临时路径）。

---

## 12. 增量与迟到回填

- 没有 `--incremental`：`mode=full`，`late_impact.csv` 只有表头，`late_files=[]`、`changed_cases=0`。
- `--incremental` 且 `<out>/state.json` 存在：读上一次的 `state.json`、上一次的 `cases_master.csv`，本次全量重算后对比，然后输出迟到影响：
  - `late_files` = 本次发现的、**非 `spec`** 的文件里，相对路径是新的、或 sha256 与上次 `inputs` 里记录不同者（按 `file` 升序）。
  - 对每个 `late_file`，取该文件里**出现过的所有件号**（源记录的 `case_no`，冲正记录的 `target_case_no`，含最终被拒的记录），逐个与上次主表比较：

    | 上次 | 本次 | `change_type` |
    |---|---|---|
    | 无 | 有 | `new_case` |
    | 有 | 无 | `removed` |
    | 有 | 有且逐列相同 | `no_change` |
    | 有 | 有且有列不同 | `updated`，`fields_changed` = 变化的**主表列名**按字母序用逗号连接 |
    | 无 | 无 | `no_change` |

  - `changed_cases` = `change_type != no_change` 的去重件数。
  - 结果的语义必须等于「把新旧两批输入合在一起一次性全量重算」：连做两轮 `--incremental`（每轮多一个迟到文件）得到的最终主表，必须与在全部输入上直接全量跑一次逐单元格一致；**未受迟到文件影响的主表行必须逐字节不变**。
- `--incremental` 但上次没有 `state.json`：按 `full` 处理（`late_files=[]`）。
- `--resume`：先清掉 `<out>` 里上次中断残留的 `.tmp/`、`*.tmp`、`*.partial`，然后照常全量重算，结果与干净目录里跑一次完全相同；`mode=resume`。
- 没有新文件时 `--incremental` 重跑：`changed_cases=0`、产物逐字节不变（同哈希）。

---

## 13. CLI 契约与退出码

```
python3 -m pipeline.cli run --input <DIR> --out <DIR> [--as-of YYYY-MM-DD] [--incremental] [--resume]
```

| 情况 | 退出码 | 行为 |
|---|---|---|
| 正常结束 | `0` | 9 个产物写完；stdout 打一行摘要（如 `run ok: as_of=… master=N rejects=N audit=N changed_cases=N`） |
| `--help` | `0` | 打印用法 |
| 没有子命令 / 缺 `--input` 或 `--out` | 非 0（文档写清，建议 2） | 不写任何产物 |
| `--input` 目录不存在 | `2` | stderr 报错，不写任何产物 |
| `spec/` 缺失或 `items.csv` 等必需规格损坏 | `2` | 同上 |
| `--as-of` 非法（如 `2026-13-01`）或根本没有基准日 | `2` | 同上，**不在 out 目录留任何文件** |
| `events/` `corrections/` 为空 | `0` | 主表只有表头，`counts.cases_master=0`，`conservation.ok=true` |

- 入口必须是 `pipeline/cli.py` 的 `main()`（`python3 -m pipeline.cli`），参数名保持上面这些，`--as-of` 的 dest 为 `as_of`。
- 起始工程的 `cli.py` 已经把参数框架搭好、转调 `legacy.run(...)`；你可以保留它，也可以重写，但**外部契约不变**。
- stdout/stderr 不要打印原始 PII、不要打印本机绝对路径。

---

## 14. 规模与性能

- dev：约 1,200 条事件 + 2,000 条冲正，应在数秒内跑完。
- hidden：约 2 万条事件 + 3 万条冲正，全量一次运行**必须在 300 秒以内**（参照实现约 2 秒；纯 Python 逐行读、不要 O(n²)）。
- 内存不是瓶颈，但不要把整个 hidden 主表反复深拷贝。

---

## 15. 起始工程与已知缺陷（`/app/pipeline/legacy.py`）

legacy 能跑完但不合契约，逐条对照着改（题面就是这本账）：

| # | legacy 的问题 | 正确口径 |
|---|---|---|
| 1 | 事项维度：同一事项取文件里**最后一行**，不看受理日、不看溯及 | §5.1 |
| 2 | 区划：取文件里**第一条**，不按受理日选版本、不跟撤并链、没有「当前区划」 | §5.2 |
| 3 | 完全不读 `corrections/`（amend/reverse/void 都没做） | §7 |
| 4 | 工作日历只按「周一至周五」，忽略 `calendar.csv` 的节假日与调休上班 | §8 / §2.6 |
| 5 | 时限不扣 `suspend_days`、没有 warn 档（只有 on_time / overdue） | §8 |
| 6 | 脱敏字符与保留位数写死，不读 `masking.json` | §9 |
| 7 | 去重「先到的赢」 | §6（改成最新到达赢） |
| 8 | 坏行直接跳过，不写 `rejects.csv`，不做守恒对账 | §4 / §10.2 / §10.8 |
| 9 | 没有 `dim_*_scd2.csv`、`duplicates.csv`、`late_impact.csv`、`reconciliation.json`、`state.json` | §10 |
| 10 | 输出只有 13 列、且不排序 | §10.1（29 列，按 `case_no` 升序） |

`/app/data/dev/` 是可见的 dev 数据，`/app/out_dev/`（如果你跑了）只是你自己看的临时目录。

---

## 16. 交付与自查

要交的：把 `/app/pipeline/` 改对即可（可加新模块，但入口、参数、产物路径与列契约不变）。不要改动 `/app/data/` 下的任何输入文件。

自查清单（都能在 dev 上跑）：

1. `cd /app && python3 -m pipeline.cli run --input data/dev --out /tmp/out1` 退出码 0，`/tmp/out1` 下 9 个文件齐全。
2. 再跑一次到 `/tmp/out2`，9 个文件 sha256 逐个相同。
3. `reconciliation.json` 的 `conservation.ok == true`，且 `counts.cases_master == len(cases_master.csv) - 1`。
4. `cases_master.csv` 表头 29 列与 §10.1 逐字一致、`case_no` 升序无重复。
5. 输出里搜原始手机号/证件号/姓名：0 命中。
6. `rejects.csv` 里出现的原因码全在 §4.1 的 20 个之内。
7. `--as-of 2025-05-01` 重跑：退出码 0，`as_of` 变了、结论跟着变。
8. 手工造一个 `--incremental` 迟到文件，对照 §12 验证 `late_impact.csv`。
