---
name: flux-inference
description: 对观测表做组间、配对、列联、相关或线性回归分析，审计原始读数，从原表独立复算效应量、区间与报告。
---
# 站点通量与观测序列的统计推断

先明确要比较的观测单位、组别和方向，再确定检验。将原始读数、分析分母、效应量和报告逐步对齐。

## 一、只读盘点与核定方案
在容器中从 /app 调用下列命令。本地测试可将 S 改为本包根目录，同时指定三个互相独立的数据目录。
```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/contrast_lab.py" digest --input /input --work /app/work
```
- 先读 /app/work/digest.md，再核对 /app/work/plan.starter.json 的原始列名、单位和组序。
- 探底即使缺文件也返回 0。按摘要补齐原件和列定义，确认输入可读后再确定方案。
- 对照 /input/task.md 与 /input/case.json 改写草稿，另存为 /app/work/hypothesis.json。
- 最小示例 `{"dataset":"pm.csv","measure":"pm","unit":"ug/m3","factor":"zone","route":"welch","auto_export":true}`。
- 先查数据字典确认 zone 表示两个独立分组，若为同站复测须换成配对方案。

## 二、核实分析单位
- 读 /input/case.json、task.md、字段字典与原始表。核实独立观测、配对关系、方向和单位。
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

## 三、核对原始列与排除记录
- missing.json 记录含缺测的行及列，invalid_numeric.json 单列非法文本和非有限读数。
- duplicates.json 按原始全行识别完全重复，记录行号及首次位置。缺测码替换不参与比对。
- 默认 retain 保留完整重复行，duplicate_sensitivity.drop_exact 另算仅留首次的结果。
- outliers.json 记录原值、分组和触发规则。主分析执行 flag_and_retain，不自动删值。
- 组内至少 4 条时用 Tukey 1.5×IQR 和绝对修正 Z ≥ 3.5 任一命中，MAD 为零仅用前者。
- unmatched.json 另记编号和预定组序异常。分析只要求本次所用各列完整、可解析。
- 零方差、自由度不足或缺 NumPy / SciPy 时保留可估的描述结果，说明不可估部分。

## 四、按研究设计选择 route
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

## 五、按核定方案分析并从原表复算
```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/contrast_lab.py" /app/work/hypothesis.json /input /app/output
python3 -B "$S/scripts/estimate_replay.py" /app/work/hypothesis.json /input /app/output
```
- 构建后检查工作方案和原始文件指纹。复算按原表重新核对分母、估计量、区间、敏感性与报告。
- auto_export 设为 true 时默认写 stats.json 和 report.md。旧版显式方案未指定报告名时兼容 findings.md。
- 常规报告逐问交代分组总表、检验解释、效应量、原单位 95% 区间、敏感性和局限。
- 开放合同时核对 raw_snapshot.csv、cleaned.csv、row_quality.csv、descriptives.csv 与 posthoc.csv，缺测留空。
- 查看 assumptions.json 的各问诊断和 analysis_evidence.json 的成员、估计及 figures/*.svg 哈希。
- 复核未通过时先检查实际数据问题、公式和报告是否一致。更正方案后可在原输出目录重跑。
- 若仅提示合同仍有未决项，先核实科学量已通过复算，再查缺项清单。

## 六、补齐合同并验收
- 检查 result.json 的 output_contract_check.needs_agent_mapping 和 uncertainty。
- 只对可溯源的自定义字段，在 /app/work/contract_values.json 写入顶层键及其计算值，保留原 JSON 类型。
- 若无需补值，跳过带 --finalize-values 的命令。不能用补值覆盖复算失败或缺失附件。
```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/flight_io.py" --input /input --work /app/work --output /app/output --finalize-values /app/work/contract_values.json
python3 -B "$S/scripts/flight_io.py" --input /input --work /app/work --output /app/output
```
- 也可将补值命令中的 flight_io.py 换为 contrast_lab.py，保留相同的目录和补值参数。
- 补值后再次独立复算，核对 status 为 completed、contract_valid 为 true、待映射项已清空。
- 逐项核实 sources、change_record、artifacts 和 uncertainty，尤其留意单位和敏感性分母。

## 复查节奏与故障处置
- 64 轮 / 900 秒中，先用约 180 秒核清输入与研究问题，约 550 秒前完成分析与报告。
- 预留约 350 秒处理差异、复读附件、补齐合同与重新核验。方法细则见 references/methods_and_contract.md。
|发现|处理|
|---|---|
|站号重复或组别数量异常|对照原行和观测时次，查整数编码与前导零，不自行拼接无关样本|
|自由度不足、零方差或矩阵秩亏|保留描述统计，说明无法估计的量，核查共线性和设计约束|
|报告数值或校正结果漂移|从原表重算，核对组序、检验族、取整和敏感性口径|

## 特殊合同
- case.json 的 output_contract 规定的报告格式优先。仅在合同或任务明确要求逐行 key = value 时，按 stats_keys 顺序只写与 stats.json 一致的键值行，不附加标题、表格或其他数字。
- 非空 allowed_files 限制公开范围。未许可的 result.json 和复核附件留在 /app/work。
