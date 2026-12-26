---
name: cirrus-revise
description: 按原播放页码局部修订气象学术 PPTX，校正图文、表格、图表与讲稿，或按模板生成原生图表页。验证锁定部件与数据来源。
---
# 学术演示稿局部修订

**严禁直接拿未精修的 starter 交卷！必须完整阅读 `/input/task.md`、`/input/case.json` 与源数据/论文/原稿，将真实研究结论、定量证据、清洗/检验口径或逐处 PPT 修订指令写入 `/app/work/suture.json`！**

## 一、只读盘点，核定修订范围
```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/slide_suture.py" digest --input /input --work /app/work
```
- 先通读 /input/task.md 与 /app/work/digest.md，对照原件写出精修方案 /app/work/suture.json，确认内容完整后再运行 build。
- 盘点只写 /app/work，读取 digest.md 与 shape_index.json。
- 在 suture.json 逐处写明原页号、对象编号、原文与新文案或数据来源。任务要求改动时，空 edits 不能交付。
- 依据原稿和修订附件复算气温、通量与量纲，检查每条指令的定位范围和引用页。
- basis 指向相对输入目录的原稿。多份候选稿时明确点名，核实版本、站号、单位、观测时段和统计口径。
- 按 presentation.xml 的播放顺序确定原页号，计入隐藏页。先记录原页号，最后处理重排。
- shape 取 cNvPr 的 id。对照文本预览、版式、占位符索引和图片裁切，确认对象唯一。
- table 为页内表序，cells 中 cell 为行列坐标。chart_no 为页内图序，xlsx_no 对应包内工作簿。
- 逐系列查看 series_info 的名称、引用范围、点号和缓存值；表格和图表修改仍以 shape 定位。
- page、paragraph、cell、series、point 从 1 起。版式和占位符使用原编号。

### 核定修订内容
- 最小例 `{"basis":"air.pptx","edits":[{"page":1,"shape":2,"old":"8 K","new":"9 K"}]}`。
- revise 仅修改授权页，兼容 leaves[].at、patches 和 seek/put。同一对象有多处修改时按执行顺序列出。
- old 需唯一命中连续静态文字，允许跨 Run，不跨换行和动态页码域。多段文字用 paragraph 消歧。
- 数字型新文案按字符串写入，沿用原粗体、斜体、颜色和超链接。中文补东亚字体。
- 改表格附 `"cell":[1,2]`，合并格需先核实实际承载内容的单元格。
- 替图例 `{"page":1,"shape":7,"image":"station.png"}`。仅替换指定内嵌图，等比居中并移除旧裁切。
- 改图表例 `{"page":1,"shape":4,"series":1,"point":2,"value":-0.8}`。
- 每次同步更新 XML 数值缓存和内嵌工作簿，同一点以末次写入为准。保护公式、外链和非数值单元格。
- 论文引文在改动项、模板槽位或 quotes 列表中写 `{"source":"paper.pdf","source_page":2,"quote":"Aerosol flux 2.5"}`。
- 只折叠断行、排版空白和字母间断词，差异写 warnings。核对 evidence_map.json 的页码与来源摘要，缺引文或数值不符需订正。
- 讲稿例 `{"page":1,"notes":"比较东站和西站的臭氧通量"}`。原页无备注时自动补建并绑定备注母版。
- 删除重排在根部写 `"delete":[2],"reorder":[3,1]`，重排列全保留页。旧 order 可指定完整最终页序。
- 保留页超链接或自定义放映仍引用待删页时，先核实跳转。删除时清理独占部件，保留共享媒体。

### 新增原生对象
- 在 edits 中添加 `{"op":"add_chart","page":2,"categories":["东站","西站"],"series":{"通量":[0,-2.5]}}`。
- kind 取 column、bar 或 line。系列长度须与类别相等。负柱保留系列颜色，类目标签置于低位。
- 三线表例 `{"op":"add_table","page":2,"rows":[["站点","气温 K"],["东站",298]]}`。
- rows 首行作表头，也可单列 headers。各行等长，缺测留空，真零保留。表格每格可编辑。
- 用 box 指定英寸制的左、上、宽、高。默认在页面中下部横排新增对象，旧页须核对已有对象是否占位。
- 新增原生对象需 python-pptx。脚本仅移入新对象及独立的图表和工作簿，原稿不会被整包重存。
- 从模板建页用 `{"basis":"base.potx","route":"compose","leaves":[{"at":1,"layout":6,"slots":[{"idx":0,"words":"臭氧通量"}],"add_chart":{"categories":["东站"],"series":{"通量":[2]}}}]}`。
- compose 以核定清单替换样页。layout 对应 slideLayout 文件后缀，idx 对应 ph 索引，也可在页内写 add_table。

## 二、按精修方案构建
```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/slide_suture.py" build /app/work/suture.json /input /app/output
```
- 查回执的 outcome。若任务要求修订而得到 unchanged_verified，按原稿重新定位缺失指令并重建。
- 仅当开放合同的 output_contract_check.needs_agent_mapping 非空时，按原始证据计算缺项。
- 可用 --finalize-values 加顶层 JSON 文件补入真实值，禁止代填状态、来源和核验结论。
- 默认提供成稿、versions/、change_log.md、content_map.json、evidence_map.json、reproduce.py 和 result.json。
- allowed_files 非空时严格分流，未许可的核验附件和回执留在 /app/work。重放脚本核对输入指纹后另建输出。

## 三、独立复核
```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/part_witness.py" /app/work/suture.json /input /app/output
```
- 从磁盘复读成稿、逐页证据和版本。未改页、母版、版式、主题及受保护关系文件按 SHA-256 核实。
- 修改页和新建页关闭自动伸缩，清理空占位，保留动态页码域。封面不泄漏案例编号。
- 逐格核对三线表，按最终图表系列和点号对照缓存与工作簿。核对讲稿正文和所属幻灯片关系。
- 查 evidence_map.json 的页序、对象、数据源、底色和文字对比度。低于 WCAG 4.5 或色彩无法解析时人工复查。
- 可用 LibreOffice 时隔离导出 PDF，单次默认 90 秒，可用 SOFFICE_TIMEOUT 调整。配合 PyMuPDF 检查空白、裁边和重叠，保留逐页预览。
- 只有确认改善且未损失文字时才接受小幅位置调整，否则恢复已完成内容修订的页字节。
- 缺可选导出器或常规版式提醒只记 warnings[]，合同完整且内容核验通过时保持 completed、退出 0。缺必交件或数据失真时查 uncertainty。
- 复核通过后查 contract_valid 和 status。仅待补映射时复核可成功，回执仍保留未完成状态。
- 以 page_map 追踪删除与重排，以 sources、change_record、artifacts 核实本轮交付，回退记录见 delivery_audit.restored。
