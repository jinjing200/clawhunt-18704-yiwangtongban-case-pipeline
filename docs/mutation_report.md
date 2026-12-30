# 18704 变异测试报告（mutation_report）

- 执行：`python3 checks/verify.py --mode mutants`（内部调 `checks/mutation.py`），2026-12-30 09:32 CST 本机 python3.9.6 真跑
- 机器可读结果：`docs/mutation_result.json`（= `checks/out/mutants.json` 的副本）
- 口径：每个单点变异只改参考解 `harbor_task/solution/files/pipeline/` 里**一处**逻辑（脚本会断言 `old` 字符串在文件里恰好出现 1 次），覆盖安装到 `environment/app` 的副本上，走**正规入口** `harbor_task/tests/test.sh` → 110 条 CHECK。任一条 CHECK 失败 → `reward.txt=0` → 该变异「被抓」。等价变异必须仍然 110/110、`reward=1`。

## 汇总

| 项 | 数字 |
|---|---|
| 单点变异 | 16 个 |
| 被抓（reward 0 且至少 1 条 CHECK FAIL） | **16/16** |
| 等价变异 | 1 个（EQ-01），仍 110/110 通过 | 
| 每个变异平均耗时 | 约 2.2 s（110 条 CHECK，含 edge/dev/hidden 三次全量 + as-of 切换 + 两轮增量） |
| 变异套件总耗时 | 37.2 s（verify --mode mutants） |

## 变异 → 被哪条 CHECK 抓到

| id | 文件:行 | 改了什么 | oracle reward | 失败 CHECK 数 | 首个失败 CHECK | 判定 |
|---|---|---|---|---|---|---|
| MUT-01 | sla.py:27 | 预警边界 off-by-one：剩余天数 == 预警阈值时判 normal | 0 | 3 | F11 | 被抓 |
| MUT-02 | sla.py:10 | 到期日不减挂起工作日 | 0 | 6 | D04 | 被抓 |
| MUT-03 | spec.py:54 | 日历忽略 calendar.csv 的节假日与调休上班 | 0 | 6 | D02 | 被抓 |
| MUT-04 | spec.py:193 | 忽略溯及版本，永远只用受理日版本 | 0 | 3 | F11 | 被抓 |
| MUT-05 | normalize.py:44 | 未登记的委办局文件前缀不再被拒（会直接进主表） | 0 | 84 | A01 | 被抓 |
| MUT-06 | spec.py:207 | 区划撤并不跟随，current_district 永远是受理时区划 | 0 | 18 | B02 | 被抓 |
| MUT-07 | spec.py:96 | 脱敏长度多一位 | 0 | 5 | D11 | 被抓 |
| MUT-08 | normalize.py:48 | 办结早于受理的脏数据不再被拒 | 0 | 11 | B15 | 被抓 |
| MUT-09 | cli.py:205 | 同件号多源上报去重改成「先到的赢」 | 0 | 6 | B03 | 被抓 |
| MUT-10 | corrections.py:91 | 冲正后 last_correction_id 指回被冲正那条 | 0 | 6 | D16 | 被抓 |
| MUT-11 | corrections.py:55 | 重复 correction_id 不再被拒 | 0 | 8 | D22 | 被抓 |
| MUT-12 | cli.py:209 | duplicates.csv 不再记录被覆盖的落选行 | 0 | 7 | B14 | 被抓 |
| MUT-13 | reconcile.py:11 | 作废件被计入已办结 | 0 | 3 | F02 | 被抓 |
| MUT-14 | cli.py:257 | 迟到影响清单的字段列表不再按字母序 | 0 | 2 | E06 | 被抓 |
| MUT-15 | extract.py:16 | camelCase 别名 mobile 丢失，jy 来源手机号脱敏为空 | 0 | 2 | F11 | 被抓 |
| MUT-16 | normalize.py:58 | 未知状态词直接透传而不是进 rejects | 0 | 18 | B09 | 被抓 |
| EQ-01 | cli.py:278 | 等价变异：`sorted(texts)` → `sorted(texts, key=lambda n: n)`（排序键等价写法） | **1** | 0 | — | 仍通过（110/110） |

> 注：MUT-01 / MUT-04 / MUT-15 的首个失败 CHECK 是 F11/F12/F14（dev 数据集逐字段对照）——因为 edge 数据集里该变异刚好被别的规则掩盖或落在 dev 才出现的组合上；dev 与 hidden 两套大集都在判分里，所以都被抓到。MUT-14 只被 E06/E07（迟到影响清单）抓到，说明增量回填那两条 CHECK 不是摆设。

## 失败 CHECK 明细（每个变异前 8 条，完整见 mutation_result.json）

| id | 失败 CHECK 列表 |
|---|---|
| MUT-01 | F11, F12, F14 |
| MUT-02 | D04, D05, F03, …… |
| MUT-03 | D02, D09, E01, …… |
| MUT-04 | F11, F12, F14 |
| MUT-05 | A01, A02, A03, A04, A05, A06, A07, A08（整包崩，84 条） |
| MUT-06 | B02, B15, C05, …… |
| MUT-07 | D11, D12, E01, …… |
| MUT-08 | B15, F02, F03, …… |
| MUT-09 | B03, B14, F03, …… |
| MUT-10 | D16, D26, D28, …… |
| MUT-11 | D22, D27, E01, …… |
| MUT-12 | B14, F01, F02, …… |
| MUT-13 | F02, F11, F14 |
| MUT-14 | E06, E07 |
| MUT-15 | F11, F12 |
| MUT-16 | B09, B15, D25, …… |
| EQ-01 | （无） |

## 怎么复跑

```bash
cd ~/clawhunt/18704
python3 checks/verify.py --mode mutants          # 37 s，写 checks/out/mutants.json
python3 -c "import json;d=json.load(open('checks/out/mutants.json'));print(d['single_point'],d['equivalent'])"
# {'total': 16, 'caught': 16} {'total': 1, 'still_passing': 1}
```

## 覆盖不到的（如实写）

- 变异只打在参考解的 8 个模块上，**没有**对 `tests/` 自身做变异（比如把某条 CHECK 改弱会不会漏检）——这一项由反作弊审计的作弊探针（C-01..C-04）部分代替。
- 没有做「组合变异」（两处以上同时改）——组合通常只会让失败更多，不构成漏检风险。
- 等价变异只做了一个（排序键等价写法）；其它等价写法（例如 `dict` 迭代顺序无关的循环）未逐一验证。
