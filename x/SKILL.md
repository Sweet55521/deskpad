---
name: isobar-series
description: 为系列科研 SVG 统一五类图元的颜色与字号，按词表修订术语，核对复用符号、连接方向、裁切和重叠。
---
# 系列图统一清单

## 一步统一并验收
- 在包目录运行首行即可统一并核验。后两行按需独立复查成稿与交付清单。
```sh
python3 -B scripts/vector_dye.py --auto --input /input --work /app/work --output /app/output
python3 -B scripts/motif_guard.py --auto --input /input --work /app/work --output /app/output
python3 -B scripts/flight_io.py /input /app/output --work /app/work
```
- 自动发现可见 SVG 和可选 terms.csv、style.json，跳过仅含定义的图标库。可从 case 中的 rules 覆盖颜色和尺寸。
- 按合同原名、同名文件和声明次序映射图稿。多图有指定对应关系时在 targets 填原图与交付名的映射。
- 只发布 allowed_files 许可的文件。未获许可的附件留在工作区，必交文件缺失时查看 uncertainty。
- allowed_files 未列 result.json 且 required_files 未要求时，回执只写 /app/work/result.json。
- 在包根用 `from scripts.motif_guard import normalize_palette, collision_issues`，纯函数签名为 `normalize_palette(palette)` 或 `collision_issues(boxes)`。
- 配色返回每个角色的色值与透明度。碰撞输入元素为标签类型、左上右下边界元组和标识，返回问题列表。
- 从 scripts.vector_dye 导入 `recolor(src, dst, cfg, glossary)`，从 scripts.flight_io 导入 `resolve_output_targets(case, out, defaults)`。

## 核对图稿
- 读 /input/case.json、task.md、素材、词表和可选 environment/resources.yaml。
- 把 output_contract 的字段、图名、数量和新增需求逐项登记，核对真实 case_id。
- 核实每幅图的对象、站号、变量、单位、关系方向和固定比例尺。
- /input 保持只读。方案和中间图放 /app/work，成稿放 /app/output。
- 将待处理的 SVG 与图标库分开，不能把素材文件计成独立交付图。
- 缺失新图须声明，禁止复制已有图改名或用空框凑数。

## 设定规则
- 在 /app/work/isobars.json 中按输入根目录列相对路径，保留子目录。
```json
{"panels":["ozone.svg","pm.svg"],"wanted":["lidar.svg"],"face":"Noto Sans CJK SC","sizes":{"title":22,"label":14}}
```
- panels 为已有系列图，wanted 列额外必交图，新增图完成后加入 panels 重跑。
- 默认查找 style.json 和 terms.csv，可用 style、terms 键指定相对路径。
- 方案覆盖同名样式项。palette 指定五角色色值，缺项沿用包内默认值。
- 色值可用 148 个 CSS 标准色名、RGB、RGBA 或带透明度的十六进制写法。
- 执行 `python3 -B scripts/pigment_math.py rebeccapurple` 检查单个色值与透明度。
- stroke 统一连线和既有描边的宽度，默认 2 个用户单位。字号和线宽必须为正数。
- 分开核算颜色透明度、填充或描边透明度、元素及上层分组透明度，避免重复相乘。
- 图元可用 data-role 明示角色。普通文字用 label，标题用 title 或 class 为 title。
- 普通实体用 node，连线用 edge，强调物用 accent。透明轮廓只改描边。
- 统一标题及标签字号，检查目标字体是否存在，正文数字和上下标须可读。
- 保留 defs 中 symbol、渐变和遮罩的原貌，严禁把多色仪器图标刷成单色。
- 已引用 marker 随对应连线调色，保留路径、方向和端点。异色共用箭头时需先核实定义。
- 图标用 use 引用现有符号，保留 href 和尺寸。外部资源应先在工作副本中核实并内联。
- terms.csv 首行写 from,to，每个原词仅一条映射，空词条直接报错。
- 词表和方案支持 UTF-8、带 BOM 的 UTF-16 与 GB18030，旧图需正确标注字符集。
- 词条按最长命中单遍替换，跨 tspan 保留结构，不对新词再次套用映射。

## 在包目录运行
- `python3 -B scripts/vector_dye.py` 先存 partial，再逐图输出并核验。
- `python3 -B scripts/motif_guard.py` 从磁盘重读，独立重推术语与对象关系。
- `python3 -B scripts/flight_io.py /input /app/output` 复核 all_present 和必交文件哈希。
- 两命令均可依次指定方案、输入、输出路径。退出 2 表示需继续核实。
- 逐层核对节点数量、原始几何、箭头两端、符号内部和样式优先级。
- 查看裁切与相交提示。边界估算支持平移、缩放、旋转及矩阵变换。
- 直线及常用曲线路径按控制点包围盒估算，弧线、复杂排字和外链需人工检查。
- 对照真实预览复查字宽、上下标、图层覆盖和裁边，保留有意嵌套的标注。
- 优先使用 resvg-py 与 Pillow，缺库改用 PyMuPDF。放大图位于方案旁 vector-review/。
- 查 panels 各项的 render、effective_opacity 和 markers。无渲染器时明确记录仅几何复核。
- 失败时核对 restored_source 或 delivery_audit.restored，回退稿不得当作已完成的改稿。
- 只在授权范围内调整工作副本，保留原图与调整依据，重新运行两步。
- 核实 result.json 中 panels 的图名、词频、哈希以及 pending 的缺图列表。
- bind 可将合同键指向 panels、palette、face、sizes 或 pending。缺项不得签收。
- 64 轮或 900 秒内先交已验图，未决原因列入 uncertainty。
- 自测用 `python3 -B -m unittest discover -s tests -v`。
