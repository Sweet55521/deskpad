---
name: glyph-weather
description: 按任务和术语表校改气象科研图中的标签、站点、阈值和公式，支持原生位图编辑、清底板精排、SVG 节点修改与逐项核验。
---
# 气象科研图标签校改

原件只读。全流程最多 32 次请求、630 秒，含最多两轮定向返修。
严禁在纯文本容器内编造“已肉眼查看 PNG 检查重叠/效果”等假视觉操作。
EDIT 表示可编辑，VISION 表示可读图。以当前实际挂载的工具为准，缺少资源文件不能作为跳过看图的理由。

## 1. 只读盘点，核定文字和版面
```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/label_budget.py" inspect --input /input --work /app/work --output /app/output
```
- 先通读 /input/task.md、/input/case.json，核实原图、词表、font_rules.json 和禁改项。
- 盘点只写 /app/work。inspect_report.json 的 task_excerpt 仅为摘要，完整授权以任务原文为准。
- 查 figure_size、wide_banner、scenario_hint、target_language、output_contract 和脱敏的 resources。
- 即使输入为空，盘点也返回 0。needs_manual_plan 为 true 时按 uncertainty 查明缺项。
- **没有 terms.json 时必须从任务逐条整理 /app/work/ink.json。** 有词表时也要核对同词位置和缺席项。
- 参考 ink.starter.json 的预填内容。模板中的空字符串不能直接交付，已有精修稿时不要覆盖。
- 方案示例为 `{"image":"original.png","target_language":"keep","labels":[{"id":"a","panel_anchor":"左图上风向箭头","source_text":"Aersol","target_text":"Aerosol","keep_others":true,"box":[30,14,240,46]}]}`。
- box 为原图像素坐标 [左,上,右,下]，不含右下边。使用互不相交的小框，避免切入邻近曲线。
- 同词多处时指定 panel_anchor 和 keep_others，限定面板、箭头方向或框号。能给像素框时优先给框。
- 删除项写 delete 为 true、target_text 为空串，须有原任务明确授权。删除后补底，不能留浅色残影。
- 确认原图未出现的词条写 not_in_figure 为 true。只计入核对清单，禁止补画或加入替换指令。
- 语言锁为 keep、en、zh 或 both。中文提问本身不授权翻译英文图。双语用 bilingual_order 指定 zh-en 或 en-zh。
- 标签 id 唯一。严守站号、数值、负号、限定语、不等号和单位大小写，逐项对照术语表和原文。

按核定方案刷新排版预算和编辑清单。变更措辞或区域后重新编译。
```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/label_budget.py" compile --input /input --work /app/work --output /app/output --plan /app/work/ink.json
```
- 可用 inspect 的 --plan 参数预查精修稿。compile 生成 budget.json 和 edit_request.txt，不签收图件。
- 复查 pre_budget 的 atomic_wrapped_text。数值与单位、(n = 6)、p < 0.05 和化学式不可拆行。
- latex_to_unicode_hints 提供 CO_2→CO₂、\mu→µ、cm^{-2}→cm⁻² 的排版提示，按原任务决定是否采纳。
- layout_tier 区分常规、折行和双语引线，单语密集流程图不额外加引线。

