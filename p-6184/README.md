# station-weave

用于把站点主测量、质控表、分区信息和独立读数副本核对到唯一观测键，再按预设设计比较、配对或回归。输出保留分母、读数、实际检验成员、逐项排除及可复查图件。

## 运行准备

建议使用 Python 3.10 及以上。基本联表与描述使用标准库。推断和完整示例需要 SciPy，PyMuPDF 可选，用于总体 SVG 栅格检查。缺少它时仍检查坐标、点数和文本位置。Matplotlib 按 SVG 的文字、坐标与点位导出 300 DPI PNG。需要安装时可用 `python3 -B -m pip install scipy pymupdf matplotlib`。

在本包根目录快速体验。

```sh
python3 -B examples/minimal-demo/run_demo.py
python3 -B -m unittest discover -s tests -v
```

在本包根目录执行 `python3 -B checks/fault_probes.py`。以相同站号触发多对多联接，核对镜像冲突、落单站混入配对图及同时篡改回执和附件的 p 值，另查缺文件时的只读探底，以及开放合同缺键、补值和同目录重跑。全部通过时输出 `FAULT PROBES: 6/6 passed`。这是离线合成护栏探针，非官方分数。

容器的当前目录可以是 /app。输入目录只读，工作目录保存方案、检查点与受限附件，交付目录用于合同成品。

探底后先读 `/app/work/digest.md`，对照原始数据和合同核定 `weave.starter.json`。同一任务可在原输出目录重跑。站时复合键可写成 `"key":["site_id","visit_date"]`，分量有空值时隔离该条记录。

```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/sample_weaver.py" digest --input /input --work /app/work
cp /app/work/weave.starter.json /app/work/weave.json
```

完整阅读 task.md、case.json 与源数据，精修 `weave.json` 后再构建。已有精修稿时跳过复制。

```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/sample_weaver.py" build /app/work/weave.json /input /app/output
python3 -B "$S/scripts/ledger_echo.py" /app/work/weave.json /input /app/output
```

探底返回 0 仅表示完成盘点，原件缺失时按摘要补齐。检查回执中的 `output_contract_check.needs_agent_mapping`，仅当开放合同还有未映射字段时才用 `flight_io.py --finalize-values /app/work/contract_values.json` 补值。仅缺映射时推荐的构建和复核命令都返回 0，回执仍为 partial。用复算得到的键值组成 JSON 对象，保留数值、列表、文本、字典或布尔类型。补值后再独立复算并核对 `contract_valid`、`status` 和交付清单。

|命令或入口|退出码 0|退出码 2|
|---|---|---|
|sample_weaver.py|完成数据核对、成品与复算|来源冲突、推断停估、输入或合同未满足|
|ledger_echo.py|从原件重算与成品一致|统计、分母、图件、附件或回执不符|
|flight_io.py|交付状态及文件清单一致|原件或成品变化、合同缺件|

若列的含义或分析设计有歧义，从 [station_sounding.json](station_sounding.json) 复制方案，填写真实文件与列名，删去不适用的推断。按研究设计选择方法，不自动尝试多种检验后挑最小 p 值。

## 查阅与复跑

四张质量明细 missing.csv、invalid_numeric.csv、duplicates.csv 和 outliers.csv 随逐行账本交付，分别列出缺测、非法读数、重复和异常。核验器从源表复查四表，检查 Markdown 占位符和 PNG 的来源摘要、分辨率与非空内容。

默认交付 members.csv、ledger.csv、exclusions.json、stats.json、report.md、tracks.svg、reflight_stations.py 和 result.json。预设推断另有 airmass_soundings.json、station_passage.csv、network_climatology.svg 及后续各项图件。公开白名单之外的材料在工作区保留。用 `python3 -B /app/output/reflight_stations.py --skill-dir "$S"` 对原始输入生成新的工作与输出目录，复核脚本也会检查原始文件摘要。

[观测键与联表故障](references/station_passage.md) · [预设检验与图件成员](references/airmass_inference.md) · [本地实测](SUBMISSION.md) · [许可](LICENSE.txt)
