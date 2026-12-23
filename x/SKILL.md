---
name: spectral-plot
description: 将科研观测表绘成分组比较、分布、时序或关联图，导出矢量稿、高分辨率预览和图注，并按原表验图。
---
# 从观测单位到印刷图

## 先选 SVG 路径
- 有 /input/layout.json，或 output_contract 指定 viewBox、根坐标、节点 ID 或禁用属性时，直接用 XML 写根坐标 SVG。
- 严格模式禁止用 Matplotlib 导出 SVG。所有图元用绝对坐标，无 clip-path、mask、transform 或 url(...) 引用。
- PyMuPDF 从这份 SVG 生成单页矢量 PDF，再由同页渲染 320 DPI PNG。验收会从 SVG 重渲染并逐像素对照两份成品。
- 无这些约束时，沿用 Matplotlib 出版绘图、Okabe-Ito 配色、填纹或点形和零基线。
- layout.json 示例 `{"viewBox":[0,0,960,600],"plot_area":{"left":120,"top":96,"right":900,"bottom":470},"y_domain":[0,30]}`。
- 画布可用字符串或四元数组。坐标以左上角为起点，x 向右，y 向下，量程可用 x_domain、y_domain 指定。
- 用 x_positions 指定各组中心，baseline_y 指定柱图零线，若与量程冲突须修订布局。
- 用 required_ids 声明精确标识或通配符。ids 可按 obs、se、legend 设模板、列表或键名映射，baseline 指定零线 ID。
- 类别图按组名标识，连续图按 id_column、obs_id、id 或原始行号定位每个点。误差口径始终以 whisker 和图注为准。
- 在包根可导入 `from scripts.trace_palette import svg_layout`，用 `svg_layout(source, case)` 确认路由，返回 None 时走常规模式。

## 读原件，定口径
- 在 /input 通读 case.json、task.md、变量字典和实际源表。
- 查可选 environment/resources.yaml，确认 Matplotlib、Pillow、PyMuPDF 和字体。
- 确定独立观测单位、分组含义、单位和输出文件名。
- CSV 与 SQLite 同源时只选一份，严禁叠加样本。
- 编号保留前导零。检查重复测量和缺测码后再画。
- 案例规定优先；不得把未检出按零值绘制。
- 自动模式从 case.json、task.md 和实际列值推导 ink.json，原件始终只读。
- 自动识别依赖唯一源表和明确的变量角色；多表歧义时在 /app/work 写显式方案。

## 最小配置
- 示例 {"dataset":"pm.csv","abscissa":"site","ordinate":"PM2.5","xunit":"ID","yunit":"ug/m3","view":"compare","whisker":"SEM"}
- dataset 相对输入根目录，支持 CSV、TSV 和 SQLite，库表另填 db_table。
- 文本接受 UTF-8、UTF-16 及 BOM。库表只读，检测到 WAL 时换用已合并日志的一致副本。
- compare 用分组均值柱，零线固定在 y=0，负值向下。
- 每组至少两点，whisker 用 SD（样本标准差）或 SEM（SD/√N）。
- spread 用箱线图展示中位数、四分位和 1.5 倍四分位距范围内的须。
- trend 用有序数值横轴连点，每层每时刻一条有效观测。
- relation 用散点保留配对关系，严禁任意连线。
- 后三类省略 whisker。连续横轴可用 layer 指定分层列。
- 禁用饼图比较无序类别，禁止按编码大小暗示趋势。
- Okabe-Ito 配色辅以填纹或点形，超过七组先按研究问题拆图。
- 用 missing_codes 指定缺测码，数值等价匹配，前导零编码按原串识别。
- 缺少轴值或组别的记录列入 omitted_rows，数据首行计 1。
- 补齐单位和图注中的专业名称，不凭视觉差异标星。

## 运行与验收
- 从本包根目录选自动或显式命令之一，出图后按顺序运行两条验收命令。
```sh
python3 -B scripts/trace_palette.py --auto
python3 -B scripts/trace_palette.py /app/work/ink.json /input /app/output
python3 -B scripts/print_probe.py /app/work/ink.json /input /app/output
python3 -B scripts/flight_io.py /input /app/output
```
- 自动模式交付 chart.svg、chart.pdf、chart.png 及双语 caption.txt，原合同指定文件名优先。
- 旧接口默认交付可编辑 profile.svg、矢量 profile.pdf、profile.png、双语 legend.txt 和 result.json。
- 自动入口可用 --input、--work、--output 分别覆盖原件、工作区和交付目录。
- 主脚本可导入 infer_plan(case, task, inbox) 和 publish(recipe, source, dest)，后者返回进程码。
- 包根用 `from scripts import trace_palette, flight_io`，纯函数 trace_palette.coordinates(rows, spec) 汇总绘图点，flight_io.resolve_output_targets(case, out, defaults) 解析交付名。
- 图检脚本可导入 scrutinize(recipe, source, dest)，路径参数均用 pathlib.Path。
- 若合同有 allowed_files，补充证据只留工作区。验收须同时保留原始方案和相应工作目录。
- 用 svg、pdf、png、caption 指定文件名，用 bind 将契约键映射至已有结果字段。
- 无绘图依赖仍用标准库交付分组统计和中英图注，明确未出的图件。
- 核对 all_present 与 delivery_audit。改版失败时检查是否已恢复上次核验文件。
- 主程序先写 partial，在 64 轮或 900 秒内预留时间独立核对每组 N、均值、误差棒与 SVG 坐标。
- 核对 320 DPI PNG，放大查看上下标、负号、对比度和标签裁切。
- 审阅 PDF 实际字形框、页面边界、叠印和边墨，多组长标签应分面或按字典缩写。
- 分组读数全相同时误差为零，禁止为显眼而放大误差棒。
- 将轴单位、实际误差定义、样本量逐一与图注对照。
- 未填的必需字段、缺字或出图失败保留 partial，据实说明缺项。
- 复跑自测用 `python3 -B -m unittest discover -s tests`。
