---
name: station-weave
description: 按观测键核对 CSV、TSV 和 SQLite，联接质控与分组表，隔离多对多冲突，完成分组、配对、关联、回归和列联检验并生成可重放的科研报告。
---
# 多来源站点观测联表与核验

先核实每个键代表的站点、观测时次和测量单位。组序、比较方向与主分析在看结果之前确定。

## 1. 只读盘点各层观测与联接键
```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/sample_weaver.py" digest --input /input --work /app/work
```
- 先通读 /input/task.md 与 /app/work/digest.md，对照原件写出精修方案 /app/work/weave.json，确认内容完整后再运行 build。
**严禁直接拿未精修的 starter 交卷！必须完整阅读 `/input/task.md`、`/input/case.json` 与源数据/论文/原稿，将真实研究结论、定量证据、清洗/检验口径或逐处 PPT 修订指令写入 `/app/work/weave.json`！**
- 本包按各层字段字典填写联接键、测量列、质控方向、排除及检验口径。
- 本步仅写 /app/work，不写交付回执。对照 digest.md 和原表查明质控方向与单位。

### 定义一次观测
- 最小方案 `{"layers":[{"file":"air.csv","key":["site_id","visit_date"],"read":"pm"}],"metric":"PM2.5","unit":"ug/m3"}`。
- 若每站只测一次，可写 `"key":"site_id"`。多时次时按站号和日期联接，必要时再加高度、小时或仪器编号。
- key 也可写为 composite_key。所有层同名时可在方案顶层统一给出，各层另有声明时按该层执行。
- 不同表可用不同列名，列数和语义顺序须一致。维表示例 `{"file":"sites.db","table":"stations","key":["id","day"],"group":"zone"}`。
- 键分量按文本保留前导零。任一分量为空则记 keyless，绝不将两个缺键行配在一起。
- 复合 id 用紧凑 JSON 数组编码，如 `["001","2026-01-03"]`，避免站号本身含分隔符而误合并。
- 首层 read 指定主测量。后续 read 只核对读数镜像，group 指定分组，qc 明确每列合格值。
- 质控示例 `"qc":{"flag":["A"]}`。未说明二值标志方向时先查字典，不能默认 1 合格。
- missing 只针对测量列，按文本和十进制等值匹配。bounds 为同单位闭区间，保留真零。
- 自定义指标可用 bind 直接关联结果，如 `"bind":{"primary_n":"comparisons.0.full.n"}`，数组从 0 计数。
- CSV 和 TSV 识别 UTF-8、UTF-16、BOM 和 GB18030。原表表头须唯一。
- SQLite 使用只读冻结快照和查询白名单。若有 WAL，先取得合并日志的一致快照。

### 对照主表与镜像
- 每键只计一次。完全相同行的后续副本标记 repeat，同键存在不同值时隔离整键。
- 对多对多键，先计算直接内联的潜在行数，再去重、隔离冲突。查 station_census.many_to_many。
- raw_join_rows 为各共同键在各层行数乘积之和，减去 matched_keys 得到 excess_rows。
- eligible_keys 应与 members.csv 的数据行数、ledger.csv 中 sample 的个数一致。
- mirrors 分列主表缺失、镜像缺失与读数不同的键。未匹配项隔离并提示，读数冲突须核查数据批次。
- exclusions.json 和 ledger.csv 按层号、原始行号追踪排除项。一行可有多种原因，不能相加当人数。
- missing.csv、invalid_numeric.csv、duplicates.csv、outliers.csv 分开记录缺测、非法数字、重复与异常。
- 主分析保留全部合格值。组内至少四条时，用含端点的四分位数估计 1.5 倍四分位距围栏。
- 敏感性分析才移除围栏外观测。分别核对样本量、均值和样本标准差，单例标准差不可估。

## 2. 核定主分析与配对方案后构建
- 无预设问题时只做描述与敏感性筛查。需要推断时参照 station_sounding.json，在 soundings 中逐项填写 sounding_id 和 wind_test。
- 独立两组用 crosswind_welch、crosswind_pooled 或 crosswind_rank。先核查方差假设与配对关系。
- 多组选 sector_welch、sector_pooled 或 sector_rank。每个检验内对两两比较做 Holm 校正。
- 用 airmass_order 明确比较顺序，组间差按前组减后组。核对原单位均值差和 95% 区间。
- 复测选 twin_t 或 twin_signed。airmatch 可填同表列名或复测表的 file、key、read。
- 复测表与镜像分开。按完整键交集配对，方向为复测减首测，禁止按行号配对。
- 分别报告两次测量的边缘均值差与完整配对估计。缺测模式不同时两者可能不同。
- 相关用 coflow_pearson 或 coflow_spearman。windline_ols 将主测量对 airmatch 做含截距回归。
- 查看杠杆值与残差，并对照移除 h 大于 4/n 后的重拟合。主分析保留原观测。
- 二乘二表用 occurrence_fisher 或 occurrence_chi，明确 event_mark 和组序。空边际停估，稀疏表不做卡方近似。
```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/sample_weaver.py" build /app/work/weave.json /input /app/output
```

## 3. 独立复核联表、统计量与交付
```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/ledger_echo.py" /app/work/weave.json /input /app/output
```
- 独立重建键集合、排除账本和统计量。查 station_passage.csv 与 airmass_soundings.json 中的成员、方向、区间和 p 值。
- 默认报告包含队列流程、来源、主分析、敏感性对照及局限。由一份结果填入各处，清除未解析占位符。
- 仅当合同或任务明确要求纯 key = value 且禁止额外数字时，逐行输出指定指标。合同优先。
- 默认交付可编辑 SVG，具备 Matplotlib 时另产出 300 DPI PNG。缺栅格核验能力仅提示几何检查范围。
- 有推断时用 network_climatology.svg 展示总体描述，首项推断使用合同主图，后续图以 sounding_id 区分。
- 非空 allowed_files 限制公开目录，未获许可的核验附件和回执留在工作区。保留 reflight_stations.py 供独立重放。
- 核对 sources、artifacts 和 change_record。五段记录串联输入、来源基数、成员去向、统计结果和成品摘要。
- 常规版式提示只进 warnings[]，合同齐全且复算一致时保持 completed，退出码为 0。
- 仅开放合同的 output_contract_check.needs_agent_mapping 非空时，按原件核算并用 --finalize-values 补值。保留原始类型，不覆盖实测统计。
- 文件缺失或内容改动时检查具体差异与原始记录。不得改写检查点来消除告警。
- 细节见 references/station_passage.md 和 references/airmass_inference.md。
