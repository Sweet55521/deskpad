---
name: flux-inference
description: 对观测表做组间、配对、列联、相关或线性回归分析，审计原始读数，从原表独立复算效应量、区间与报告。
---
# 最高优先级 · 报告格式
- case.json["output_contract"] 的报告格式要求严格高于一切默认叙述模板。
- 合同或 task.md 要求逐行 key = value 时，报告只写与 stats.json 同名同值的契约行。
- 禁止添加标题、百分比、样本量句、统计总表或任何额外数字。stats_keys 指定键序。
- 常规合同下写分组总表、检验解释、效应量、原单位 95% 区间、敏感性与方法局限。
- allowed_files 限制公开文件。未获许可的 result.json、账本等只写工作区。

## 先定分析单位
- 读 /input/case.json、task.md、字段字典与原始表。核实独立观测、配对关系、方向和单位。
- 主表支持 CSV、TSV、SQLite，文本接受 UTF-8 或 UTF-16。多源时用 dataset 指明相对路径。
- SQLite 用 db_table 指定表，只读不可变连接、query_only 与授权白名单共同限制操作。
- 检测到 WAL 时要求提供合并日志后的快照。读前读后比对原件 SHA-256。
- 可在 case.json 的 analysis 对象中设置 measure、unit、factor、sequence、route。
- 例如 {"dataset":"pm.csv","measure":"pm","unit":"ug/m3","factor":"zone","route":"diagnose"}。
- 自动模式生成 /app/work/hypothesis.json。存在多个候选列时先按字典核定，禁止按结果选列。
- 声明 id 意味着该列必须唯一且非空。无 id 时以原始行序标记，首行为 1。
- missing_codes 按数值等价识别。分组码 1.0 与 1 合并，带前导零的 001 单独保留。
- 低基数整数优先识别为分组编码，自动选择连续自变量时排除。明确连续含义后再指定 predictors。

## 先审原列
- missing.json 记录含缺测的行及列，invalid_numeric.json 单列非法文本和非有限读数。
- duplicates.json 按原始全行识别完全重复，记录行号及首次位置。缺测码替换不参与比对。
- 默认 retain 保留完整重复行，duplicate_sensitivity.drop_exact 另算仅留首次的结果。
- outliers.json 记录原值、分组和触发规则。主分析执行 flag_and_retain，不自动删值。
- 组内至少 4 条时用 Tukey 1.5×IQR 和绝对修正 Z ≥ 3.5 任一命中，MAD 为零仅用前者。
- unmatched.json 另记编号和预定组序异常。分析只要求本次所用各列完整、可解析。
- 零方差、自由度不足或缺 NumPy / SciPy 时保留可估的描述结果，说明不可估部分。

## 按研究设计选择 route
- describe 仅作描述。独立组用 diagnose，先看各组 Shapiro–Wilk 和中位数 Levene。
- 正态性预检适用于 3 至 5000 个非恒定读数。各组 p 均 ≥ 0.05 时再判断方差。
- 方差齐性 p ≥ 0.05 用 Student t 或单因素 ANOVA，否则用 Welch t 或 Welch ANOVA。
- 正态性未通过或无法确认时用 Mann–Whitney U 或 Kruskal–Wallis。
- 可预设 student、welch、rank 锁定方法。多组先看总体，组对按各检验族分别做 Holm 校正。
- 顺序按 sequence 前组减后组。均值差报 t 区间，秩检验对应分布差异，不能混作同一估计量。
- 报 Cohen’s d、Hedges’ g、Cliff’s δ，多组另报 η² 和 ε²。剔除标记值只作敏感性分析。
- paired 要求同一行配对，指定 paired_with，按 measure 减对应列计算差值及原单位区间。
- 差值通过正态性预检用 paired_t，否则用 wilcoxon。两种方法也可直接预设。
- contingency 用 factor 和分类 measure 建表。二乘二最小期望频数低于 5 用 Fisher，否则用卡方。
- 显式 fisher 需指定 event。chi_square 可分析多水平列联表，报告 Cramér’s V。
- 二乘二另报风险差、比值比与区间。零格只在对数区间中加 0.5，风险差合成 Wilson 界。
- correlation 使用 predictor 指明另一列。两列正态性预检均通过用 pearson，否则用 spearman。
- 相关系数的 Fisher 变换区间为近似值。相关不证明因果，未检出差异不证明等效。
- ols 用 predictors 列表预设自变量。先报截距，再按列序报系数、HC3 标准误与 95% t 区间。
- Ramsey RESET-2 增加拟合值平方项。另将 Cook 距离超过 4/n 的观测剔除后重拟合。

## 运行与复核
在本包根目录执行以下命令。首条自动生成方案，随后独立复算并核查交付合同。
```sh
python3 -B scripts/contrast_lab.py --auto --input /input --work /app/work --output /app/output
python3 -B scripts/estimate_replay.py /app/work/hypothesis.json /input /app/output
python3 -B scripts/flight_io.py /input /app/output
```
- 已有方案时用 `python3 -B scripts/contrast_lab.py /app/work/hypothesis.json /input /app/output` 替代首条。
- 自动模式默认写 stats.json 和 report.md。旧版显式方案未指定报告名时兼容 findings.md。
- 在包根用 `from scripts import contrast_lab, estimate_replay, flight_io`，路径参数用 pathlib.Path。
- contrast_lab.infer_plan(case, task, inbox) 解析方案，execute(design, source, dest) 执行分析。
- estimate_replay.reconcile(design, source, dest) 从原表复算分母、效应量、区间、敏感性与报告。
- 两个统计模块均可用 check_report_trace(report_path, stats_json_path) 拦截错值、漏键和多余行。
- 主脚本退出码 0 表示完成，2 表示 partial 或输入错误。复核命令非零时停止交付并查 uncertainty。
- all_present 仅表示契约齐备。复核 delivery_audit、原表指纹与重算结果后签收。
- 本包单测用 `python3 -B -m unittest discover -s tests -v`。
