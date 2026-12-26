# flux-inference · 观测数据的统计推断与复算

用一份 CSV、TSV 或 SQLite 快照比较组别、核对配对变化、分析分类事件、估计相关或拟合线性回归。先看原始列与样本流，再读带单位的估计和敏感性结果。`case.json` 的 `output_contract` 优先于默认报告格式。

## 安装与试跑

激活 Python（3.10 或更新版本）环境后，在本包根目录执行以下命令。描述统计可仅用标准库，推断、演示和全量自测需要 NumPy 与 SciPy。

```sh
python3 -B -m pip install numpy scipy
python3 -B examples/minimal-demo/run_demo.py
python3 -B -m unittest discover -s tests -v
```

在本包根目录执行 `python3 -B checks/fault_probes.py`。注入缺测与故障读数、完全共线的自变量、符号颠倒的 Hedges’ g 和报告中多写的百分比，另查缺文件时的只读探底，以及开放合同缺键、补值和同目录重跑。全部通过时输出 `FAULT PROBES: 6/6 passed`。这是离线合成护栏探针，非官方分数。

[合成示例](examples/minimal-demo/README.md) 在系统临时目录分别生成科研报告和严格键值报告，逐项复算后清理。脚本不下载数据。

## 换成自己的数据

1. 将 `case.json`、一份主表和可选的 `task.md` 放入 `/input`。从 [示例合同](examples/minimal-demo/case.json) 起步，修改 `case_id`、`analysis.measure`、`unit` 与 `route`。
2. 多张表须指定 `analysis.dataset`，数据库还可指定 `db_table`。用 `factor`、`sequence` 固定组列和方向，用 `id` 标出唯一观测键。配对、事件和回归配置见[方法与契约](references/methods_and_contract.md)。
3. 输入目录、工作目录和交付目录互不嵌套。同一任务核定方案后可在原输出目录重跑。只读探底后检查 `/app/work/digest.md`，将 `plan.starter.json` 按原始任务核定并另存为 `hypothesis.json`。

```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/contrast_lab.py" digest --input /input --work /app/work
# 对照任务和数据字典核定草稿，另存为 /app/work/hypothesis.json
python3 -B "$S/scripts/contrast_lab.py" /app/work/hypothesis.json /input /app/output
python3 -B "$S/scripts/estimate_replay.py" /app/work/hypothesis.json /input /app/output
# 仅需补充合同字段时，先按复算结果准备 contract_values.json
python3 -B "$S/scripts/flight_io.py" --input /input --work /app/work --output /app/output --finalize-values /app/work/contract_values.json
python3 -B "$S/scripts/flight_io.py" --input /input --work /app/work --output /app/output
```

探底返回 0 仅表示完成盘点，原件缺失时按摘要补齐。检查回执中的 `output_contract_check.needs_agent_mapping`，仅当有未映射字段时运行补值命令。用复算得到的键值组成 JSON 对象，保留数值、列表、文本、字典或布尔类型。补值后再独立复算并核对 `contract_valid`、`status` 和交付清单。

## 多问复核

同一原表可在一个方案中声明 `analyses` 或 `questions`，每问单列 `analysis_id` 和 `route`。第一问仍提供原有顶层结果。各问有独立的纳入键、诊断、摘要和图件，明细按问题标识连接。对可能被误当连续值的少水平整数列，先核实 `warnings` 和 `column_roles`。

开放合同时，`raw_snapshot.csv` 保存解析后的原始单元格，`cleaned.csv` 保留行序和真零，缺测或分析列的非法读数留空。`row_quality.csv` 提供逐问入组及异常原因，`descriptives.csv` 记录分组统计，`posthoc.csv` 保留实际组对和校正量，未做组对检验时只有表头。`assumptions.json` 记录前提判断，`analysis_evidence.json` 列出各问估计、纳入成员、各表与矢量图摘要。`estimate_replay.py` 从原表复核这些附件。

## 命令与退出码速查

| 入口 | 用途 | 退出码 |
|---|---|---|
| `contrast_lab.py digest` | 只读探底并生成摘要与待核定方案 | `0` 已探测，缺件见摘要 |
| `contrast_lab.py` | 按已有方案运行，工作目录为方案所在目录 | `0` 完成，`2` 失败或有未决项 |
| `estimate_replay.py` | 在默认路径重读方案与原件 | `0` 一致，`1` 复算失败，`2` 参数错误 |
| `flight_io.py` | 复核默认目录的合同、原件与交付清单 | `0` 完整，`2` 未通过 |

`allowed_files` 仅列 `stats.json` 和 `report.md` 时，`result.json` 与账本都在 `/app/work`。复核时须保留工作目录。先查回执 `status` 和 `uncertainty`，再依据 `ledgers` 检查排除记录。严格键值报告只含同名数值行，统计解释留在工作回执。详见[评审路线](REVIEWER_GUIDE.md)。
