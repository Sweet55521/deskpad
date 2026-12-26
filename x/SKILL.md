---
name: stratus-fit
description: 将旧学术演示稿或有文字层的论文 PDF 迁入指定 PPTX 模板，保留科学证据及原生图表，逐页复核来源、对比度和投影。
---
# 学术汇报换版

先核对原文、演讲对象与目标模板。内容声明和修订范围确定后，再做页面适配与独立复查。

## 只读探底与方案核定
容器中可从 /app 运行，本地从本包根目录执行。
```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/layout_compass.py" digest --input /input --work /app/work
```
- 阅读 /app/work/digest.md 和 plan.starter.json，对照 /input/task.md 与 /input/case.json 核实材料及交付合同。
- 探底即使缺件也返回 0。逐条处理摘要中的缺口，核定后将草稿另存为 /app/work/fit.json。

## 第一步　清点来源并定路线
- 原件只读。查附件与可选 environment/resources.yaml，确认语言、页数、时间和禁改项。
- 使用 Python 3.10+、python-pptx、PyMuPDF 与 LibreOffice。确保命令行能找到 soffice。
- 预算为 64 轮 / 900 秒。前 8 轮或 120 秒落实模板、旧稿或论文、必交件和授权范围。
- 第 9–32 轮完成逐页摘录、定量核对和首稿，累计不超过 480 秒。
- 第 33–52 轮核对投影与异常，累计不超过 750 秒。最后留 12 轮、150 秒给独立复验。
- 用 canvas 指定 PPTX 或 POTX 模板，用 prior 指定原稿。未指定时核实 template、master、theme 等文件名线索，候选冲突须明确路径。
- 原稿与模板分开存放。仅整理同一份 PPTX 时只给 canvas，始终写到副本。
- 论文模式用 canvas、sounding 和 radiosonde。请勿把原稿与论文同时指定为主来源。
- 旧稿最小方案可写 `{"canvas":"template.pptx","prior":"source.pptx"}`。文件名相对输入根目录。
- 从 [配置草稿](sounding_plan.json) 复制论文示例，旧稿示例见 [来源细则](references/airmass_binding.md)。

## 第二步　保留旧稿或定向修订
- 按播放页序填写 cloud_log，pressure_level 从 1 起算。没有说明的页面保持原文并适配样式。
- 冻结页声明 advection 为 ice_core，保留科学文字、备注、内嵌媒体、图表部件及工作簿。
- 修订页用 crosswind，每个 wind_slots 项指定 sonde_idx、原始全文 core_sample 和修订文案 airmass。
- 仅改两端都能定位的文字占位符。缩短句子时保留站号、时段、数量、单位、负号和限定语。
- 显式定位的占位符使用目标版式坐标。其余对象在解除旧版式关系前固化继承尺寸。
- 原生表格、备注和可编辑图表随页面迁移。严禁整页截图替换或手打丢失的数据。
- 保留页若原始图表样式与目标对比要求冲突，记录冲突并等待授权，禁止暗改原图。
- 对照输出的逐页原文、成稿文字与指纹。数字相同也需核对条件、分母及方向。

## 第三步　把论文证据编排到模板
- 先读取论文各物理页的文字。初次缺 radiosonde 时可从工作区 pressure_levels.json 取连续摘录。
- 每个内容页填写 pressure_level、core_sample、airframe、heading、thermals 和可选 wind_note。
- 讲稿与正文中的科学数字、单位和图号均须能在该页连续摘录中复核，摘要与主体不得拼接。
- 封面用 cloudbase，正文、页脚或标题均不得泄漏 case_id。副标题交代研究对象。
- isopleth 呈现一至四个定量指标。front_pair、front_triad 分别容纳两栏与三栏对比。
- jet_stream 从左向右排列二至五个阶段，用原生箭头标明顺序。相关关系不得画成因果结论。
- radar_echo 用 beam_window 指定原论文可见页的裁剪框，坐标以点计，按 300 DPI 抽取真图。
- 宽图上置，其他比例自动保留左右阅读空间。深色模板给真图加浅色圆角托盘。
- soundings 使用原生三线表。isobars 第一行为表头，sea_level 与 ridge 指定基准和优选行。
- 优劣须按论文明确的方向和统计口径判定。禁止编造行值或让同一句话在标题、卡片、讲稿中反复出现。
- 复杂单位、跨页脚注、引文归属与文字层识别错误须逐处对照论文，不用字符匹配代替科学判断。

