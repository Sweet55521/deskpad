# 统计设计、估计量与交付契约

## 从分析问题确定列角色

`--auto` 从 `case.json` 的 `analysis` 读取方案，结合 `task.md` 与表头推断未指定的角色。直接提供 `hypothesis.json` 时使用 `analysis` 对象自身的字段，`case_id` 和 `output_contract` 仍留在 `case.json`。每次只分析一张主表。

| 研究设计 | `route` | 字段与分析单位 |
|---|---|---|
| 描述 | `describe` | 数值 `measure`，可按 `factor` 分组 |
| 独立组 | `diagnose`、`student`、`welch`、`rank` | `factor` 标出组别，`sequence` 固定顺序，`measure` 为连续读数 |
| 同一对象前后两次测量 | `paired`、`paired_t`、`wilcoxon` | 宽表每行一对，`predictors: ["before"]`，`measure: "after"`，差值取后减前 |
| 分类事件 | `contingency`、`chi_square`、`fisher` | `factor` 为行，`measure` 为响应类别。二分类时用 `event` 固定目标事件 |
| 两个连续量的关联 | `correlation`、`pearson`、`spearman` | `predictors` 只放一个连续量，另一个写在 `measure` |
| 线性回归 | `ols` | `predictors` 按设计列出自变量，`measure` 是因变量，模型含截距 |

`unit` 记录结局单位，`dataset` 为输入目录内的相对路径。存在多张 SQLite 表时指定 `db_table`。使用已合并 WAL 的静态快照，数据库以 `mode=ro&immutable=1` 连接，叠加 `query_only` 和授权器白名单。程序只读表，不接受用户 SQL。

## 样本流与审计账本

1. 读取任何派生量之前，查 `raw_audit.hash_before`、`hash_after` 及 `inventory`。低基数整数列可代表站型。`1` 和 `1.0` 可以是同一类别，带前导零的标识需按数据字典核对。枚举值、仪器档位和真实连续读数有歧义时显式指定列角色。
2. `missing_codes` 用于预先声明缺测码。`missing.json` 记录缺失列，`invalid_numeric.json` 区分非空非法数值。两种记录可能指向同一行，样本流以 `cohort.n` 和 `cohort.omitted` 为准，不把账本长度直接相加。
3. `duplicates.json` 标出重复记录及首现位置。无独立键时，主分析 `retain` 保留整行重复，`drop_exact` 只在敏感性分支保留每个完全重复组合的首行。声明了 `id` 就须保证其非空且唯一，两次观测共享同一站号时须另选观测键。
4. `outliers.json` 按可用数值检查 Tukey 界限和修正 Z 分数。记 `IQR = Q3 − Q1`，围栏为 `[Q1 − 1.5 IQR, Q3 + 1.5 IQR]`。修正 Z 以中位数为中心、绝对偏差中位数 MAD 为尺度，`|0.67449 (x − median) / MAD| ≥ 3.5` 时标记。MAD 为零时不可作常规除法。`flag_and_retain` 保留原记录，另读敏感性分支。
5. `unmatched.json` 用于追溯编号或计划组别不符等问题。复核 `cohort.sequence`、`grouping` 的组分母和 `duplicate_sensitivity`，不要将离群、重复、无效读数混为一种排除原因。

## 如何读推断结果

- 独立组先看 Shapiro–Wilk 和以中位数为中心的 Levene 诊断。`diagnose` 在正态且方差相近时选 Student t 或单因素 ANOVA，方差不齐走 Welch t 或 Welch ANOVA，正态性证据不足时走 Mann–Whitney U 或 Kruskal–Wallis。预指定路线应在看结果前确定。预检对小样本的检出力有限。
- 组对方向为 `order` 第一组减第二组。`gap` 和 `gap95` 表示原单位均值差与双侧 95% 区间。按同一检验族执行 Holm 校正，将升序排列的 p 值依次乘以剩余比较数，取累积最大值，上限为 1。逐对区间不具备同时覆盖保证。
- Cohen d 用合并组内标准差标准化均值差，Hedges g 作小样本修正。Cliff δ 表示随机抽取两组观测时胜率减负率。η² 描述组间平方和占比，ε² 对应秩的组间差异。秩检验针对分布，均值差区间不等同于它的检验区间。
- 配对分析按完整行计算差值，自动路线依据差值正态诊断选择配对 t 或 Wilcoxon 符号秩。相关路线在 Pearson 线性相关与 Spearman 秩相关之间选择。相关系数无量纲，配对差才继承测量单位。
- 列联表用 Pearson χ² 和 Cramér V 衡量关联。自动路线遇到最低期望频数低于 5 的 2×2 表使用 Fisher 精确检验。先核对事件列和组序，再解释优势比与风险差。
- OLS 以 HC3 修正异方差标准误和系数区间。Ramsey RESET-2 将拟合值平方作为附加项，检查函数形式。Cook 距离大于 `4/n` 的行进入影响点清单，另拟合去除这些行的模型。比较系数方向和区间，不能据此宣称因果，也不能用 HC3 消除站点内相关性。

## 报告与可核验交付

要求逐行精确报告时，在 `output_contract` 中指定下列字段。合同中的格式要求优先于默认科研叙述。

```json
{
  "allowed_files": ["stats.json", "report.md"],
  "required_files": ["stats.json", "report.md"],
  "report_format": "strict key = value",
  "stats_keys": ["n_total", "n", "mean", "sd"]
}
```

`stats_keys` 选择能从当前设计得到的有限数值。每个键在报告中恰好出现一次，例如 `n = 19`。`check_report_trace(report_path, stats_json_path)` 以十进制数值核对，不接受额外标题、单位、百分号、空行或漏键。常规模式把分组、假设、估计、区间、敏感性和局限写成科研文字。

`required_fields` 约束回执，`required_files` 约束必交文件，`allowed_files` 限制公开目录。示例中 `result.json`、账本与 `hypothesis.json` 均在工作目录。复算既要给出原表和方案，也要保留这些私有文件。遇到零方差、不可估区间或合同缺项时查 `uncertainty`，不可把缺失估计填成零。

## 单计划多问与复核口径

顶层 `id` 标出唯一观测键，`analyses` 或 `questions` 任选一项。每个子项用 `analysis_id` 或 `question_id` 标识问题，省略时按顺序生成 q1、q2。问题标识不能重复或含路径分隔符。子项沿用单问的列和方法名，亦可用 `method`、`outcome`、`group`。各问可改变结局、方法、对照列和单位，必须共享原表、缺测码及观测键。

示例 `{"dataset":"station.csv","measure":"o3","id":"site","unit":"ppb","column_roles":{"zone":"categorical"},"questions":[{"analysis_id":"region","route":"welch","factor":"zone"},{"analysis_id":"change","route":"paired_t","paired_with":"earlier"}]}`。先按区域比较当日臭氧，再核对当日与前一个时次的站内变化。当第二问缺一条复测记录时，只缩小第二问的分母。若指定纯数值合同，可把 `stats_keys` 设为 `["region.n","change.n","change.mean_diff"]`。不带前缀的统计键取第一问。

用 `row_quality.csv` 的 `source_row` 与原表数据行一一对应，首条为 1。核对 `included`、缺测列、非法列、完全重复首次位置以及 Tukey 和修正 Z 标记，多个标记可同时成立。去重、离群值剔除仅在敏感性结果中改变分母。比对 `analysis_evidence.json` 中的文件 SHA-256 和每问成员，核实与图中站号、分组统计和声明方向一致。
