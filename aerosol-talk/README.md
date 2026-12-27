# aerosol-talk

将论文中的可核实主张编排为可编辑的学术 PPTX。示例围绕晴空下的东西两区臭氧异常量展开。输入可以来自不同学科，支持中英文讲稿、原生图表、论文真图、外部模板和起始稿改编。

## 运行条件

使用 Python 3.9 或更高版本，以及与当前 Python 版本兼容的 python-pptx、Pillow 和 PyMuPDF。LibreOffice 可选，合同要求 PDF 时需有可用的导出器。工作簿读取和合同校验只使用 Python 标准库。预先准备依赖和展示字体后，全流程可离线执行。

|目录|内容|
|---|---|
|`/input`|只读的 case.json、task.md、论文、附图、数据、模板或起始稿|
|`/app/work`|盘点、草稿、精修方案、模板画像和预览工作文件|
|`/app/output`|合同允许公开的稿件、讲稿、复核记录和复跑器|

## 盘点、构建、独立复核

下列命令在同一 shell 运行。本地执行时从包根启动，将三个目录替换为本次任务的独立路径。多份原文并存时在 case 中明确 `paper`。所有材料名均相对输入根目录。

```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/claim_stage.py" digest --input /input --work /app/work --output /app/output
```

阅读原始任务、论文和 `digest.md`。在 `column_air.json` 中按物理页检查正文、题注和 `figure_candidates`。加密、扫描或损坏附件列入 warnings。`brief_constraints` 提供写作提示，结构化页数、时长和必交件单独核对。以 `talk.starter.json` 为起点，核实并改写为 `/app/work/talk.json`。已有精修稿时保留它。参照 [单页范例](SKILL.md) 或 [大气观测两页方案](plume_course.json)。

```sh
python3 -B "$S/scripts/claim_stage.py" build /app/work/talk.json /input /app/work /app/output
python3 -B "$S/scripts/talk_lens.py" /app/work/talk.json /input /app/work /app/output
python3 -B "$S/scripts/flight_io.py" /input /app/output --work /app/work
```

仅查原件和模板可用 `claim_stage.py transect --input /input --work /app/work`。自动流程用 `claim_stage.py --auto --input /input --work /app/work --output /app/output`，会重写工作区的 talk.json，宜用新目录。自动摘录仍需检查论文语义与适用范围。

## 阅读回执

从 `result.json` 核对 status、contract_valid、uncertainty、warnings、repair_plan、pacing_audit、storyline_audit 和 recalculation。`view=pdf` 表示已导出并检查 PDF。`view=wire` 表示仅有结构检查，逐页 PNG 顶部标注 WIREFRAME ONLY。公开目录受 allowed_files 限制时保存工作区，以便回读私有附件。

若只缺自定义合同字段，按原件复算，写入 JSON 对象后执行下列命令。补值前会复核来源、产物与已有签收记录。类型错误会拒绝写入。

```sh
python3 -B "$S/scripts/flight_io.py" --input /input --work /app/work --output /app/output --finalize-values /app/work/contract_values.json
```

盘点成功只表示已生成盘点清单。开放合同仅待人工映射时，build、--auto 或独立复核可退出 0 并提示缺键，回执仍为 partial。交付以 `status=completed`、`contract_valid=true` 且无回退为准。退出 2 时按错误和 uncertainty 修复后复核。

## 离线验收

在包根运行。演示临时生成论文和 PPTX 模板，完成两页 95 秒报告、磁盘核查与独立复跑。12 组对抗探针和 68 项单测覆盖科学证据、跨页计算、格式摄取、模板、图表、降级投影与原子签收。测试数据均为离线合成材料。

```powershell
python -B examples\minimal-demo\run_demo.py
python -B checks\fault_probes.py
python -B -m unittest discover -s tests -v
```

[证据与讲稿](references/column_budget.md) · [版面与投影](references/sky_projection.md) · [验收范围](SUBMISSION.md) · [MIT 许可](LICENSE.txt)
