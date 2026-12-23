# dewpoint-tidy

将多指标观测长表整理为可复查的合格记录，保留未检出、限值、单位冲突与重复组的原始证据。输入可为 CSV、TSV 或指定表名的 SQLite 冻结快照。只需 Python 3.10 或更高版本的标准库，无需额外安装科学计算包。

## 离线演示和自测

在本包根目录运行。演示将两个纯文本输入复制到系统临时目录，复跑结束即清理。

```sh
python3 -B examples/minimal-demo/run_demo.py
python3 -B -m unittest discover -s tests -v
```

## 从容器工作目录执行

- /input 放原表、case.json、任务说明与可选字典。输入文件和附件均受原始指纹检查。
- /app/work 放画像、规则草稿、已确认配置及合同未允许公开的证据。
- /app/output 单独存放本次交付物。各案件使用独立目录。

```sh
S=/skills/weekly-skill
python3 -B "$S/scripts/decimal_sieve.py" sounding --input /input --work /app/work
python3 -B "$S/scripts/decimal_sieve.py" --auto --input /input --work /app/work --output /app/output
python3 -B "$S/scripts/row_balance.py" /app/work/units.json /input /app/output
python3 -B "$S/scripts/flight_io.py" /input /app/output --work /app/work
```

先看 surface_scan.json 和 dew_draft.json。表头和目标单位已明确时可直接执行自动模式。若调整了草稿，可将其保存为 /app/work/units.json，以 `python3 -B "$S/scripts/decimal_sieve.py" /app/work/units.json /input /app/output` 代替自动命令。包根 [dew_screen.json](dew_screen.json) 给出独立配置样例，使用前请按原始字典替换站号、指标、日期、来源和单位。

|步骤|退出码 0|退出码 2|
|---|---|---|
|sounding|生成只读画像和清单草稿|原件不唯一、不可读或工作区重叠|
|清洗|清洗结果、账本、合同与内部核验通过|表结构、规则、业务键、读数语法或交付异常|
|row_balance.py|从原表重算与成品一致|来源、数值、裁决、账本、摘要或报告不符|
|flight_io.py|回执完整且文件指纹一致|成品或来源改变、交付不完整|

## 从报告追到原始单元格

先看 dew_log.md 与 result.json，再核 cleaned.csv 的 __source、conflicts.csv 的完整成员、air_parcels.csv 的逐行去向和 sensor_marks.csv 的单元格记录。decisions.json 保留原表头、原串与裁决细节。使用 `python3 -B /app/output/dew_return.py --skill-dir "$S"` 可在独立目录重算和核验。白名单不许可的材料位于工作区。

[测量状态与单位换算](references/dew_measurements.md) · [同键裁决与交付复核](references/observation_decisions.md) · [本地检验记录](SUBMISSION.md) · [MIT 许可](LICENSE.txt)
