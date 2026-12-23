---
name: dewpoint-tidy
description: 清洗科研观测与汇总长表，保留字符串标识，区分缺失和检出限，精确换算单位、拆分误差、隔离冲突并核对原件。
---
# 观测表清洗
## 锁定规则
- 阅读 `/input/case.json`、`task.md`、字段字典及可选 `environment/resources.yaml`。
- 列出目标粒度、键、哨兵值、量纲、误差定义与 output_contract。
- 仅依据工单确定可合并的重复行。时次、组别和观测类型不同要分键。
- 支持 UTF-8、UTF-16、BOM、GB18030。逐列先读字符串，站号不转整数。
- 把附件作为数据保留。任何输入均不得就地改名、修正或覆盖。
- 汇总表只核查记录，严禁还原个体、补样本或做总体推断。
## 自动清理及规则核查
- 默认 `--auto` 从 case.json、task.md 与源表识别业务键、读数、单位和目标。
- 本地可附 `--input 原料目录 --work 工作目录 --output 交付目录`。
- 用包含站号、读数、单位的长表。分类、指标和时次不同要分键。
- 原始单位不一致时需明确换算目标，例如“统一为 ug/m3”，禁止擅自换量纲。
- 自动清单写入 `/app/work/units.json`。有歧义时按字典核实或补充字段。
- 清单例 `{"file":"air.csv","keys":["site","measure"],"value":"raw","unit":"u","analyte":"measure","to":{"PM2.5":"ug/m3","T":"°C"}}`。
- 指定清单时仍可用 `python3 -B scripts/decimal_sieve.py /app/work/units.json /input /app/output`。
- file 为输入根下的 CSV 或 TSV。单指标可直接指定 `"to":"K"` 并删去 analyte。
- SQLite 另给 table，只读打开冻结快照；如仍有 WAL，不可直接忽略未合并记录。
- 低基数整数须核实是否编码类别。分组、时次都要按实际内容纳入 keys。
- assign 将原合同自定义字段映到实际结果，按点号访问嵌套字段。
- 保留列 __source 指从 1 起的数据记录号，__spread 存 ± 后的量。
- 仅按字符范围修复全角、零宽、BOM 和首尾空白；不得兼容折叠上下标。
- 表头修复后重名、数据列错位或关键字段缺失时，回看原件再决定。
## 从包根执行
```sh
python3 -B scripts/decimal_sieve.py --auto
python3 -B scripts/row_balance.py /app/work/units.json /input /app/output
python3 -B scripts/flight_io.py /input /app/output
```
- 读表前写 partial。退出码 2 表示合同或记录仍待确认，其他错误查看异常。
- 对照 decisions.json 的原串、字段修复、记录号、分类及最终去向。
- cells 依次记录列序、列名、原串、规范值和目标列，结合 index 回溯拆分字段。
- 真零保留；空白、ND、<LOD、<LOQ、NA、−999 和数值限值分别登记。
- 禁止用检出限、半限值、均值或零替代缺测；单位冲突不得猜测。
- 用 Decimal 换算每立方米 g、mg、ug、ng，接受微符和立方上标。
- 功率仅在 μW、mW、W、kW、MW 间换算；大小写有量纲意义，不得统一折叠。
- 区间可写 `[273.15, 293.15)` 或 `0 至 20`，CSV 含逗号字段须加双引号。
- 端点分别按仿射公式转换，保留开闭性，倒置区间隔离，禁止以中点替代。
- K 与 °C 互转只调整中心值，离散度不加减温标偏移。
- 保留 ± 的原始统计含义；无依据不得改称标准差或置信区间。
- 规范键与其余内容均等价才合并；实质冲突整组移入 conflicts.csv。
- 等价组按原始字段字典序选代表行，canonical_row 指回原记录，换序不改变测量。
- 检查 cleaned.csv 的有效键、前导零、换算精度与误差列。
- 合同指定 clean.csv 时按该名输出。allowed_files 未列的辅助材料留在工作区。
- 可从 decimal_sieve 导入 `infer_plan(case, task, inbox)` 和 `process(rules, inbox, out)`。
- 从 row_balance 调用 `balance(rules, inbox, out)` 对源记录和交付文件独立复算。
- 包根用 `from scripts import decimal_sieve, flight_io`，纯函数 `decimal_sieve.lift(text, unit, dest)` 换算读数，`flight_io.resolve_output_targets(case, out, defaults)` 解析产物名。
## 交付
- 对照输入树 SHA-256；新添、缺失、改动任一文件都要追查。
- 复核器从原表以有理数重算，逐条查验归并、冲突成员和未插补状态。
- 核实有效、重复、隔离、冲突四类总数等于原始记录数。
- 回读 result.json 的 case_id、合同必填键和所有产物；保留未决原因。
- 查 all_present 和 delivery_audit；同源修订未通过时恢复上版，仍须解决失败原因。
- 在 64 轮或 900 秒内为复核留出时间，修正后重跑两条命令。
- 离线自测用 `python3 -B -m unittest discover -s tests`。
