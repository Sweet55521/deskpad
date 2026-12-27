---
name: flux-inference
description: 从 CSV、TSV 或 SQLite 只读盘点科研数据，逐问核对样本，完成描述、组间比较、配对、列联、相关和线性回归分析，并从原表复算报告。
---
# 科研测量数据的统计分析与复核

先确定观测单位、比较对象和差值方向。`case.json` 的 `output_contract` 决定交付内容和格式。
在技能根目录运行命令。输入、工作和交付目录相互独立。

## 1. 用 digest 盘点数据，核定列角色

```sh
python3 -B scripts/contrast_lab.py digest --input /input --work /app/work
```

- 阅读 `/input/task.md`、`/input/case.json`、数据字典和原表。先看终端的表名、行数和列类型，再从 `/app/work/digest.md` 核对唯一值数、缺测数、分类候选和示例值。
- 即使不能唯一推断测量列，也可按逐列画像选表。核实 `hypothesis.starter.json` 中的候选字段，将修订后的方案保存到 `/app/work/hypothesis.json`。缺少任务依据时先说明歧义，不凭显著性选列。
- `dataset` 填输入目录内的相对路径。每份方案用一张主表，多张表分开制定方案。SQLite 另填 `db_table`，使用已合并 WAL 的静态快照。只读连接不接收自定义 SQL。
- CSV、TSV 支持 UTF-8 或 UTF-16。表头去除首尾空白后须非空且互异。在 `raw_audit` 核对列名映射、原始行数、读前与读后的 SHA-256。
- `id` 表示唯一且非空的观测键。无此键时按原始数据行编号，首行为 1。受试者编号可重复出现，长表应另用 `subject` 指定。
- `measure` 是结局列，`unit` 是报告单位，`factor` 是分组列。分组码 1 与 1.0 合并，保留 001 的前导零。2–6 水平整数列可能是类别，按字典声明 `"column_roles":{"group":"categorical"}`，避免把组号当连续预测量。
- 空白、`NA`、`N/A`、`NULL`、`None`、`?`、`#N/A`、`missing`、`ND` 默认按缺测处理，忽略大小写。其他缺测码用 `missing_codes` 声明。保留有效零值，数值列中的 `NaN`、`Inf`、`-Inf` 和故障文本记为非法读数。
- 优先用 `unit_column` 指明单位列。核查 `<measure>_unit`、通用 `unit` 或 `units` 列和读数后缀。区分实验单元编号 U1、U2 与物理单位。混用 mg 和 ug 会阻断该问，须按数据字典统一单位后再分析，不能只改标签。

## 2. 预定分析问题和方法，再用 build 构建

下面的方案先比较 A、B 两组成年样本的测量值，再描述全表。两问共用数据源、观测键和缺测码，各问只要求所用列完整。

```json
{
  "dataset": "measurements.csv",
  "id": "record_id",
  "measure": "mass",
  "unit": "mg",
  "missing_codes": [-999],
  "auto_export": true,
  "analyses": [
    {"analysis_id": "contrast", "route": "welch", "factor": "group",
     "sequence": ["A", "B"], "where": [{"column": "age", "op": ">=", "value": 18}]},
    {"analysis_id": "overall", "route": "describe"}
  ]
}
```

- 单问可将该问字段直接写在顶层。多问用 `analyses` 或 `questions`，`analysis_id` 用互异的字母、数字、下划线或短横线组合。首问统计键可省略前缀，其他问使用 `overall.mean` 这样的限定键。
- `where` 可写在顶层或单问内。字典 `{"age":28,"group":["A","B"]}` 选取年龄等于 28 且属于 A 或 B 的行。条件列表支持 `==`、`!=`、`>`、`>=`、`<`、`<=`、`in`、`not_in`，条件须同时满足。筛选在 Python 中于入组前完成。
- 用 `route` 或 `method` 预定方法。核对独立性、样本量和量纲，再解释诊断结果。

