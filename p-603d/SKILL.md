---
name: dewpoint-tidy
description: 对科研观测长表做只读画像、精确单位换算、检出状态分类和同键裁决，保留逐行与单元格证据并从原件复核。
---
# 观测长表清洗与质量核查

## 1. 只读盘点原件
```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/decimal_sieve.py" digest --input /input --work /app/work
```
- 先通读 /input/task.md 与 /app/work/digest.md，对照原件写出精修方案 /app/work/units.json，确认内容完整后再运行 build。
**严禁直接拿未精修的 starter 交卷！必须完整阅读 `/input/task.md`、`/input/case.json` 与源数据/论文/原稿，将真实研究结论、定量证据、清洗/检验口径或逐处 PPT 修订指令写入 `/app/work/units.json`！**
- 本包按字段字典填写主键、目标单位、缺测标志和同键裁决规则。
- 本步仅写 /app/work，不写交付回执。对照 digest.md 和原始表头，明确一行代表一次采样还是一组汇总。
- 支持 CSV、TSV 和 SQLite 快照。文本兼容 UTF-8、UTF-16、BOM 和 GB18030。
- SQLite 用 table 指定数据表。旁有 WAL 时须取得已合并的一致快照。
- file 是输入根内的相对路径。keys 覆盖站号、指标、时次、组别等区分字段，站号保留前导零。
- 只有汇总记录时保留原层级，不能从均值和离散量反推个体或扩充样本。

## 2. 按精修后的清洗方案构建
- 示例 `{"file":"air.csv","keys":["site","date"],"value":"raw","unit":"u","to":"°C"}`。
- 多指标用 analyte 和逐指标 to 映射，禁止跨量纲填补。assign 可将已算出的 counts.kept 绑定到自定义字段。
```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/decimal_sieve.py" build /app/work/units.json /input /app/output
```

### 修复与测量状态
- 清理 BOM、零宽字符、全角 ASCII 与首尾空白。保留原始字符串，不做上标兼容折叠。
- 复看修正后的表头，检查重名、列宽、保留列 __source 与 __spread。
- 数字、带 ± 的数值以及有合法端点的区间属于有效观测。
- 其余分开登记空白缺失、无效哨兵、未检出和截尾限值，语法异常另作待查。
- 真零 0 或 0.0 默认保留。frost_codes 中误列零时看 warnings 中的保护提醒。
- 只有原始字典确证零作哨兵且清单列出零，才将 zero_frost_logged 设为 true。
- ND 表示未检出。<LOD、<LOQ、>ULOQ 和 >ULOD 只保留方向与类别。
- 可换算的数值限值单列比较符、边界和目标单位。禁止把界限或半限值写作点估计。
- 读数分类与最终去向分开核对，不能把两套计数相加。

### 单位、有效数字与日期
- 识别 1.20×10⁻³ 等写法。若读数带单位后缀，先核对是否与独立单位列相符。
- 区分 mW 与 MW、m² 与 m⁻²。保留单位幂次和换算后有效末位零。
- 温标平移仅作用于中心值及区间两端，± 后的量只乘比例。
- 区间保留开闭性。上界小于下界或等端点却非闭区间时停止签收。
- 离散量不能为负。没有统计口径说明时，禁止把 ± 单方面解释为标准差或置信区间。
- synoptic_dates 指定日期列。无歧义日期改为 YYYY-MM-DD，月日不明时保留原串并提示。
- weather_bounds 按目标单位比较中心值或区间端点。越界仅标记，不能擅自截断。
- 详见 references/dew_measurements.md 的换算关系与状态判定。

### 同键裁决
- air_merge 为 same_air 时只合并规范内容等价的记录，实质冲突整组待核。
- full_sounding 按非空字段数择优，平局用原始字段字典序，不受行序影响。
- station_rank 按 observer_column 和 observer_order 选权威来源，最高优先级仍有争议时整组待核。
- hold_front 对原始字段不同的整组保留待核，即使换算后等值。任何方案都不能跨行拼接记录。
- 从 canonical_row、__source 追溯代表行。四种策略的例外见 references/observation_decisions.md。

## 3. 从原表独立核验
```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/row_balance.py" /app/work/units.json /input /app/output
```
- 对照 cleaned.csv、conflicts.csv、decisions.json、air_parcels.csv 与 sensor_marks.csv。
- 逐笔核查 missing.csv、invalid_numeric.csv、duplicates.csv、outliers.csv，四表单独记录缺测与限值、非法读数、重复和异常。
- 同指标同目标单位至少四个保留点值才加查 Tukey 围栏与修正 Z。中位绝对偏差为零时不作除法。异常标记不删除实测值。
- 从原表以有理数重算，核对端点、离散量、数值边界和单元格输出去向。
- kept、duplicate、held、conflict 之和必须等于源表数据记录数。
- 查看 dew_log.md 的去向、分类、目标单位和告警表述，回执中 status 为 completed 才可签收。
- dew_return.py 冻结方案与来源摘要，供其他人用相同输入在独立目录重放。

|现场情况|处理方式|
|---|---|
|日期歧义、单位冲突、越界或未决重复|保留原串或隔离成员，查 warnings，追踪完整时可交付|
|缺业务键、负离散量、非法数值或倒置区间|查看 uncertainty，核对字典及原件，保持未完成|
|关键列不明、目标单位无依据|使用画像和草稿确认，不猜测目标或汇总重复|
|输入变化、附件篡改或复核失败|停止签收，同源回退查看 delivery_audit.restored|

### 交付回执
- 查看 result.json 的 sources、change_record、artifacts，按清单核对公开文件及摘要。
- 非空 allowed_files 限制交付范围，未许可的附件和回执只保留在工作目录。
- 常规提醒只写 warnings[]，合同齐全且复算一致时保持 completed，退出码为 0。
- 仅开放合同的 output_contract_check.needs_agent_mapping 非空时，按原始记录计算缺值。
- 可在 build 命令中追加 `--finalize-values /app/work/values.json` 传入顶层对象。未补齐时回执仍标为 partial。
- 复核退出码 0 表示复核步骤通过，最终签收还需 status 为 completed 且 contract_valid 为真。
