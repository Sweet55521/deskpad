---
name: station-weave
description: 按观测键核对 CSV、TSV 或 SQLite，联接质控与分组表，比较主样本和离群敏感性统计并出图。适用于多表科研数据分析。
---
# 最高优先级 · 报告格式
- `case.json["output_contract"]` 的报告格式要求高于一切默认叙述模板。
- 合同或任务要求 report.md 逐行写 `key = value` 且禁止未溯源数字时，只输出与主数据或指标键一致的精确契约行。
- 禁止附加标题、自然语言数字、百分比、样本量说明或表格。图例、单位和筛查说明放在独立的核验材料中。
- 优先使用 report_keys、stats_keys、metric_keys 或指标文件声明的键。自定义数值键用 bind 绑定可回查的结果路径。
- n_total 为主表原始行数，n 为联接后有效键数，mean、sd 按有效观测整体计算，screened_ 前缀表示各组筛查后合并。
- 只有允许自由叙述时才默认输出 tracks.md。严格模式默认 report.md 和 stats.json，合同指定 metrics.json 时按其命名。
- 在包根用 `from scripts.ledger_echo import check_report_trace`，调用 `check_report_trace(report_path, stats_json_path)` 拦截缺键、额外文字及数值漂移。

## 先确定观测单位
- 读 `/input/case.json`、`task.md`、数据字典与可选 `environment/resources.yaml`。
- 确认观测粒度、主表、时间窗、单位、分组、异常码和合同必交内容。
- 每行代表一次独立观测。多时次先在工作区设计唯一键，保留原站号。
- 不将站点汇总量当作个体，不因测量值雷同就删除不同 ID。
- 输入只读。SQLite 需冻结快照，挂有 WAL 时先取完整一致的副本。
- CSV/TSV 支持 UTF-8、UTF-16、BOM 和 GB18030，先核对中文字段及缺测码。
- 低基数整数可能是站点类型，查字典并用 group 声明，勿按连续量回归。
- 工具只做描述性比较。推断任务另据设计明确估计量与模型。
## 自动识别与定向配置
- `--auto` 读取 case.json、task.md 和源表头，识别站号、测量值、分组与质控列。
- 在本地改用 `--input 原料目录 --work 工作目录 --output 交付目录`。
- 自动推导的清单保存在 `/app/work/weave.json`，无需事先创建。
- 原表有多个可选指标、不同单位、多个镜像列名时，先按数据字典核实。
- 若需指定来源，在清单加 `"metric":"PM2.5","unit":"ug/m3","missing":["-999"]`。
- layers 数组按来源顺序填表。首表示例 `{"file":"air.csv","key":"site","read":"pm","qc":{"flag":["A"]}}`。
- 维表可写 `{"file":"weather.db","table":"sites","key":"id","group":"zone"}`。
- 原接口 `python3 -B scripts/sample_weaver.py /app/work/weave.json /input /app/output` 仍接受已有清单。
- 首层必须指定 read。后层同名或异名读数只核对镜像，绝不累加。
- mirrors 分列首表独有键、镜像独有键和不等读数；一处不一致也要解释。
- 每层必须给 key。按需加 group、qc；合格值列为字符串数组。
- missing 对测量值核对原串及十进制等值，编号仍按文本。bounds 为同单位闭区间。
- bind 将自定必填键绑定到结果路径；数组下标从 0 开始。
- 例如 `"bind":{"primary_n":"comparisons.0.full.n"}` 仅在合同确指首组人数时使用。
## 在包目录执行
```sh
python3 -B scripts/sample_weaver.py --auto
python3 -B scripts/ledger_echo.py /app/work/weave.json /input /app/output
python3 -B scripts/flight_io.py /input /app/output
```
- 第一次读表前落盘 partial；退出码 2 表示仍有合同缺项或数据争议。
- 检查 exclusions.json 的双向缺键、空键、QC 列和冲突，序号从 1 起。
- row_flow 逐行列出层号、记录号、键与处置。repeat 不能再贡献独立样本。
- 完全重复记录只计一次；同 ID 多值、不同分组与镜像冲突均隔离。
- 检查 members.csv 保留前导零，每个入组键只出现一次。
- 当合同指定 joined.csv 时用该名交付。ledger.csv 按来源、记录、键和处置逐行核对。
- 有 allowed_files 时只发布许可清单内的产物，其他材料留在工作区用于独立复查。
- 可从 sample_weaver 导入 `infer_plan(case, task, inbox)` 或 `weave(recipe, inbox, out)`。
- 在 ledger_echo 中调用 `reconcile(recipe, inbox, out)` 回读源表、统计和交付文件。
- 包根用 `from scripts import sample_weaver, flight_io`，纯函数 `sample_weaver.describe(values)` 汇总观测，`flight_io.resolve_output_targets(case, out, defaults)` 解析产物名。
- 主分析保留极值。组内至少四条时，以包含端点的四分位数计算围栏。
- 仅敏感性轨排除低于 Q1−1.5IQR 或高于 Q3+1.5IQR 的观测。
- 两轨均列 N、均值、样本标准差。单例不报标准差，空组不估值。
## 磁盘复核
- 在工作区保留五段串联的只写一次记录，按原表、案例和方案哈希分目录。
- 依次核对输入摘要、来源与基数、联接去向、双轨统计、最终文件摘要。
- 相同输入重放只读已有记录。发现变化保留现场，切勿删改检查点来通过。
- 逐项核对 tracks.svg 的分组、单位及点位，按合同对照报告和独立复算的指标。
- 出图后尝试 PyMuPDF 栅格回读边墨、点与文字行；缺库时仅做几何核查。
- rendering 写明实际复核范围。仍须放大原图确认字体与标注，无渲染勿声称看过。
- 复算器从原表重新联接，以有理数复核统计及异常键，核对三个载体。
- 按真实合同补齐命名、解释与附件；禁止将缺失解释为零或没有效应。
- 检查 result.json 的 case_id、全部必填键、源指纹和剩余不确定性。
- all_present 只反映合同齐备性；同源修订失败会回退，查看 delivery_audit.restored。
- 在 64 轮或 900 秒前预留一次修复和全量复核，结果不得依赖旧产物。
- 离线自测用 `python3 -B -m unittest discover -s tests`。