## 按核定方案构建并独立复核
```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/layout_compass.py" /app/work/fit.json /input /app/work /app/output
python3 -B "$S/scripts/frame_bailiff.py" --sonde-return --input /input --work /app/work --output /app/output
```

## 第四步　查版面与模板锁
- 先用水平和垂直区间判断装饰碰撞，仅移开相交对象及关联卡片。角标不得造成整页正文误缩。
- 校验 4:3 与 16:9 互换时的等比缩放。按裁切后的图片可见范围计算，比例误差不超过 2%。
- 空白和提示性占位符须清走，动态页码域保留。母版、版式、主题的 XML 和 .rels 对照原始 SHA-256。
- 全稿检查 normAutofit 和 spAutoFit。保护部件自带标记时先保留模板字节，再如实记录冲突。
- 深浅卡片、组内文字及透明表格逐格核对底色，按 WCAG 检查至少 4.5:1 的对比度。
- 实投页未溢框时不调整字号。只给明确溢框且字号可确定的框最多 4 次机会，每次 1 pt。
- 已填槽写实坐标。标题开启换行并垂直居中，仅在折行超出可用框高时按 14–28 pt 收敛。实投调整不低于 14 pt。
- 无法改善或试渲染失败时保留换版后的字节，按授权范围精简文字。
- 查工作区 projection.pdf 和 screen-页号.png，查看裁切、缺字、颜色、箭头、图例与行间遮挡。
- [版式规范](references/radiance_limits.md) 解释二维避让、透射背景与字号边界。

## 第五步　独立验真与交付
- frame_bailiff.py 重读源稿或论文，计算母版与对象指纹，重新渲染并核对页数和可见文字。
- 若使用其他方案路径，给复核命令加 `--drift-plan /app/work/另一份方案.json`。
- 查 stratus_profile.json 中的逐页证据，cloud_layers.csv 中的量测，windward_review.md 中的差异说明。
- drift_reflight.py 复跑到新的工作区和输出区，避免以过往产物覆盖本次证据。
- 构建或复核返回 2 时查 uncertainty，区分输入错误、复核异常与待补项。
- [故障排查](references/return_beam.md) 列出复跑和验真命令。

|故障|保留的证据与处理|
|---|---|
|缺 python-pptx|保留标准库读出的文字、数值和部件指纹，补依赖再迁移|
|论文加密或无可抽取文字|提供可读且经校正的来源，禁止杜撰摘录|
|缺 soffice 或 PyMuPDF|查 warnings 并注明未实投。合同要求 PDF 而缺件时不能签收|
|字节漂移、数值丢失或渲染溢出|查逐页记录，恢复已通过的文件或精简获授权的框|

## 核实合同并补齐自定义值
- 读取 result.json 的 output_contract_check.needs_agent_mapping。仅对确有来源的缺项写 /app/work/contract_values.json。
- 内容为顶层 JSON 对象，保留合同规定的数字、文本、布尔、数组或对象类型。不得代填状态、来源或核验结论。
- 仅有待映射字段时执行 --finalize-values，随后重跑独立复核。无缺项则直接验收。实质错误须先修订方案并重建。

```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/flight_io.py" --finalize-values /app/work/contract_values.json --input /input --work /app/work --output /app/output
python3 -B "$S/scripts/flight_io.py" /input /app/output --work /app/work
```
- 核对 sources、change_record、artifacts 与 uncertainty。仅在 contract_valid 为真且 status 为 completed 时签收。
- 可在原交付目录复跑，重跑后重新核实本轮必交附件。
- 默认交付整套材料。仅在 allowed_files 非空时公开指定文件，其余证据及未获准的 result.json 留在工作区。
- 开放合同下实投成功后核查 proof.pdf 和 previews/slide-001.png 起的逐页图。无渲染器且无必交预览时，结构与证据通过可签收。
- required_files 指定成稿名时按原名交付。旧 sheets 文案与 bind 映射仍可用，文案模式不具备论文溯源证据。