## 2. 选择一种改图方式
- G 为位图主通道。上下文挂载原生图像工具时，按 agent_tool_override_hint 覆盖过期的本地工具声明。
- 把干净原图和 edit_request.txt 一次交给工具，全画幅返回，保存为 /app/work/candidate.png。
- 锁定语言和逐项文本，非目标图形、箭头、曲线、配色和其他同词位置保持原样，禁止凭空添加标签。
- 英文纠错只改指定词，词表全译逐项处理。长标题按预算分行，公式逐字符核对上下标和单位。
- G+P 适合小号公式或中文难字。让编辑器只在授权框擦字补底，保留整张画幅，保存 /app/work/clean.png。
- 用清底板时将下方 --candidate 及其路径换成 `--clean /app/work/clean.png`，脚本在原图副本内逐框排字。
- P 用于无原生编辑器且边框底色均匀的情况。方案声明 channel 为 P，提交时省略 --candidate 及其路径。
- P 与 G+P 均需逐项给 box。按批准字体覆盖、有效墨迹、边界和至少 4.5:1 对比度核验，不靠自动缩放掩盖缺字。
- 含中文的目标用 NotoSansCJK*.ttc 时默认选简体中文 SC 字面 index=2。font_rules.json 显式指定的 font_index 优先。
- V 用于可编辑 SVG。以唯一 id、原词或面板定位 text/tspan，保留非目标字节，回读 XML 并按合同同源导出。
- V 省略 --candidate 及其路径。转曲、损坏或要求冲突时核实原件，D 记录 needs_review 和 uncertainty。

## 3. 审计并按合同签收
**有看图或视觉读取工具时，必须先预览、逐字实读，再签收。严禁不看图抄写目标词。**
先给下方命令末尾加 `--preview-only`，按交付像素生成切片和 zoom.json，只写工作区。实读完成后去掉该参数运行原命令。
```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/reading_gate.py" --input /input --work /app/work --output /app/output --plan /app/work/ink.json --candidate /app/work/candidate.png
```
- 兼容 --auto，优先读取工作区 ink.json，缺少方案才按 case.json、标签附件和术语表推导。
- 对齐白底 RGB 和原图尺寸。宽高比偏差超过 5%、明显换图、损坏或缺必交图须返修。
- 局部修订按最大通道差大于 12、至少 6 个像素聚簇，外扩 10 px，向内羽化 3 px。查 outside_changed_pixels。
- 词表全译或变化面积超过 45% 时保留整张候选。轻微重编码、通道与边缘波动只记 warnings。
- 按 /app/work/zoom.json 的 windows 逐项打开 /app/work/crops/ 中对应的 3× 原图、成图、绝对差对比条。
- 先从中间成图逐字抄录，再对照原图和差图检查上下标、单位、箭头旁同词及删除残影。模糊处不得猜填。
- 按 FORMAT.md 写 /app/work/readings.json。取本版 digest 和各标签的 zoom_sha256，记录 key、source 和 observed_text。
- 删除项须看清已擦净才写 erased=true，缺席词不编造读数。返修前移走旧记录，不复用上版切片或摘要。
- 发现错字、上下标模糊或删除残影，立即只重修问题区域一轮，或由模型清底后用 --clean 和 Pillow 精排。
- 中文可用获准的 NotoSansCJK*.ttc 简体字面 index=2。重跑预览、实读并更新记录，再运行 reading_gate.py 签收。
- 必要时再定向返修一轮。两轮后仍读不清或不符，记录具体标签与疑点，不得改走 text_only 冒充通过。
- 仅无看图工具时自动走 text_only。Tesseract 确认全部读数才可升级视觉证据，否则 visual_verified=false。
- UNVERIFIABLE_BITMAP_OCR 只写工作区 audit_report.json 的 [WARN]，不影响语义通过或退出码。
- 只忽略普通空格、制表符和换行。严格区分 µ/μ、−/-、′/'、×/x、℃/°C、全半角标点、mW/MW 和 CO₂/CO2。
- 核对 labels_check.json 的 label_id、source_text、expected_text、actual_text 和 verification_basis。
- actual_text 取核定下发、实际排字、XML 回读或真实实读值。删除和缺席项为空串，缺席项保留原词表目标。
- 核对相符标 passed。全部通过时 all_verified=true，verified_count 等于 total_labels，合同齐全即 completed、退出 0。
- 按合同精确路径交付，默认仅一张成图、labels_check.json 和 result.json。其他语言草稿、清底板和切片留在工作区。
- 白名单不允许回执时查 /app/work/result.json，核实 sources、artifacts、change_record 与 uncertainty。
- 单项失败时只修该处，重新核对语言、对象、阈值和符号。合同硬性要求真实读图时仍须提供有效证据。
