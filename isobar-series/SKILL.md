---
name: isobar-series
description: 统一科研系列图的 SVG 样式和术语，复用观测站图标，按拓扑新建图件，锁定旧版样式，并核验模型回填与交付证据。
---
# 系列科研图统一与增补

## 先分清本次图件
1. 从 /input/case.json、task.md 核实图名、用途、数量、站号、单位与箭头方向。
2. 列出需统一的源图、只供引用的素材、明确要求新建的图和须交付的预览。
3. 原件只读，工作区用 /app/work，公开目录用 /app/output。每个任务单独建目录。
4. 查看 style.json、terms.csv、assets_map.json，必要时再读 environment/resources.yaml。
5. 多张相似图按文件名和图内站点双重对照。不得把符号库计作独立成图。

## 只读探底与核定
容器工作目录可在 /app。本地从包根目录运行，将三个数据目录换成本地独立路径。
```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/vector_dye.py" digest --input /input --work /app/work
```
- 读 /app/work/digest.md 与 plan.starter.json。空目录探底也返回 0，缺原稿或素材时按摘要补全。
- 对照 task.md 和 case.json 逐项确认方案。可从 station_transect.json 查阅新建拓扑的细节。
- 旧图最小方案为 `{"panels":["wind.svg"],"targets":{"wind.svg":"transport.svg"}}`，按合同更换图名。
- 核定术语、图件及方向后，将修订过的草稿另存为 /app/work/isobars.json。
- 也可用 --spec 指定方案文件并传入 --input、--output，显式清单优先，脚本不会自动扩展到同目录其他原图。

## 构建与独立复核
```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/vector_dye.py" /app/work/isobars.json /input /app/output
python3 -B "$S/scripts/motif_guard.py" /app/work/isobars.json /input /app/output
```
- 复核从原稿重算图元关系、文字与符号。退出 2 时按 uncertainty 区分图件缺陷、缺文件和缺合同字段。

## 选路线
### 已有图统一
- panels 只列可见主图，targets 记录每幅图对应的相对交付路径。自动发现存在歧义时显式列全。
- 识别图内 text、tspan、路径、图形、定义和符号引用。词表仅用于正文，保留符号内文字。
- 无角色标签时依原有字号层级区分标题和正文，明确的 data-role 优先。
- CSS 先按选择器和优先级展开，再移除旧样式块，避免旧规则覆盖新色板。
- 统一线宽和卡片圆角，只补首层画布底色。保留原文换行坐标、箭头端点和路径方向。
- style.json 可保留五个角色，或提供有序列表 `"palette":["#0072B2","#D55E00"]`。前两色依次供普通节点与强调节点使用，扩展角色另存于 extra_palette。
- 先按 identity_colors、class_colors、role_colors 核对站号和仪器身份，再按 color_remapping 或 color_map 查原有效色。其后看 data-role、data-slot 或 data-index。未指定色号时，相同 data-node、id 或类名在系列内稳定取色。
- 按 effect_colors 分开核对促进与抑制连线。两种效应需要不同颜色时，各用独立 marker。卡片描边与填色分离，connector_width 可单独调整连线宽度。
- 词表可用 variant,preferred、from,to 等表头，允许空白行和备注列。跨 tspan 按最长词单遍匹配。CO 不改写 CO₂、CO²⁺ 或 COD，PM 不改写 PM10 或 PM2.5 的前缀。
- 原始数据、气体下标、站点标识、坐标量纲和方向只按明确授权变更。

### 新建矢量图
- pressure_tracks 按目标图名登记站点、显示文字和有向连线。不能根据文件名推测观测拓扑。
- stations 用站点键映射标签，wind_links 的有序对依次表示起点和终点。
- airway 设 zonal 横排、sounding 纵排或 synoptic_grid 网格。meridians 指定网格列数。
- 生成的站框、文字、路径与 marker 均为独立可编辑 SVG 元素，仍走同一套样式和碰撞审查。
- assets_map.json 按站名、节点 id 或组内原始文字绑定符号，核对素材实际引用次数。
- 站框完整包住标签，或用 icon_bindings、data-icon 指定卡片时，在安全留白处插入带 data-card 的 use。无处安放时检查“遮字”诊断。
- 若站组由 data-asset、id、class 或原标签定位，图标旁另放文字，则仅将占位图形换成带 data-asset 的 use。保留主标签、嵌套子组中的观测值和外部连线。
- required_counts 可给全批总数，也可按“素材→图名”或“图名→素材”逐图列数。核对图名时可用输入路径、交付路径、文件名或文件干名。

