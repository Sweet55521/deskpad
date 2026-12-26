---
name: flux-inference
description: 对观测表做组间、配对、列联、相关或线性回归分析，审计原始读数，从原表独立复算效应量、区间与报告。
---
# 站点通量与观测序列的统计推断

先核定分析单位、观测键和研究问题。报告格式以 case.json 的 output_contract 为准。
若明定逐行 `key = value`，仅按 stats_keys 顺序写与 stats.json 同名同值的行，不附加标题、表格或叙述数字。

## 1. 只读盘点观测与研究问题
```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/contrast_lab.py" digest --input /input --work /app/work
```
- 先通读 /input/task.md 与 /app/work/digest.md，对照原件写出精修方案 /app/work/hypothesis.json，确认内容完整后再运行 build。
**严禁直接拿未精修的 starter 交卷！必须完整阅读 `/input/task.md`、`/input/case.json` 与源数据/论文/原稿，将真实研究结论、定量证据、清洗/检验口径或逐处 PPT 修订指令写入 `/app/work/hypothesis.json`！**
- 本包按研究问题填写测量列、单位、组序、配对关系和检验口径，结论须有复算依据。
- 本步仅写 /app/work，不写交付回执。对照 digest.md 核实数据层级，不依显著性挑选方法。
- 最小示例 `{"dataset":"pm.csv","measure":"pm","unit":"ug/m3","factor":"zone","route":"welch","auto_export":true}`。
- 数据字典须确认 zone 表示独立分组，同站复测应采用配对分析。
- 主表支持 CSV、TSV、SQLite，文本接受 UTF-8 或 UTF-16。多源时用 dataset 指明相对路径。
- SQLite 用 db_table 指定表，只读不可变连接、query_only 与授权白名单共同限制操作。
- 检测到 WAL 时要求提供合并日志后的快照。读前读后比对原件 SHA-256。
- 可在 case.json 的 analysis 对象中设置 measure、unit、factor、sequence、route。
- 多个候选列都符合数据类型时，按任务所指的科学含义定列，不按结果筛选。
- 声明 id 意味着该列必须唯一且非空。无 id 时以原始行序标记，首行为 1。
- missing_codes 按数值等价识别。分组码 1.0 与 1 合并，带前导零的 001 单独保留。
- 2–6 水平整数列未标明分类时写入 warnings。按字典用 `"column_roles":{"zone":"categorical"}` 声明组别，编码不可直接当连续预测量。
- 单计划多问在顶层保留 dataset、id、unit、missing_codes，加入 analyses 或 questions 列表。
- 例 `{"dataset":"pm.csv","unit":"ug/m3","measure":"pm","analyses":[{"analysis_id":"zone","route":"welch","factor":"zone"},{"analysis_id":"all","route":"describe"}]}`。
- 各问分别取所需列的完整观测。按 analysis_id 检查各自分母，第一问沿用顶层统计键，后续用 `问题标识.统计键`。

### 原始列与排除记录
- missing.json 记录含缺测的行及列，invalid_numeric.json 单列非法文本和非有限读数。
- duplicates.json 按原始全行识别完全重复，记录行号及首次位置。缺测码替换不参与比对。
- 默认 retain 保留完整重复行，duplicate_sensitivity.drop_exact 另算仅留首次的结果。
- outliers.json 记录原值、分组和触发规则。主分析执行 flag_and_retain，不自动删值。
- 组内至少 4 条时用 Tukey 1.5×IQR 和绝对修正 Z ≥ 3.5 任一命中，MAD 为零仅用前者。
- unmatched.json 另记编号和预定组序异常。分析只要求本次所用各列完整、可解析。
- 零方差、自由度不足或缺 NumPy / SciPy 时保留可估的描述结果，说明不可估部分。

## 2. 核定研究设计并按精修方案构建
- describe 仅描述。auto 有分组时走 diagnose，先看各组 Shapiro–Wilk 和中位数 Levene。
- 正态性预检适用于 3 至 5000 个非恒定读数。各组 p 均 ≥ 0.05 时再判断方差。
- 方差齐性 p ≥ 0.05 用 Student t 或单因素 ANOVA，否则用 Welch t 或 Welch ANOVA。
- 正态性未通过或无法确认时用 Mann–Whitney U 或 Kruskal–Wallis。
- 两组可预设 student、welch、rank。多组可用 anova、welch_anova、kruskal，先看总体，再按检验族做 Holm 校正。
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

```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/contrast_lab.py" build /app/work/hypothesis.json /input /app/output
```
- 常规报告逐问交代样本来源、分组总表、效应量、原单位区间、敏感性和局限。auto_export 为 true 时写 stats.json 与 report.md。
- 同图保留观测标识，图件按分析编号命名。对照 analysis_evidence.json 中的图件哈希和实际纳入行。

## 3. 从原表复算与验收
```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/estimate_replay.py" /app/work/hypothesis.json /input /app/output
```
- 独立读取原表与核定方案，逐问复算入组、估计、诊断、区间和报告。
- 开放合同检查 raw_snapshot.csv、cleaned.csv、row_quality.csv、descriptives.csv、posthoc.csv，缺测留空。
- 复看 assumptions.json 与 figures/ 中的图。常规编码提示只进 warnings[]，合同齐全且复算一致时保持 completed，退出码为 0。
- 非空 allowed_files 限制公开范围。未许可的 result.json 和核验附件留在工作区。
- 核对 sources、change_record 和 artifacts。缺交、样本或统计量被改写时，按错误定位原始记录。
- 仅在开放合同的 output_contract_check.needs_agent_mapping 非空时，按原表复算自定义字段。
- 将结果保存为顶层对象，在 build 命令追加 `--finalize-values /app/work/values.json`。无待填键无需额外步骤。
- 单纯待映射时核验通过仍提示待填，回执保留 partial。最终检查 status 为 completed，contract_valid 为真。
- 预检适用范围与合同字段详见 references/methods_and_contract.md。
