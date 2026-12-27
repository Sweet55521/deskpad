---
name: stratus-fit
description: 将旧学术演示稿或有文字层的论文 PDF 迁入指定 PPTX 模板，保留科学证据及原生图表，逐页复核来源、对比度和投影。
---
# 学术汇报换版

**交付前务必精修方案。** 先读任务说明、合同和原件，再把真实研究结论、定量证据、清洗与检验口径或逐处 PPT 修订指令写入 `/app/work/fit.json`。禁止直接交付自动盘点的草稿。

容器先查环境变量 `SKILL_DIR` 或挂载路径，最后查当前目录。以下三步在同一终端执行，本地可直接将 S 设为包根目录。

## 一、只读盘点，复制并精修方案
```sh
for S in "${SKILL_DIR:-/skills/stratus-fit}" /skills/weekly-skill /app/submission/stratus-fit /app/submission .
do
  [ -f "$S/scripts/layout_compass.py" ] && break
done
python3 -B "$S/scripts/layout_compass.py" digest --input /input --work /app/work
cp /app/work/fit.starter.json /app/work/fit.json
```
- 盘点只写 /app/work。查 digest.md 的原件和交付清单，逐页核对模板、原稿或论文。复制仅做一次。
- 在 fit.json 写明目标版式、冻结页和修订范围。涉及论文时补入连续摘录、定量证据、逐页结论与讲稿。
- `case.json` 与 `task.md` 可选。缺失时分别按空对象、空说明读取，记录在 warnings。标识按 case_id、id、task_id 取首个有效值，缺省时用输入目录相对路径和文件 SHA-256 生成稳定的 `auto-xxxxxxxx`。损坏、重复键或根节点不是对象的 case.json 退出 2。
- digest.md 提取 PDF 前 12 个物理页和每份 Markdown、TXT、TeX、CSV 前 256 KiB 的标题、图表注与定量片段。摘要只供选材，数值和上下文仍须查原件。
- 需要 python-pptx、Pillow 和 PyMuPDF 1.24.2 以上。实投另需 LibreOffice 和相应字体。

### 选择主来源
- 原件只读。查附件与可选 environment/resources.yaml，确认语言、页数、时间和禁改项。
- 用 canvas 指定 PPTX 或 POTX 模板，用 prior 指定原稿。未指定时核实 template、master、theme 等文件名线索，候选冲突须明确路径。
- 原稿与模板分开存放。仅整理同一份 PPTX 时只给 canvas，始终写到副本。
- 论文模式用 canvas、sounding 和 radiosonde。请勿把原稿与论文同时指定为主来源。
- **仅当题面明确要求“原样整册无损迁入新模板且不删改内容”时，才可保留 `slides: []`。** 先核实 canvas、prior 和原稿页数，再按原页序匹配封面与正文版式。
- 从 [配置草稿](sounding_plan.json) 复制论文示例，旧稿示例见 [来源细则](references/airmass_binding.md)。
- 按播放页序填写 cloud_log，pressure_level 从 1 起算。没有说明的页面保持原文并适配样式。
- 冻结页声明 advection 为 ice_core，保留科学文字、备注、内嵌媒体、图表部件及工作簿。
- 修订页用 crosswind，每个 wind_slots 项指定 sonde_idx、原始全文 core_sample 和修订文案 airmass。
- 仅改两端都能定位的文字占位符。缩短句子时保留站号、时段、数量、单位、负号和限定语。
- 普通迁移页按封面、纯分节、双栏和正文匹配目标版式。标题、副题、主内容和动态页码优先按目标槽位排布。复杂组合页保留对象间距和显式字号，先等比迁入再局部避让。全空白自定义版式使用避开装饰的安全区并记录提醒。
- 原生表格、备注和可编辑图表随页面迁移。严禁整页截图替换或手打丢失的数据。
- 保留页若原始图表样式与目标对比要求冲突，记录冲突并等待授权，禁止暗改原图。
- 对照输出的逐页原文、成稿文字与指纹。数字相同也需核对条件、分母及方向。