### 增量继承
- A、B 图核定后，将导出的 style.json、assets_map.json 和 terms.csv 放进新输入目录，另放 C 图和 case.json。设 `"inherit":true`，只核本批涉及的逐图计数，原始计量值随新图保留。
- 非锁定交付会把外部矢量、viewBox、指纹与符号名写入素材表。优先取本地原文件，缺源时校验 inline_svg 后复用。当前绑定缺少可用矢量或实例数不符时保持 partial。
- front_lock 为 true 时必须同时提供已确认的 style.json 与 assets_map.json。
- 如有历史指纹，将 front_lock 写为两个文件名与 SHA-256 的映射。
- 锁定后禁止在任务规则中另改颜色或图标表。旧素材表若没有内嵌快照，须一并携带对应的原图标。
- 已确认的两份文件按原始字节复制，独立复验再次与输入比对。

### 缺图与回填
- 自动探底会把 task.md 中明确新增或补绘的 SVG 加入 wanted，略过否定指令和已有图。核对顶层 required_files、required_figures、required_outputs 和 output_contract.result_json 的回执要求。
- wanted 或合同要求的新图缺失时，查工作区 squall_call.json 与回执 pending。
- 核对需求单中的图名、比例、色板、字体、对象和必需标签，必要时在 air_returns 补全细节。
- 需平台新绘时传递需求单及授权素材。将模型实际输出放入工作区 radar_returns，按需求单保留相对路径。
- 优先提交可编辑 SVG。脚本会重查对象 id、必需标签、比例、样式和几何。
- 只有 PNG 或 JPEG 时使用同文件干名，脚本以 data URI 嵌入，须明示文字和对象不可独立编辑。
- 回填后重跑处理、复核和验真。模型尚未产出图件时保持 partial，不用旧图改名顶替。

## 成果与科学复核
- 查 isobar_index.json、isobar_watch.csv、front_lexicon.csv 和 synoptic_brief.md。
- 逐图复核站点、连线方向、术语次数、符号实例和有效透明度。可复用样式与素材关系随稿保存。
- 预览默认只留在工作区。至少两幅图已渲染时，交付前打开 `/app/work/vector-review/contact_sheet.png`，按图下路径并排核对遮挡、裁切、跨图同色、箭头可见性与文字归属。放大单图复看小数点、上下标和站标。拼图不进入公开目录。
- 缺可选渲染器或边距不足两个坐标单位时查 warnings，不降交付状态。实际越界与必交预览缺失须返修。
- 顺次尝试 PyMuPDF、CairoSVG、resvg-py 和 rsvg-convert，缺少渲染环境时明确区分几何检查与像素复核。
- rewind_isobars.py 冻结方案和原件指纹，可在新目录重放，避免覆盖既有成果。

## 故障降级
|现象|处置|
|---|---|
|未识别主图或图标多算|明确 panels 与素材表，核对原始文字、站点范围和实例数|
|缺必交图或回填不符|按需求单补齐必需对象和标签，以匹配比例重新出图|
|重叠、裁边、符号丢失|查看 uncertainty 与回退标识，检查输入和预览，禁止将回退稿当成完成稿|
|渲染器均不可用|只声明 XML 核验，缺少必交 PNG 时继续待补|
|旧样式或素材漂移|核对来源、指纹与文件名，请求明确的设计变更依据|

## 预算及资料
- 总预算 64 轮或 900 秒。前 10 轮核对合同与素材，约 30 轮完成改图和补图。
- 余下时间先跑独立核验，再检查预览与证据。至少留 5 轮处理缺图或回退。
- 规则见 references/front_style.md，增补、素材和故障复核见 references/radar_returns.md。

## 合同补值与交付
- 核对 result.json 的 sources、change_record、artifacts，查看 output_contract_check.needs_agent_mapping。
- 仅将经原图与图件清单核实的待填值写入 /app/work/contract_values.json，保留合同要求的类型。
- 没有待填项时仅运行最后一条检查命令。不可用补值替代缺图、错误箭头或裁边的修复。
```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/flight_io.py" /input /app/output --work /app/work --finalize-values /app/work/contract_values.json
python3 -B "$S/scripts/flight_io.py" /input /app/output --work /app/work
```
- 以 contract_valid 为真、无待填项且 status 为 completed 为交付条件。更改图件后重跑构建和复核。
- 非空 allowed_files 只公开许可项。未许可的回执和证据保留在工作区，必交缺项仍阻断。
- 仅合同明确要求 PNG 时公开相应预览。自定义交付名遵循文件声明与 targets 对照。
