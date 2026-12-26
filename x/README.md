# aerosol-talk

把论文原文、图表题注与数据读数编排为可编辑的学术汇报。完整流程建立分页索引、读取模板特征、编排每页证据与讲稿，再重新打开实际保存的稿件并导出投影。适合有可核对正文、明确汇报范围及时间要求的场景。

## 环境与离线自测

使用 Python 3.10+，安装 python-pptx、Pillow、PyMuPDF。完整投影复查还需安装 LibreOffice，使 soffice 可从命令行启动，并准备论文和模板使用的字体。容器里 S 设为挂载目录，本地设为本包的绝对路径。安装好依赖后，演示与测试均可断网运行。

```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B -m pip install python-pptx Pillow PyMuPDF
python3 -B "$S/examples/minimal-demo/run_demo.py"
python3 -B -m unittest discover -s "$S/tests" -v
```

在包根运行 `python3 -B checks/fault_probes.py`。离线合成护栏探针核对站点柱值对调、差值错算、负柱零轴漂移和工作簿篡改，另查缺件探底及开放合同缺键、补值与重跑。结果不代表官方分数。

## 目录与快速上手

|位置|约定|
|---|---|
|/input|只读的 case.json、task.md、论文、原始图表及可选模板、起始稿|
|/app/work|分页来源、模板画像、talk.json、渲染日志、投影和核查用图|
|/app/output|公开交付件，建议每个任务独立目录|

在 case 指定 paper 和可选的 skin、seed_deck，文件路径都相对输入根。自动模式读取页数和时长要求。明确逐页方案可从 [plume_course.json](plume_course.json) 起草，逐项核准原始摘录后保存到 /app/work/talk.json。先检查索引，不用演示数字代替论文数据。

```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/claim_stage.py" digest --input /input --work /app/work
python3 -B "$S/scripts/claim_stage.py" transect --input /input --work /app/work
```

按 /input/task.md 和 /input/case.json 审阅工作区 digest.md 和 plan.starter.json。补齐来源与目标，另存为 /app/work/talk.json 后构建。

```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/claim_stage.py" /app/work/talk.json /input /app/work /app/output
python3 -B "$S/scripts/talk_lens.py" /app/work/talk.json /input /app/work /app/output
```

若回执的 output_contract_check.needs_agent_mapping 仍有缺项，按来源计算对应顶层字段，写入 /app/work/contract_values.json。用下面第一条命令补值，无缺项则只执行验收命令。补值后再次独立复核，实际内容或版式错误仍须修订清单后重建。

```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/flight_io.py" --finalize-values /app/work/contract_values.json --input /input --work /app/work --output /app/output
python3 -B "$S/scripts/flight_io.py" /input /app/output --work /app/work
```

|阶段|退出码 0|退出码 2|
|---|---|---|
|transect|取得可用的源文索引与模板信息|检查路径、正文、加密状态和依赖|
|claim_stage.py|构建、核验并交付|核查 uncertainty 和缺失的来源、依赖或必交件|
|talk_lens.py|成稿和投影复查通过|存在内容、图形、模板或投影异常|
|flight_io.py|合同和文件摘要一致|验收状态或文件发生变化|

常规交付包含 PPTX、briefing.md、column_air.json、sky_frame.json、plume_links.json、flight_changes.csv、plume_brief.md、plume_return.py 和 result.json。白名单限制下仅公开许可文件，复核时保留工作区和原始清单。开放合同时提供实际渲染的 proof.pdf 与 previews/ 逐页 PNG。缺投影工具仅提示，必交 PDF 缺失仍拦截。

[证据与讲稿规范](references/column_budget.md) · [版面与交付复验](references/sky_projection.md) · [MIT 许可](LICENSE.txt)
