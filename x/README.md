# cirrus-revise

适用于按审阅意见局部修订科研演示稿，或用已有版式制作短汇报。输入按原播放页码定位，输出保留可编辑文字、表格和原生图表。工具只根据指定来源执行修订，数据真伪、措辞强度和发言节奏由作者复核。

## 安装与试跑

建议使用 Python 3.10 及以上版本。局部 XML 修补和签名比对只需标准库。换图用 Pillow，独立重开和生成测试样稿用 python-pptx。完整示例与测试可在已有环境直接运行。

```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B -m pip install python-pptx Pillow PyMuPDF
python3 -B "$S/examples/minimal-demo/run_demo.py"
python3 -B -m unittest discover -s "$S/tests" -v
```

在包根运行 `python3 -B checks/fault_probes.py`。离线合成护栏探针核对动态域误改、跨页跳转悬空、未授权页温度篡改和工作簿回退，另查缺件探底及开放合同缺键、补值与重跑。结果不代表官方分数。

如需导出或核对视觉版式，另安装 LibreOffice，让 PATH 可找到 soffice 或 libreoffice，并安装稿件需要的字体。检测到 PyMuPDF 后会核验文字块和灰度渲染。开放合同时交付 proof.pdf 与 previews/slide-001.png 起的逐页图。缺少导出器时记录 xml-only 和 warnings，合同要求 PDF 时仍须补齐。

## 目录和输入

- `/input/` 放只读的 case.json、原 PPTX 或 POTX、可选 task.md、revision_plan.json 和替换图片。case.json 至少提供 case_id。输出字段、必交路径和白名单写入 output_contract。
- `/app/work/` 保存核定后的 suture.json、预览与未获准发布的记录。清单编辑模式下默认采用清单所在目录作为工作区，清单放在输入目录时使用交付目录旁的 work。
- `/app/output/` 按合同输出，默认成稿名 talk.pptx。三处目录应相互独立。只允许 presentation.pptx 时，result.json 和辅助材料全部留在工作区。
- 参考 [示例清单](examples/minimal-demo/revision_plan.json) 与 [OOXML 规则](references/ooxml_revision_rules.md)。本地试跑可用 --input、--work、--output 改路径。

## 快速上手

本地在包根执行。容器按挂载路径解析入口。

```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/slide_suture.py" digest --input /input --work /app/work
```

按 /input/task.md 和 /input/case.json 审阅工作区 digest.md 和 plan.starter.json。补齐来源与目标，另存为 /app/work/suture.json 后构建。

```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/slide_suture.py" edit /app/work/suture.json /input /app/output
python3 -B "$S/scripts/slide_suture.py" verify /app/work/suture.json /input /app/output
```

若回执的 output_contract_check.needs_agent_mapping 仍有缺项，按来源计算对应顶层字段，写入 /app/work/contract_values.json。用下面第一条命令补值，无缺项则只执行验收命令。补值后再次独立复核，实际内容或版式错误仍须修订清单后重建。

```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/flight_io.py" --finalize-values /app/work/contract_values.json --input /input --work /app/work --output /app/output
python3 -B "$S/scripts/flight_io.py" /input /app/output --work /app/work
```

| 入口 | 用途与参数 |
| --- | --- |
| inspect | 传一个稿件，按原页输出 JSON 行。用 page、layout、shapes 中的 id、placeholder 和 chart 定位 |
| edit / build | 可互换。自动模式解析工单，显式模式依次传清单、输入、交付目录。route 决定 revise 或 compose |
| verify | 传相同清单、输入、交付目录，重开并核对摘要和回执。传两份 PPTX 与 --changed 原页列表时只做锁定检查 |
| replace / chart | 工作副本专用，依次传源、目标、原页、形状 ID，再传旧文和新文，或系列号、点号、值 |
| delete / reorder | 工作副本专用，传源、目标、原页号列表。delete 删除列出的页，reorder 必须列全现有页 |
| strip-autofit | 工作副本专用，传源、目标、原页号，清理目标页伸缩与空槽 |
| flight_io.py | 传输入和交付目录，必要时加 --work，核实必需字段、交付文件与来源摘要 |

工作副本命令要求目标路径尚不存在。正式交付走 edit 和 verify。退出码 0 表示当前命令成功，2 表示参数错误、核验失败或未完成。失败时先查标准错误和 result.json 的 uncertainty、delivery_audit。outcome 为 unchanged_verified 表示显式空改动或等价文字改动经核验后整包一致，status 仍应为 completed。

## 排查

在 edits 中用 `{"page":1,"notes":"核查晴空筛选时段"}` 新建或更新讲稿。模板填稿可将 notes 和 slots 写在同一个页面对象。对同一原生图表可按清单顺序修改多个点，按各系列各点最后一次声明核对 XML 与工作簿。

若定位不唯一，先查原稿的播放次序和形状 ID，再补 paragraph、old 或表格 cell。缺字或越界时核对机器上的字体和输入文字长度。删页失败先检查跨页链接和自定义放映。核验方法见 [评审指南](REVIEWER_GUIDE.md)。
