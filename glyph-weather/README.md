# glyph-weather

科研图标签编辑与核验工具。可编辑的 SVG 走 XML 文字替换，位图可接平台原生编辑器，也能在明确无生图工具时对小块纯色背景使用 Pillow。工具会把“文件与结构已通过”和“实际读过文字”分别记录。

## 安装与快速体验

使用 Python 3.10 或更高版本。仅编辑 UTF-8 SVG 可使用标准库。推荐在现有隔离环境中按需安装位图和导出依赖。

```sh
python3 -B -m pip install Pillow PyMuPDF
python3 -B checks/fault_probes.py
python3 -B examples/minimal-demo/run_demo.py
python3 -B -m unittest discover -s tests -v
```

六项故障探针使用离线合成图检验回贴、整图翻译、结构、画幅、符号和补值，不代表官方分数。

CairoSVG、resvg-py 和系统命令 rsvg-convert 可充当后备渲染器。resvg-py 只接 PNG 导出。缺 Pillow 时仍能审计支持的非交错 PNG，JPEG 与本地改字需要 Pillow。中文字体需由操作系统或字体配置提供，包内不携带字库。

## 三个互相独立的目录

|目录|放入或查看的文件|
|---|---|
|`/input`|只读的 case.json、原图、可选 task.md、terms.json、CSV、Markdown 对照表、environment/resources.yaml|
|`/app/work`|inspect_report.json、ink.json、budget.json、编辑要求、候选图、实读记录、切片、合同未许可公开的回执|
|`/app/output`|仅保留当前合同允许的成品与附件，建议为每个任务分配独立的空目录|

```sh
python3 -B scripts/label_budget.py inspect --input /input --work /app/work --output /app/output
python3 -B scripts/reading_gate.py --auto --input /input --work /app/work --output /app/output
```

1. 查探测报告的 recommended_channel、语言与每个 label_tasks。多张原图用 case 的 image 区分。术语表常用表头为 source,target 或 原文,译文。
2. V、P 由第二行直接执行。G 使用平台实际提供的图像编辑工具，把原图和 edit_request.txt 一并提交，把唯一候选保存为合同指定的 PNG 或工作区的 candidate.png、candidate.jpg 后执行第二行。脚本不调用远程服务。D 记录不能继续的原因。
3. 能看图时先看原始分辨率与 3× 切片，按 [FORMAT.md](FORMAT.md) 写实读证据，再次执行第二行。无视觉环境可显式使用 `--text-only`。回执中 visual_verified 为 false 时不应对外声称已逐字实读。
4. 核对 labels_check.json。G 按下发清单、V 按 XML 回读统计语义通过项。无像素读数的提示只进工作区 audit_report.json。

开放合同默认交付主图、`labels_check.json` 和 `result.json`。局部原生编辑会在原图副本上羽化回贴，全图翻译保留整图。核字时以交付图的切片为准。仅有 EDIT 能力时自动走纯文本核验。缺自定义字段可用 `python3 -B scripts/flight_io.py --finalize-values /app/work/values.json` 补齐。

## 命令速查

|命令|退出码 0|退出码 2|
|---|---|---|
|`python3 -B scripts/label_budget.py inspect`|已生成探测报告|原件、授权、术语或工具存在阻断项|
|`python3 -B scripts/reading_gate.py --auto`|G、V 已完成或 P 已交付待复核的 partial 草稿|缺候选、结构偏离、实读不符或缺交|
|`python3 -B scripts/reading_gate.py --audit-only old.png new.png --work /app/work/check`|结构通过，输出取样|结构异常或文件无效|
|`python3 -B scripts/flight_io.py`|已完成且清单与摘要一致|缺件、未完成或验真失败|

旧方案沿用 `python3 -B scripts/label_budget.py /app/work/ink.json /input /app/output`，随后用相同位置参数执行 `python3 -B scripts/reading_gate.py /app/work/ink.json /input /app/output`。人工核字的第一次暂停会保留切片。若环境仅支持文本，给交付命令加 `--text-only`。

[评审核查路线](REVIEWER_GUIDE.md) · [字段与合同示例](FORMAT.md) · [字体与科学符号](references/typography_and_symbols.md) · [MIT 许可](LICENSE.txt)
