# spectral-plot

从观测表与数据字典生成科研图版，交付可编辑 SVG、矢量 PDF、高分辨率 PNG、独立双语图注、各组明细和复跑脚本。先明确科学问题和独立观测单位，再决定图型与显著性检验。图型建议及每种备选的排除理由均可单独查看。

## 安装与示例

建议 Python 3.10 以上。离线执行使用本地已有依赖，无需调用远程服务。若环境尚未配齐，在可安装依赖的环境中执行下列安装行。中文图件请确认系统有 Noto Sans CJK SC、微软雅黑、黑体或宋体。

```sh
S=/skills/weekly-skill
python3 -B -m pip install matplotlib numpy scipy Pillow PyMuPDF fonttools
python3 -B "$S/examples/minimal-demo/run_demo.py"
python3 -B -m unittest discover -s "$S/tests" -v
```

本地把 S 改成本包根目录。演示将 ridge_flux.csv 与 case.json 复制到系统临时目录，运行列画像、自动绘图与复跑。第一幅图比较两组通量，第二幅图按组展示风速和通量的关联。脚本核对括号、样本数与复跑所得的表格、报告和图注字节，退出时清理临时文件。

## 目录与日常命令

|目录|用途|
|---|---|
|/input|只读的 case.json、task.md、CSV 或 TSV 或 SQLite，以及可选字段字典|
|/app/work|画像 wind_rose.json、绘图计划 ink.json、受限制的核验附件|
|/app/output|本次任务单独分配的公开目录，按合同文件清单交付|

```sh
S=/skills/weekly-skill
python3 -B "$S/scripts/trace_palette.py" wind-rose --input /input --work /app/work
python3 -B "$S/scripts/trace_palette.py" --auto --input /input --work /app/work --output /app/output
python3 -B "$S/scripts/print_probe.py" /app/work/ink.json /input /app/output
python3 -B "$S/scripts/flight_io.py" /input /app/output --work /app/work
```

|步骤|通过|需处理|
|---|---|---|
|wind-rose|0，已生成可审阅的图型建议|2，表名、字典或数据不可用|
|自动或显式绘图|0，导出并通过首轮检查|2，输入、绘制、复核失败或合同缺交|
|print_probe.py|0，重开成品与原表复核通过|非零，查看错误中的具体分图、图元或统计项|
|flight_io.py|0，原件与交付清单一致|2，回执未完成或签收内容已变化|

需要固定列选择时参考 [sky_window.json](sky_window.json)，另存到工作目录。使用 `python3 -B "$S/scripts/trace_palette.py" /app/work/ink.json /input /app/output` 代替自动绘图。自动路径常规文件名为 chart.svg、chart.png、chart.pdf、caption.txt。原有显式方案默认使用 profile 系列文件名与 legend.txt。明确的合同名称优先。

## 复查与复跑

先看 sky_proof.md 的分图表、方法与局限，再查 radiance_rows.csv 中每组 N、均值、区间半宽及单位。独立复核使用相同原表和计划。需重建时，从实际交付位置执行 `python3 -B /app/output/sky_return.py --skill-dir "$S" --input /input --work /app/replay-work --output /app/replay-output`。工作与成品使用新目录。

[图型与推断依据](references/sky_roles.md) · [出版、合同与排障](references/print_window.md) · [离线实测](SUBMISSION.md) · [MIT 许可](LICENSE.txt)
