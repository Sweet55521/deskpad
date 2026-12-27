# cirrus-revise

适用于按审阅意见局部修订科研演示稿，按模板重构，或从论文、图片和数据独立新建 16:9 汇报。输入按原播放页码定位，输出保留可编辑文字、表格和原生图表。工具只根据指定来源执行修订，数据真伪、措辞强度和发言节奏由作者复核。

## 安装与试跑

建议使用 Python 3.10 及以上版本。局部 XML 修补和签名比对只需标准库。换图用 Pillow，新建图表、三线表、独立重开和生成测试样稿用 python-pptx。PDF 盘点、提图与渲染检查用 PyMuPDF，XLSX 表头盘点用 openpyxl。

```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B -m pip install python-pptx Pillow PyMuPDF openpyxl
python3 -B "$S/examples/minimal-demo/run_demo.py"
python3 -B -m unittest discover -s "$S/tests" -v
```

在包根运行 `python3 -B checks/fault_probes.py`。离线合成护栏探针核对动态域误改、跨页跳转悬空、未授权页温度篡改和工作簿回退，另查缺件探底及开放合同缺键、补值与重跑。结果不代表官方分数。

如需导出或核对视觉版式，另安装 LibreOffice，让 PATH 可找到 soffice 或 libreoffice，并安装稿件需要的字体。检测到 PyMuPDF 后会核验文字块和灰度渲染。可用时会生成带页码的 overview.png、逐页预览和实际导出的 PDF。缺少导出器时记录 xml-only 和 warnings，合同要求 PDF 时仍须补齐。

## 目录和输入

- `/input/` 放只读的 case.json、task.md 和相关材料，包括 PDF、数据表、原稿或模板，可选 artifacts/slide-workorder.json 和 revision_plan.json。case.json 至少提供 case_id。输出字段、必交路径和白名单写入 output_contract。
- `/app/work/` 保存核定后的 suture.json、预览与未获准发布的记录。清单编辑模式下默认采用清单所在目录作为工作区，清单放在输入目录时使用交付目录旁的 work。
- `/app/output/` 按合同输出。未指定 file 时，公开契约的 editable_source 或 export_artifact，以及任务点名 presentation.pptx，均触发 presentation.pptx 与 presentation.pdf。其他旧任务默认 talk.pptx。三处目录应相互独立。只允许 presentation.pptx 时，result.json 和辅助材料全部留在工作区。
- 参考 [示例清单](examples/minimal-demo/revision_plan.json) 与 [OOXML 规则](references/ooxml_revision_rules.md)。本地试跑可用 --input、--work、--output 改路径。

## 快速上手

本地在包根执行。容器按挂载路径解析入口。

```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/slide_suture.py" digest --input /input --work /app/work
cp /app/work/suture.starter.json /app/work/suture.json
```

只读盘点写出 digest.md、shape_index.json、material_index.json 和起步草稿。按需提图与三种清单示例见 [操作指南](SKILL.md)。完整阅读 /input/task.md、/input/case.json、原稿和修订附件，按页号及对象编号把实际改动写入 suture.json。禁止直接提交草稿。

```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/slide_suture.py" build /app/work/suture.json /input /app/output
python3 -B "$S/scripts/part_witness.py" /app/work/suture.json /input /app/output
```

仅在开放合同的 output_contract_check.needs_agent_mapping 列出缺项时，将核实的顶层字段存为 JSON 对象，通过 --finalize-values 补入。其余情况无需额外命令。

按最终顺序核对 slide_plan.json 和 speaker_notes.md，先看 overview.png，再放大 PDF 复查。开放合同还交付 evidence_map.json 和 reproduce.py。前者包括原稿与成稿指纹、逐页对象、图表工作簿与 WCAG 4.5 对比度核查结果。后者通过 --skill-dir 指定技能根，--input 指向原始快照，--work 和 --output 指向独立重放目录。

| 入口 | 用途与参数 |
| --- | --- |
| extract | 提取论文位图和包内媒体至工作区 figures/。指定 --pdf、--page、--rect x y w h 和 --dpi 可裁取矢量子图 |
| inspect | 传一个稿件，按原页输出 JSON 行。用 page、layout、shapes 中的 id、placeholder 和 chart 定位 |
| edit / build | 可互换。自动模式解析工单，显式模式依次传清单、输入、交付目录。route 决定 revise 或 compose |
| verify | 传相同清单、输入、交付目录，重开并核对摘要和回执。传两份 PPTX 与 --changed 原页列表时只做锁定检查，追加页面用 --appended 指定数量 |
| replace / chart | 工作副本专用，依次传源、目标、原页、形状 ID，再传旧文和新文，或系列号、点号、值 |
| delete / reorder | 工作副本专用，传源、目标、原页号列表。delete 删除列出的页，reorder 必须列全现有页 |
| strip-autofit | 工作副本专用，传源、目标、原页号，清理目标页伸缩与空槽 |
| flight_io.py | 传输入和交付目录，必要时加 --work，核实必需字段、交付文件与来源摘要 |

工作副本命令要求目标路径尚不存在。正式交付走 edit 和 verify。退出码 0 表示当前命令成功。开放合同仅待补映射时会给出提示，仍需核对实际签收状态。参数错误、缺失必交文件或篡改会返回非零。失败时先查标准错误和 result.json 的 uncertainty、delivery_audit。outcome 为 unchanged_verified 表示显式空改动或等价文字改动经核验后整包一致，status 仍应为 completed。

## 排查

在 edits 中用 `{"page":1,"notes":"核查晴空筛选时段"}` 新建或更新讲稿。模板填稿可将 notes 和 slots 写在同一个页面对象。对同一原生图表可按清单顺序修改多个点，按各系列各点最后一次声明核对 XML 与工作簿。

若定位不唯一，先查原稿的播放次序和形状 ID，再补 paragraph、old 或表格 cell。缺字或越界时核对机器上的字体和输入文字长度。删页失败先检查跨页链接和自定义放映。核验方法见 [评审指南](REVIEWER_GUIDE.md)。
