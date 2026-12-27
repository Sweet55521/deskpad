---
name: cirrus-revise
description: 按原页码定点修订科研 PPTX，套用 PPTX/POTX 模板重构，或从论文和数据独立制作 16:9 学术演示稿。支持原生图表、提图、讲稿、证据与交付复核。
---
# 学术演示稿修订与生成

通读 `/input/task.md`、`case.json`、`artifacts/slide-workorder.json` 和相关原件。核定受众、时长、页数、尺度、单位和数据来源。**预留约 1/4 预算用于版面和事实回查。**

## 1. 只读盘点，按需提图

```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.; python3 -B "$S/scripts/slide_suture.py" digest --input /input --work /app/work
```
读 `/app/work/digest.md`。`shape_index.json` 列原播放页、形状 ID、表格单元格、系列和工作簿。`material_index.json` 列论文目录、逐页摘要、图片 xref、尺寸、数据表头、单位、工单、版式及媒体。用论文原页核实摘要。
只要用到嵌入图片，就执行第一条提取命令。矢量图或子图用第二条，换成真实文件和裁框。坐标从 PDF 页左上角起算，依次为 x、y、宽、高，单位为点。
```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.; python3 -B "$S/scripts/slide_suture.py" extract --input /input --work /app/work
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.; python3 -B "$S/scripts/slide_suture.py" extract --input /input --work /app/work --pdf paper.pdf --page 2 --rect 48 90 420 240 --dpi 240
```
取 `/app/work/figures/manifest.json` 中的 `path`。提图与盘点不写输入区或交付区。

## 2. 核定逐页内容，写入 `/app/work/suture.json`

参考 `suture.starter.json`，不要原样交付草案。以下三例选一，按原件改写文件名、编号、证据和内容。正式构建用第 3 节的显式清单命令。

### 定点修订 revise
```json
{"route":"revise","basis":"air.pptx","edits":[
  {"page":1,"shape":2,"old":"298 K","new":"299 K"},
  {"page":1,"shape":4,"series":1,"point":2,"value":299},
  {"page":1,"shape":4,"chart_title":"订正后的站点气温"},
  {"page":1,"notes":"说明仪器校准依据。"}],
 "append":[{"title":"结论","bullets":["复核全部站点读数"],"notes":"交代适用范围。"}]}
```
- `basis` 相对输入目录。原页按播放顺序计入隐藏页。`page`、`paragraph`、`cell` 行列、`series`、`point` 从 1 起。`shape` 取 `cNvPr/@id`。兼容 `leaves[].at`、`patches` 和 `seek/put`。
- `old` 唯一命中段内静态文字，可跨 Run，不能跨换行或动态域。改表格加 `"cell":[2,3]`。替换已有图片用 `{"page":1,"shape":7,"image":"station.png"}`，原框等比内接。
- 图值同步写入 XML 缓存和工作簿，同一数据点以末次写入为准。保护公式、外链与共享资源。删除重排可写 `"delete":[2],"reorder":[3,1]`，列全保留页，排查失效跳转。`append` 在重排后追加。

### 按模板重构 compose
```json
{"route":"compose","basis":"target.potx","reference_deck":"starting-deck.pptx","leaves":[
  {"layout":6,"slots":[{"idx":0,"words":"**观测结果**"}],
   "add_image":{"path":"starting-deck.pptx!ppt/media/image1.png","box":[1,1.7,8,4.8],"caption":"图 1　站点分布"},
   "notes":"说明站点选择和空间覆盖。"}]}
```
按索引填写 `slideLayoutN.xml` 的 N 与占位符原始 `idx`。`basis` 指向目标模板，原稿只作参考。替换样页，保留母版、版式和合法页脚域。每页按数组顺序填入，若写 `at` 则从 1 连续编号。

### 从论文独立新建 compose
```json
{"route":"compose","target_minutes":3,"leaves":[
  {"title":"站点读数的日内变化","subtitle":"观测与质控",
   "bullets":"**采样** 逐小时记录\n**质控** 剔除无效观测",
   "add_image":{"path":"work/figures/crop-实际编号.png","caption":"图 1　日内变化"},
   "takeaway":"解释变化前先核对缺测时段。","citation":"论文第 2 页","notes":"指出图中的缺测区间。"},
  {"title":"两站读数","add_chart":{"title":"站点气温","axis_title":"气温（K）","categories":["东站","西站"],"series":{"气温":[298,299]}},
   "add_table":{"rows":[["站点","气温（K）"],["东站",298],["西站",299]]},"notes":"逐项对照原始记录。"}]}
```
- 省略 `basis` 或设为 `null` 生成 16:9 宽屏。`words`、`bullets`、`slots[].words` 支持 `\n` 分段和 `**加粗**`。可用 `"two_column":["方法","局限"]` 或 `"metrics":{"有效站点":"12 个"}`。
- 新增图片、图表、三线表可写在页内。旧页则在 `edits` 写 `{"op":"add_image","page":2,"path":"plot.png","box":[6,2,3,2]}`，`add_chart` 和 `add_table` 同理。`box` 单位为英寸，依次为左、上、宽、高，旧页先查空位。
- 图表 `kind` 可选 `column`、`bar`、`line`。类别和各系列等长，缺测与零分开。表格首行作表头。`axis_title` 可写 `{"category":"站点","value":"气温（K）"}`。
- 把关键数字逐条写入根级 `claims`，如 `{"metric":"回收率","value":93.6,"unit":"%","source":"paper.pdf","source_page":2,"quote":"回收率 93.6%，产率 85%"}`。也可在 `quotes`、改动项或槽位标注原文及页码。
- 指标串用、单位或正负号冲突、无依据数值会阻断交付。改写未逐字命中时，按 `evidence_map.json` 中的 `review_required` 回看原页。

## 3. 构建、独立复核、目视检查

```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.; python3 -B "$S/scripts/slide_suture.py" build /app/work/suture.json /input /app/output
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.; python3 -B "$S/scripts/part_witness.py" /app/work/suture.json /input /app/output
```
- 公开契约或任务点名 `presentation.pptx` 时默认生成同名 PPTX 和真实 `presentation.pdf`。显式 `file`、`pdf` 与合同路径优先，旧任务默认 `talk.pptx`。`allowed_files` 限制下在 `/app/work` 查未获准交付的附件和回执。
- 检查 `result.json` 的 `status`、`contract_valid`、`exceptions` 与 `delivery_audit.restored`。要求改稿却得到 `unchanged_verified` 时回查定位。`output_contract_check.needs_agent_mapping` 仅缺自定义字段时才按证据补值，然后再复核。
```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.; python3 -B "$S/scripts/flight_io.py" --input /input --work /app/work --output /app/output --finalize-values /app/work/values.json
```
- 核对 `content_map.json`、`change_log.md`、`versions/` 和未改页 SHA-256。授权页微调只有实测缺陷减少、裁边不增加且文字不丢失才保留。细则见 [OOXML 修订规则](references/ooxml_revision_rules.md)。
- 按最终页序通读 `speaker_notes.md` 与 `slide_plan.json`。有讲稿按讲稿估时，否则参考页内文字，中文每分钟 200 字、英文 135 词。复查 `warnings` 的残留旧值、时长、对比度及排版提示。
- **先看 `overview.png`，再放大 `presentation.pdf` 或实际导出的 PDF 逐页核对**中文、裁边、遮挡、图注、页脚、单位和引文。修改后重跑构建与复核。LibreOffice 负责导出，PyMuPDF 负责像素巡检。`xml-only` 表示未渲染，缺必交 PDF 时须补齐。
