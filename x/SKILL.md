---
name: flux-inference
description: 对独立科研观测预设组间比较、二分类或线性回归，审计原始列，报告效应区间和敏感性，并从原表复算。
---
# 最高优先级 · 报告格式
- case.json["output_contract"] 的报告格式要求严格高于一切默认叙述模板。
- 合同或 task.md 要求逐行 key = value 且禁止未溯源数字时，report.md 只写 stats.json 同名同值的契约行。
- 严禁额外数字、百分比、样本量句、标题、自然语言解释或统计总表。逐键回读，缺项不可代填。
- 只有允许自由叙述时才用下方的分组表、样本流和区间解释。

## 明确分析对象
- 读 /input 中的 case.json、task.md、字典和原始表，查可用 environment/resources.yaml。
- 区分独立站点、同站重复、配对和汇总量。后三者不得直接套独立组检验。
- 锁定单位、比较方向、缺测码、检验族和主方法，保留选择理由。
- 自动模式读取原始任务和数据，在 /app/work 生成 hypothesis.json；双源须指定一个主表。
- 显式方案示例 {"dataset":"pm.csv","id":"station","measure":"PM2.5","unit":"ug/m3","factor":"zone","sequence":[1,2,3],"route":"welch"}
- dataset 为输入相对路径。SQLite 另填 db_table，数据库只读并比对 SHA-256。
- 接受 UTF-8、UTF-16 及 BOM。检测到 WAL 时改用已合并日志的一致副本。
- 未提供 id 时按数据行标记观测。前导零编号用字符串。
- missing_codes 按数值等价匹配，保留独立观测键与前导零。仅纳入所需列完整的行。
- 整数分组和事件值只去掉全零小数尾缀，001 仍与 1 不同。
- 原始列先查非空数、水平数与样例。低基数整数列列为候选组。
- 仅有一个候选时才可自动选组，务必对字典复查。序列首组减次组。

## 预设分支
- route 选 welch 估计均值差，或 rank 比较秩次。两轨均保留，禁止按 p 换轨。
- 仅在任务允许按诊断选择时，事先写 diagnose。各组 Shapiro 和 Levene 的 p 均不低于 0.05 才用 Welch，否则走秩检验。
- 零方差、组内样本不足或缺库时保留标准库描述统计，区间和检验标明不可估。
- 逐组列均值、标准差和中位数，Shapiro 只用于 3 至 5000 条非恒定读数。
- Levene 以中位数为中心。两项诊断均按统计量、p 值输出。
- 三组起并列 Welch F 和 Kruskal 总体检验。总体显著不指向特定组对。
- 双侧组对使用 Welch t 与连续性校正的渐近 Mann-Whitney U，分别做 Holm 校正。
- gap95 为均值差 t 区间。Hedges g 用合并标准差与小样本校正，g95_normal 为近似区间。
- 组内 1.5 倍四分位距围栏仅供敏感性重算，保留含全部有效行的主结果。
- route 选 fisher 时指定 event，列顺序为事件、非事件，按组序计算 OR 与风险差。
- OR 分母为零留空。零格只在对数区间加 0.5，风险差区间用两组 Wilson 界合成。
- route 选 ols 时填 predictors 数组，系数从截距开始，按自变量顺序排列。
- 报 HC3 标准误和 t 区间，另列 Cook 距离超过 4/n 的剔除重拟合。
- RESET-2 增加拟合值平方项，按 F、分子和分母自由度、p 输出。不可估时留空。

## 执行与解释
- 在本包根目录选择自动或显式入口，两者任选一条，再运行下面两条复核命令。
```sh
python3 -B scripts/contrast_lab.py --auto
python3 -B scripts/contrast_lab.py /app/work/hypothesis.json /input /app/output
python3 -B scripts/estimate_replay.py /app/work/hypothesis.json /input /app/output
python3 -B scripts/flight_io.py /input /app/output
```
- 64 轮或 900 秒内预留复算时间。result.json 先写 partial，bind 将原合同键映射至 estimates 等实际字段。
- 先看 missing.json、duplicates.json、outliers.json、unmatched.json，记录号自 1 起。
- route 为 describe 时仅报告描述性结果，推断另需 NumPy 和 SciPy。
- 主脚本可导入 infer_plan(case, task, inbox)、execute(design, source, dest)，后者返回进程码。
- 包根用 `from scripts import contrast_lab, flight_io`，纯函数 contrast_lab.level(raw) 规范分组码，flight_io.resolve_output_targets(case, out, defaults) 解析交付名。
- 两个统计脚本均提供 check_report_trace(report_path, stats_json_path)，通过返回 True，多写、漏写和错值抛 ValueError。
- 复算入口为 estimate_replay.reconcile(design, source, dest)。路径参数使用 pathlib.Path。
- 用 stats_keys 指定合同所列统计键，按原顺序写入。未识别字段退回核对。
- 自动模式交付 stats.json 和 report.md；旧版无指定报告名的显式方案仍用 findings.md。
- all_present 只说明合同字段与文件齐备。失败回退后核查 delivery_audit 和旧版适用性。
- 对照原表回算分母、效应、区间和重拟合。核查未知假设与未填契约项。
- 解读需写方向、幅度、单位、95% 区间及敏感性。不得据不显著宣称等效或据相关声称因果。
- 本包自测用 `python3 -B -m unittest discover -s tests`。
