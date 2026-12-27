# 站点编排、继承和回填

## 规划一张新图

先把任务中的站点和风向整理成有序边。参照 station_transect.json 的 pressure_tracks。每个图名对应一条测线，stations 的键唯一且与源文标识一一对应，值是图上实际显示的文字。wind_links 中每对站点从左项指向右项，禁止缺端点和自环。图元顺序按站点声明顺序固定。横向 zonal、纵向 sounding、网格 synoptic_grid 共用样式策略。网格按 meridians 指定列数，缺省取站点数平方根向上取整。排版仅表达拓扑，不能当作真实经纬度地图或测距依据。

线从站框外沿出发，跨行连线尽量绕经框外通道。重复边、同向重叠线、复杂回路或密集网络需人工核对箭头可辨性。每图可编辑的文字、矩形、连线和复用符号分别保留。既有稿若出现未授权的元素增减或连线方向改变，复核器将拒绝。

## 素材表与归属

assets_map.json 可用站名映射、逐项数组或带 assets 的对象。引用外部 SVG 时路径相对输入目录，已有符号写成 #sensor。按资产表排除同目录素材，自动发现还排除独立图标目录和只有定义的文件。资产名难以判断时显式列 panels。

```json
{"West tower":"vane.svg","East tower":{"file":"meter.svg","count":1}}
```

```json
[{"station":"West tower","plate":"shore.svg","path":"vane.svg","size":18,"count":1}]
```

带有站点计数的素材表可以写成下列形式。

```json
{
  "assets": {"tube": {"file": "tube.svg"}},
  "required_counts": {"tube": {"series_a": 1, "series_b": 1}}
}
```

换成 `{"series_a":{"tube":1},"figures/series_b.svg":{"tube":1}}` 可按图盘点。只要求全批合计时写 `{"tube":2}`。计数必须为非负整数，声明零次也要核对。可匹配原始相对路径、交付相对路径、文件名及无后缀文件干名。同一合计数不能抵消分图的缺件和多件。

### 容器卡片与独立站标

先用 data-asset、id 或 class 确认原图对象，缺标识时按替换前的完整站名找最近分组。文字包络完全落在站框内，或通过 data-icon、icon_bindings 明确指定站框时，保留矩形，在安全留白处插入 `<use data-card="…">`。按变换后的坐标检查四周文字和已有图标，空间不足时报告“遮字”。

图标与文字分列时，原占位可为 rect、circle、ellipse、path、polygon 或同组多个纯占位图形。以本组坐标合并图标包络，原位写入 `<use href="#beacon-…" data-asset="tube">`。主标签、下层带变换的 5 mW 标注和外部风向线保留。不要将无关仪器与占位图形混入同一未标明归属的组。原稿已有 `id="tube"` 时依然保留组名，独立符号及内部引用按哈希前缀避让已有标识。独立复核从原稿重建绑定，逐图核对引用、尺寸、站点归属及计数。

## 风格继承

1. 完成 A、B 图并核对交接文件。非锁定交付在素材记录中保留 file 或原路径字段、站名、数量规则，还写入 inline_svg、viewBox、sha256 与 symbol_id。指纹按快照文本的 UTF-8 字节计算。含外部矢量、增补模式或合同要求词表时，有输入词表就随稿保留 terms.csv。受限交付到工作区取未获公开许可的附件。
2. 新目录只放 style.json、assets_map.json、terms.csv、series_c.svg 及 case.json。案例或方案写 `"inherit":true`。本地 tube.svg 可用时优先读取，缺源时核验快照指纹、内部引用及画幅后注入真正的 symbol。新图的 14 mg 仍以本批观测为准。
3. 继承时只核本批涉及的按图规则，旧 A、B 图的逐图次数不会强加给 C 图。全批合计仍按声明核对。当前绑定缺少可用矢量、快照指纹不符或缺少要求的实例时，保持 partial 并查 uncertainty。
4. 需要冻结已确认的两份文件时使用 front_lock。设为 true 会按字节复制 style.json 与 assets_map.json，也可给出两个文件名到历史 SHA-256 的映射。锁定时不改写素材表，未附快照的旧表必须携带原图标。

## 缺图闭环

自动探底从 task.md 提取明确要求新增、补绘的 SVG，略过已有图与“不要”“无需”“禁止”“do not”“never”等否定分句。对照 wanted、顶层 required_files、required_figures、required_outputs 和嵌套 output_contract.result_json 检查图件与回执字段。

既无原图也无可验证拓扑时，在 air_returns 中按图名写入 aspect、objects 和 legends，分别给宽高比例、目标对象 id 和应当读到的原文。脚本在工作区写 squall_call.json，记录任务说明、图名、返回路径、色板、字体、字号、比例与标注要求。需求单中的默认比例只供生图参考，明确指定时按相对误差 2% 复核。未收到真实回填时保留 partial，公开目录不出现冒充成品的占位图。

运行时把模型回填放在工作区 radar_returns 下，保留原相对目录。先找 SVG，再找同文件干名 PNG 或 JPEG。矢量稿需要匹配约定的对象和精确标签，再走同一条统一与独立核验路径。位图必须可解码并且有可见信息，按原生宽高嵌入 SVG。它缺少可拆分的文字和对象，须对照需求单逐项检查内容。外部模型的图件生成不在脚本中执行。

复跑脚本记录输入原件指纹和本次方案，工作区回填随冻结方案保留。重新生成放入全新目录，避免旧文件掩盖缺交。预览按两倍标称尺度绘制，优先 PyMuPDF，其次 CairoSVG、resvg-py、rsvg-convert。本机 PyMuPDF 若在小样中漏绘箭头或虚线，继续按原顺序尝试其余引擎。没有可用后备时保留预览并明确提示局限。只取得 geometry 时可核对 XML，不能声明已做像素比对。

## 交付前并排复看

至少两张预览已渲染时，按 synoptic_brief.md 指引打开工作区 `vector-review/contact_sheet.png`。每张图下方标有交付相对路径。先看同一站点跨图颜色和箭头方向，再逐图放大检查裁切、图标遮字、虚线端点与计量标注归属。拼图只用于复看，不加入公开目录或 allowed_files。