| 研究问题 | 方法与常用别名 | 必查事项 |
|---|---|---|
| 描述 | `describe`（`summary`、`descriptives`） | 可加 `factor` 分组，核对各组有效例数 |
| 两独立组 | `welch`（`welch_t`、`t_test`、`ttest`、`ttest_ind`、`welch_t_test`）、`student`（`student_t`、`student_t_test`、`pooled_t`）、`rank`（`mann_whitney`、`mann_whitney_u`、`mwu`、`rank_sum`） | 按 `sequence` 前组减后组，明确等方差假设 |
| 多独立组 | `anova`（`oneway_anova`、`one_way_anova`）、`welch_anova`、`kruskal`（`kruskal_wallis`、`kw`） | 先看总体检验，再看各组对的 Holm 校正值 |
| 同一对象两次测量 | `paired`、`paired_t`（`paired_t_test`、`ttest_rel`）、`wilcoxon`（`wilcoxon_signed_rank`、`signed_rank`） | 配对数是有效分母，差值取后减前 |
| 分类事件 | `contingency`、`chi_square`（`chi2`、`chisq`、`chi_squared`）、`fisher`（`fisher_exact`） | 用 `factor` 和分类结局建表，二分类用 `event` 指明目标事件 |
| 相关 | `correlation`、`pearson`（`pearson_r`、`pearsonr`）、`spearman`（`spearman_r`、`spearmanr`） | 用 `predictor` 指明另一列，区分线性与单调关联 |
| 线性回归 | `ols`（`linear_regression`、`lm`、`hc3`） | `predictors` 按预定顺序列出自变量，模型含截距 |

- `auto` 有分组时走 `diagnose`，否则仅描述。各组非恒定读数在 3–5000 条时做 Shapiro–Wilk。各组 p 均 ≥ 0.05 后按中位数 Levene 判断方差，p ≥ 0.05 走等方差检验，否则用 Welch。正态性未通过或不能确认时走秩检验。小样本预检的检出力有限。
- 独立组报告原单位均值差、95% 区间、Cohen’s d、Hedges’ g 和 Cliff’s δ。多组另看 η² 和 ε²。秩检验针对分布差异，逐对均值差区间没有同时覆盖保证。
- 宽表指定 `"measure":"after","paired_with":"before"`，也可写 `"predictors":["before"]`。长表指定 `"subject":"person","condition":"visit","sequence":["before","after"]`，也可用 `subject_key` 和 `factor`。核对缺配与重复的对象－条件键。
- `paired` 根据差值正态性选配对 t 或 Wilcoxon。`contingency` 遇到最小期望频数低于 5 的二乘二表用 Fisher，否则用卡方。核查风险差与优势比的事件方向。
- `correlation` 在两列正态性预检均通过时用 Pearson，否则用 Spearman。相关不能证明因果。OLS 核查调整 R²、HC3 区间、残差正态性、学生化 Breusch–Pagan 和 RESET-2，比较剔除 Cook 距离超过 `4/n` 的观测后系数如何变化。
- **方法边界**　混合模型、纵向模型、生存分析、等价性检验 TOST、多重插补、中介分析和因果识别超出内置范围。保留可核实的描述统计，说明尚需的设计信息或专门方法，不强行替代。未检出差异不能证明等价。

```sh
python3 -B scripts/contrast_lab.py build /app/work/hypothesis.json /input /app/output
```

## 3. 用 estimate_replay.py 从原表复算并验收

```sh
python3 -B scripts/estimate_replay.py /app/work/hypothesis.json /input /app/output
```

- 逐问比对 `cohort` 的筛选排除数、纳入数和组序。用 `row_quality.csv` 对照 `raw_snapshot.csv` 与 `cleaned.csv`，分别查 `missing.json`、`invalid_numeric.json`、`duplicates.json`、`outliers.json` 和 `unmatched.json`。同一行可能有多个标记，不可相加推算分母。
- 主分析保留整行重复与标记值，另看 `duplicate_sensitivity.drop_exact` 和剔除标记值的敏感性结果。核查 `descriptives.csv`、`posthoc.csv`、`assumptions.json`，从 `analysis_evidence.json` 追溯成员、图件哈希和完整 Cook 距离。
- 开放合同下设 `auto_export` 为真，检查 `stats.json` 和 `report.md` 的效应方向、区间、诊断、局限与运行环境。保留 `reproduce.py`、原始输入和技能代码以便重跑。
- 严格合同指定 `key = value` 时，按 `stats_keys` 顺序逐行写与统计文件同名同值的有限数，每键一次，禁止标题、单位、额外数字或空行。非空 `allowed_files` 限定公开范围，未获许可的回执与证据留在工作目录。
- 核对 `required_fields`、`required_files` 和 `missing_files`。若合同要求 PNG 或 PDF，检查主问图件和交付哈希。仅当开放合同的 `output_contract_check.needs_agent_mapping` 非空时，从原表复算待填字段，将键值存成对象，在构建命令末尾追加 `--finalize-values /app/work/values.json` 后复验。
- 最终核验 `status` 为 `completed`、`contract_valid` 为真且退出码为 0。多问中个别问题不可估时检查 `warnings`，逐问披露原因。单问失败或全部不可估时保留 `partial` 和退出码 2，不能用零补写缺失估计。
