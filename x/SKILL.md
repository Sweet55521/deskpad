---
name: station-weave
description: 按观测键核对 CSV、TSV 和 SQLite，联接质控与分组表，隔离多对多冲突，完成分组、配对、关联、回归和列联检验并生成可重放的科研报告。
---
# 多来源站点观测联表与核验

先确定每个键代表的站点和时次，预设估计量、组序与比较方向，再核对读数、样本去向和图件。
在容器执行下列命令。本地测试时可将 S 改为本包根目录，并同时改写三个数据目录。
```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=/app/submission
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/sample_weaver.py" --auto --input /input --work /app/work --output /app/output
python3 -B "$S/scripts/ledger_echo.py" /app/work/weave.json /input /app/output
python3 -B "$S/scripts/flight_io.py" /input /app/output --work /app/work
```
- 首条脚本推导方案、执行联表并复核。后两条分别独立重算和核验合同。
- 退出码 0 表示当前步骤完成，2 表示合同缺项、输入错误、数据争议或复验失败。
- 先查 result.json 中的 status、uncertainty 和 delivery_audit，再决定是否签收。
- 输入、工作和交付目录应独立。调用方可从 /app 运行，脚本路径由上方 S 解析。

## 输入与分析单位
- 查 /input/case.json、task.md、数据字典与可选 environment/resources.yaml。
- 核实时间窗、主表、分组、缺测码、单位和合同必交内容。
- 每个非空观测键至多贡献一次。多时次数据先确认唯一观测键，保留原站号。
- 不把站点汇总量当作个体，也不按读数是否相同合并不同站号。
- CSV、TSV 可读 UTF-8、UTF-16、BOM 和 GB18030。按实际表头核实中文字段。
- SQLite 只接收冻结快照，遇 WAL 停止。连接启用只读、immutable、query_only 与授权白名单。
- 主表和镜像的行序可以不同。站号按文本处理，前导零不得丢失。
- 输入文件只读。多个指标、单位不一或质控代码不明时先查原始字典。

## 指定方案
- 自动模式从表头和任务识别站号、读数、分组与 QC，方案存为 /app/work/weave.json。
- 也可先在 case.json 提供 layers、metric、unit，按需设置 missing、bounds 和 bind。
- 明确方案用 `python3 -B "$S/scripts/sample_weaver.py" /app/work/weave.json /input /app/output`。
- layers 首项例 `{"file":"air.csv","key":"site","read":"pm","qc":{"flag":["A"]}}`。
- 维表示例 `{"file":"sites.db","table":"stations","key":"id","group":"zone"}`。
- 每层都需 key，首表必须有 read，后续 read 只校验镜像，绝不累加。
- group 按类别处理。qc 的合格值用字符串数组，二值旗标需明示合格方向。
- missing 仅核对测量值的原串及十进制等值。bounds 为同单位闭区间，真零默认保留。
- 自定义合同键用 bind 绑定结果路径，列表下标从 0 开始。例 `{"primary_n":"comparisons.0.full.n"}`。

## 联表与分母
- 先对比主表与镜像的缺键、额外键及不同读数，再看各层重复与质控标记。
- 相同键的完全重复行留一条，重复行记 repeat。同键多值、分组不一致均隔离。
- 查看 station_census 的 raw_join_rows、matched_keys、many_to_many、excess_rows 和 eligible_keys。
- 核对 members.csv 每键一行，ledger.csv 收录全部原始行，exclusions.json 对应隔离原因。
- 空键按层号和记录序号追踪。排除原因可重叠，不能用各类原因总数充当排除人数。
- 主分析保留全部合格值。每组至少四条时，用包含端点的四分位数计算围栏。
- 仅敏感性分析排除低于 Q1−1.5IQR 或高于 Q3+1.5IQR 的观测。
- 两种口径均列样本量、均值与样本标准差。单例标准差不可估，空组不填零。

## 预设推断与复测配对
- 从 station_sounding.json 复制一份草稿到工作区，按真实研究设计删改，再以位置参数运行。
- 在 soundings 中逐项声明 sounding_id 与 wind_test，方法表见 references/airmass_inference.md。
- 不预设推断时只做描述、质控与敏感性筛查，严禁先看显著性再挑方法。
- 独立两组可选 crosswind_welch、crosswind_pooled 或 crosswind_rank。
- 多组对应 sector_welch、sector_pooled、sector_rank，组间两两比较在同一检验内做 Holm 校正。
- 用 airmass_order 指定分组及顺序，差值按先组减后组。记录原单位均值差与 95% 区间。
- 对象配对用 twin_t 或 twin_signed。airmatch 给同表列名或独立复测表的 file、key、read。
- 复测表不能又作为读数镜像。完整配对取键交集，按复测减首测，禁止按行号对齐。
- 单列两个时点各自合格观测的边缘均值差，不能拿它充当完整配对估计。
- 相关用 coflow_pearson 或 coflow_spearman。windline_ols 将主测量对 airmatch 做含截距的一元回归。
- 查残差与杠杆值，另看移除 h 大于 4/n 后的重拟合，主分析保留原观测。
- 二乘二列联用 occurrence_fisher 或 occurrence_chi，确认事件值 event_mark 和暴露组顺序。
- 检查比值比与风险差，空边际停估。最小期望频数不足五时停止卡方近似。
- 逐项对照 station_passage.csv 与 airmass_soundings.json。每张推断图只能包含该检验的实际成员。
- 总体描述图使用 network_climatology.svg。第一项推断用合同主图，后续分图以 sounding_id 区分。

## 输出、时限与复查
- 报告开头回答本次比较，列来源与样本流程、主分析和敏感性对照、双源差异及局限。
- 查 result.json、report.md、stats.json、清洗表、逐行账本、图件与 reflight_stations.py。
- 用 `python3 -B /app/output/reflight_stations.py --skill-dir "$S"` 在独立目录重建成品。
- 五段只写一次的记录串联输入、来源基数、联表去向、双轨统计与产物摘要。
- 复核器从原表重新联接，用有理数重算描述统计，再核对区间、p 值与图上成员。
- 64 轮 / 900 秒内，前 12 轮核清来源与问题，约 180 秒前冻结清单。
- 约 540 秒前完成联表、推断与出图，至 760 秒前检查排除、图件和报告。
- 余下时间留给一次针对性修正和独立重放。切勿删改既有记录绕开核验。
- 联表账本和故障定位详见 references/station_passage.md。

## 故障处置
|发现|处理|
|---|---|
|镜像不一致或源指纹变化|保留差异键和原始证据，核实数据批次后重跑|
|样本不足、缺 SciPy 或估计退化|保留描述性结果和停估理由，必需推断缺失时不签收|
|缺 PyMuPDF|仅核总体图几何，检查 rendering，不声称已核像素|
|图与样本不符或区间漂移|检查该检验的键集合与测量方向，回读原件重新生成|
|交付失败|查看 uncertainty 与 delivery_audit.restored，不能只看 all_present|

## 特殊合同
- 仅当明确要求纯 key = value 行且禁止额外数字时，按指定指标键输出严格报告，合同优先。
- 有 allowed_files 时仅发布许可项，未许可的回执与核验附件在工作区保留。
