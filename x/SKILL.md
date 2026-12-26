---
name: dewpoint-tidy
description: 对科研观测长表做只读画像、精确单位换算、检出状态分类和同键裁决，保留逐行与单元格证据并从原件复核。
---
# 观测长表清洗与质量核查

先确定一条有效观测的粒度，再决定对哪些字段换算、拆分或合并。
容器安装位置为 /skills/weekly-skill。本地从本包根目录运行，按实际位置调整输入、工作和交付目录。

## 先查原件，再核定方案
```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/decimal_sieve.py" digest --input /input --work /app/work
```
- 看 /app/work/digest.md 与 plan.starter.json。探底只写工作区，空目录也返回 0，缺件需按摘要补齐。
- 核对 case.json、task.md、数据字典、单位表和可选 environment/resources.yaml。
- 输入只读。工作区和交付区必须分开，不把附件或预览当作主表。
- 支持 CSV、TSV 和只读 SQLite 快照，文本尝试 UTF-8、UTF-16、BOM 与 GB18030。
- SQLite 指定 table。快照旁若有 WAL，须先取得已合并的一致副本。
- 要细查字段可另执行 `python3 -B "$S/scripts/decimal_sieve.py" sounding --input /input --work /app/work`。
- 在 surface_scan.json 对照字段名、非空与空白计数、不同值数量、样例和来源指纹。
- 检查 dew_draft.json。若有 observer_note 或关键字段为空，先按字典处理歧义。
- 仅有汇总记录时保留汇总层级，不能据均值和离散量反推个体或扩充样本。

## 冻结清洗清单
- 可从包根 dew_screen.json 另存草稿，按原件核实 file、keys、value、unit 和 to。
- file 是输入根内的相对路径。keys 要覆盖站号、指标、组别、时次等实际区分字段。
- 站号作为文本保留前导零。低基数整数可能标识类别，勿直接作为测量列。
- 单指标用一个目标单位。多指标给 analyte 和逐指标 to 映射，禁止跨量纲填补。
- 最小单指标草稿为 `{"file":"air.csv","keys":["site","date"],"value":"raw","unit":"u","to":"°C"}`。
- 按原始表头修改 plan.starter.json，核定单位和重复判据后另存为 /app/work/units.json。
- assign 可将合同必填键绑定到真实结果路径，例如 n_valid 指向 counts.kept。

## 清洗并独立复算
```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/decimal_sieve.py" /app/work/units.json /input /app/output
python3 -B "$S/scripts/row_balance.py" /app/work/units.json /input /app/output
```
- 两步使用同一份核定清单。若返回 2，先对照 uncertainty 区分科学错误、缺文件与待补字段。

## 修复与测量状态
- 清理 BOM、零宽字符、全角 ASCII 与首尾空白。保留原始字符串，不做上标兼容折叠。
- 复看修正后的表头，检查重名、列宽、保留列 __source 与 __spread。
- 数字、带 ± 的数值以及有合法端点的区间属于有效观测。
- 其余分开登记空白缺失、无效哨兵、未检出和截尾限值，语法异常另作待查。
- 真零 0 或 0.0 默认保留。frost_codes 中误列零时看 warnings 中的保护提醒。
- 只有原始字典确证零作哨兵且清单列出零，才将 zero_frost_logged 设为 true。
- ND 表示未检出。<LOD、<LOQ、>ULOQ 和 >ULOD 只保留方向与类别。
- 可换算的数值限值单列比较符、边界和目标单位。禁止把界限或半限值写作点估计。
- 读数分类与最终去向分开核对，不能把两套计数相加。

## 单位、有效数字与日期
- 识别 1.20×10⁻³ 等写法。若读数带单位后缀，先核对是否与独立单位列相符。
- 区分 mW 与 MW、m² 与 m⁻²。保留单位幂次和换算后有效末位零。
- 温标平移仅作用于中心值及区间两端，± 后的量只乘比例。
- 区间保留开闭性。上界小于下界或等端点却非闭区间时停止签收。
- 离散量不能为负。没有统计口径说明时，禁止把 ± 单方面解释为标准差或置信区间。
- synoptic_dates 指定日期列。无歧义日期改为 YYYY-MM-DD，月日不明时保留原串并提示。
- weather_bounds 按目标单位比较中心值或区间端点。越界仅标记，不能擅自截断。
- 详见 references/dew_measurements.md 的换算关系与状态判定。

## 同键裁决
- air_merge 为 same_air 时只合并规范内容等价的记录，实质冲突整组待核。
- full_sounding 按非空字段数择优，平局用原始字段字典序，不受行序影响。
- station_rank 按 observer_column 和 observer_order 选权威来源，最高优先级仍有争议时整组待核。
- hold_front 对原始字段不同的整组保留待核，即使换算后等值。任何方案都不能跨行拼接记录。
- 从 canonical_row、__source 追溯代表行。四种策略的例外见 references/observation_decisions.md。

## 质量核验与故障降级
- 对照 cleaned.csv、conflicts.csv、decisions.json、air_parcels.csv 与 sensor_marks.csv。
- 逐笔核查 missing.csv、invalid_numeric.csv、duplicates.csv、outliers.csv，四表单独记录缺测与限值、非法读数、重复和异常。
- 同指标同目标单位至少四个保留点值才加查 Tukey 围栏与修正 Z。中位绝对偏差为零时不作除法。异常标记不删除实测值。
- 从原表以有理数重算，核对端点、离散量、数值边界和单元格输出去向。
- kept、duplicate、held、conflict 之和必须等于源表数据记录数。
- 查看 dew_log.md 的去向、分类、目标单位和告警表述，回执中 status 为 completed 才可签收。
- `python3 -B /app/output/dew_return.py --skill-dir "$S"` 可在新目录对相同材料重放。

|现场情况|处理方式|
|---|---|
|日期歧义、单位冲突、越界或未决重复|保留原串或隔离成员，查 warnings，追踪完整时可交付|
|缺业务键、负离散量、非法数值或倒置区间|查看 uncertainty，核对字典及原件，保持未完成|
|关键列不明、目标单位无依据|使用画像和草稿确认，不猜测目标或汇总重复|
|输入变化、附件篡改或复核失败|停止签收，同源回退查看 delivery_audit.restored|

## 64 轮 / 900 秒安排
- 前 12 轮或约 180 秒核清粒度、测量状态、单位与模板草稿。
- 约 500 秒前完成清洗和总数平衡，约 740 秒前抽查异常键与单元格。
- 余下时间保留一次修正、重跑和合同验真，不借用先前失败版本冒充本次成品。

## 合同补值与交付
- 核对 result.json 的 sources、change_record、artifacts，查看 output_contract_check.needs_agent_mapping。
- 仅将已从原表或账本复算的待填值写入 /app/work/contract_values.json，保持合同要求的数字、布尔或结构类型。
- 若没有待填项，直接运行下方最后一条检查命令。补值不能修复无效区间、丢行或篡改。
```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/flight_io.py" /input /app/output --work /app/work --finalize-values /app/work/contract_values.json
python3 -B "$S/scripts/flight_io.py" /input /app/output --work /app/work
```
- 仅在非空 allowed_files 限制公开范围时裁剪，余件与未许可的 result.json 留在工作区。
- 要求 contract_valid 为真、待填清单为空且 status 为 completed。方案有变时从清洗步骤重新执行。