### 从已核定材料新建页面
- 模板与论文齐备而未给 radiosonde 时，按物理页原文短句生成逐页方案。核对工作区 pressure_levels.json 和摘录。
- PDF 断行或词内连字符经归一后吻合时写入 warnings。数字、符号、单位或条件变动须回到原文查证。
- 每个内容页填写 pressure_level、core_sample、airframe、heading、thermals 和可选 wind_note。
- 讲稿与正文中的科学数字、单位和图号均须能在该页连续摘录中复核，摘要与主体不得拼接。
- 封面用 cloudbase，正文、页脚或标题均不得泄漏 case_id。副标题交代研究对象。
- isopleth 呈现一至四个定量指标。front_pair、front_triad 分别容纳两栏与三栏对比。
- jet_stream 从左向右排列二至五个阶段，用原生箭头标明顺序。相关关系不得画成因果结论。
- radar_echo 用 beam_window 指定原论文可见页的裁剪框，坐标以点计，按 300 DPI 抽取真图。
- 也可在 radar_echo 或 sheets 页内填 `"image":"figures/radar.tiff"`，路径相对输入目录。radar_echo 的 image 与 beam_window 二选一。BMP、WEBP、TIFF、GIF 等取首帧无损转存 PNG，核对 image_source、image_sha256、嵌入字节和转存提醒。
- 宽图上置，其他比例自动保留左右阅读空间。深色模板给真图加浅色圆角托盘。
- soundings 使用原生三线表。isobars 第一行为表头，sea_level 与 ridge 指定基准和优选行。
- 优劣须按论文明确的方向和统计口径判定。禁止编造行值或让同一句话在标题、卡片、讲稿中反复出现。
- 复杂单位、跨页脚注、引文归属与文字层识别错误须逐处对照论文，不用字符匹配代替科学判断。
- 逐页文案用 sheets，每项可填 heading、text、speech 和 chart。没有原文摘录时只记录文案来源，不宣称论文复核。
- 原生柱图示例为 `{"chart":{"categories":["东站","西站"],"values":[-3,7],"unit":"ppb"}}`，兼容 add_chart 键。
- 多系列用 `series:[{"name":"晴天","values":[-3,7]}]` 替换 values。组名、数值、单位按原稿顺序核对。
- 论文模式用 airframe=chart 和同样的 chart 对象。逐站数值应与 core_sample 对应。不得从柱高估数。
- 负值柱图将分类轴标签设为 LOW。复查嵌入式工作簿和图表缓存，排除系列错配。

## 二、按精修方案构建
```sh
python3 -B "$S/scripts/layout_compass.py" build /app/work/fit.json /input /app/work /app/output
```
- 先用水平和垂直区间判断装饰碰撞，仅移开相交对象及关联卡片。角标不得造成整页正文误缩。
- 校验 4:3 与 16:9 互换时的等比缩放。按裁切后的图片可见范围计算，比例误差不超过 2%。
- 空白和提示性占位符须清走，动态页码域保留。母版、版式、主题的 XML 和 .rels 对照原始 SHA-256。
- 全稿检查 normAutofit 和 spAutoFit。与原模板字节一致的锁区自带标记写入 warnings，strict_autofit=true 时仍按硬性要求核查。
- 深浅卡片、组内文字及透明表格逐格核对底色，按 WCAG 检查至少 4.5:1 的对比度。
- 普通旧稿封面标题 36–54 pt、副题 18–24 pt，正文页标题 28–36 pt，正文从 18 pt 起。仅在预计折行超高时逐步缩字。少行表按列宽和折行确定行高，去除主题条纹，逐格固化底色。非冻结图表独立处理轴标、标题、图例和网格线。
- 渐变、图片与图案背景在 luma_range 保留亮度区间，按主题引用及版式颜色映射选代表色。另查实际投影，特别是跨越亮带或图像纹理的文字。
- 以 180 DPI 实测 RGB 对比度。静态页眉、横幅、水印仅在与全部可编辑框零交集时可归入 inherited_render_warnings。局部相交仍按缺陷处理。
- 最多两轮定向试调，按对象或表元调整底衬、字色、位置和字号，缩字不低于 14 pt。每个目标页缺陷必须减少，其余页 pixels_sha256 必须完全相同。试渲染中断、无改善或出现新缺陷即回滚。查看 repair_rounds 与 zero_regression，未实投时量测为 null。

## 三、独立复核
```sh
python3 -B "$S/scripts/frame_bailiff.py" --sonde-return --input /input --work /app/work --output /app/output
```
- 终验从磁盘读取 /app/work/fit.json，先比对方案摘要，再逐页核对来源与交付件。
- 查工作区 projection.pdf 和 screen-页号.png，查看裁切、缺字、颜色、箭头、图例与行间遮挡。
- 若开放合同仍有 needs_agent_mapping，按证据复算后用 --finalize-values 补齐并复核。
- 查 stratus_profile.json 中的逐页证据，cloud_layers.csv 中的量测，windward_review.md 中的差异说明。
- 默认交付整套材料。仅在 allowed_files 非空时公开指定文件，其余证据及未获准的 result.json 留在工作区。
- 开放合同下实投成功后核查 proof.pdf 和 previews/slide-001.png 起的逐页图。无渲染器且无必交预览时，结构与证据通过可签收。
- speaker_notes.md 按实际备注逐页导出，原稿缺讲稿时明确标记。evidence_map.json 保留逐页来源、对象及字节指纹。
- reproduce.py 固化方案和输入摘要，复跑时使用新的工作与输出目录。按相同渲染器和字体复跑，脚本校验来源、回执和成稿 SHA-256。
- soffice 单次默认 90 秒，可用 SOFFICE_TIMEOUT 调整。常规版式提醒和可选预览缺失只记 warnings[]，其余核验通过时保持 completed、退出 0。
- 核查 result.json 中的 sources、change_record、artifacts、uncertainty 与 contract_valid，未经授权不得改动冻结页。
- status 只有在 completed 且 uncertainty 为空、合同核验通过时才能同时给出 contract_valid=true。未解决的实投缺陷阻断签收。
- 版式取舍见 [投影核查](references/radiance_limits.md)。
