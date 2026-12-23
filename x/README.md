# station-weave

用于把站点主测量、质控表、分区信息和独立读数副本核对到唯一观测键，再按预设设计比较、配对或回归。输出保留分母、读数、实际检验成员、逐项排除及可复查图件。

## 运行准备

建议使用 Python 3.10 及以上。基本联表与描述使用标准库。推断和完整示例需要 SciPy，PyMuPDF 可选，用于总体 SVG 栅格检查。缺少它时仍检查坐标、点数和文本位置。需要安装时可用 `python3 -B -m pip install scipy pymupdf`。

在本包根目录快速体验。

```sh
python3 -B examples/minimal-demo/run_demo.py
python3 -B -m unittest discover -s tests -v
```

容器的当前目录可以是 /app。输入目录只读，工作目录保存方案、检查点与受限附件，交付目录用于合同成品。

```sh
S=/skills/weekly-skill
python3 -B "$S/scripts/sample_weaver.py" --auto --input /input --work /app/work --output /app/output
python3 -B "$S/scripts/ledger_echo.py" /app/work/weave.json /input /app/output
python3 -B "$S/scripts/flight_io.py" /input /app/output --work /app/work
```

|命令或入口|退出码 0|退出码 2|
|---|---|---|
|sample_weaver.py|完成数据核对、成品与复算|来源冲突、推断停估、输入或合同未满足|
|ledger_echo.py|从原件重算与成品一致|统计、分母、图件、附件或回执不符|
|flight_io.py|交付状态及文件清单一致|原件或成品变化、合同缺件|

若自动识别存在歧义，从 [station_sounding.json](station_sounding.json) 复制方案，填写真实文件与列名，删去不适用的推断。可用 `python3 -B "$S/scripts/sample_weaver.py" /app/work/weave.json /input /app/output` 执行。按研究设计选择方法，不自动尝试多种检验后挑最小 p 值。

## 查阅与复跑

默认交付 members.csv、ledger.csv、exclusions.json、stats.json、report.md、tracks.svg、reflight_stations.py 和 result.json。预设推断另有 airmass_soundings.json、station_passage.csv、network_climatology.svg 及后续各项图件。公开白名单之外的材料在工作区保留。用 `python3 -B /app/output/reflight_stations.py --skill-dir "$S"` 对原始输入生成新的工作与输出目录，复核脚本也会检查原始文件摘要。

[观测键与联表故障](references/station_passage.md) · [预设检验与图件成员](references/airmass_inference.md) · [本地实测](SUBMISSION.md) · [许可](LICENSE.txt)
