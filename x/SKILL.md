---
name: cirrus-revise
description: 按原播放页码局部修改 PPTX 的文字、表格、图片、图表与页序，或从 POTX 版式填稿，核验锁定部件和交付清单。
---
# 学术演示稿局部修订
## 先读任务和合同
- 通读 /input/case.json、task.md、修订清单、原稿和附件，查明听众、时长、语言及允许改动页。
- 按原稿核实站点、时间、单位、图表分母、数据来源和修订理由。遇矛盾先保留证据。
- /input 只读，草稿和未获许可的附件放 /app/work，成稿按 output_contract 写 /app/output。
- 已有稿用 revise，只改授权对象。模板填稿用 compose，确认样页允许全部替换。
- 形状 ID 取 cNvPr，原页号取 presentation.xml 播放顺序，隐藏页也计数。
- 检查首页不得泄漏 case_id，另核图中文字、讲稿备注、字体和单位。
- 预算为 64 轮 / 900 秒。前 10 轮核定原稿、页码和授权范围，约 30 轮完成修订，其余时间留给逐页回读和复核。

## 只读探底与方案核定
容器中可从 /app 运行，本地从本包根目录执行。
```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/slide_suture.py" digest --input /input --work /app/work
```
- 阅读 /app/work/digest.md 和 plan.starter.json，对照 /input/task.md 与 /input/case.json 核实材料及交付合同。
- 探底即使缺件也返回 0。逐条处理摘要中的缺口，核定后将草稿另存为 /app/work/suture.json。
- 需要对象编号时运行 `python3 -B "$S/scripts/slide_suture.py" inspect /input/air.pptx`，将文件名换成实际原稿。
- 对照原页号、部件路径、版式、占位符、裁切和图表系列数，分别记录删除前后的播放顺序。
- 多份候选稿在 basis 中点名。修改目标有同名对象时，明确页、形状和待替换文字。

## 清单按原页定位
- 最小例 `{"basis":"air.pptx","edits":[{"page":1,"shape":2,"old":"8 K","new":"9 K"}]}`。
- 兼容 leaves[].at、patches、seek/put。page、paragraph、cell、series 和 point 均从 1 起。
- old 唯一命中连续静态文字，可跨 Run 扩写，保留粗体、斜体、颜色和超链接。
- 省略 old 时只接受唯一静态片段，多段用 paragraph 指定。禁止跨换行或动态页码域。
- 表格操作附 `"cell":[1,2]`，代表第一行第二列，合并格先核实真实内容所在格。
- 替图操作 `{"page":1,"shape":7,"image":"station.png"}`，图片路径相对输入目录。
- 支持内嵌 PNG/JPEG，清除旧 srcRect，在原框内等比居中，其他共享原图的对象保持不动。
- 图表操作 `{"page":1,"shape":4,"series":1,"point":2,"value":-0.8}`。
- 同一系列能连续修订多个点，同一点以最后一笔为准。每个最终值都要与缓存、工作簿逐一核对。
- 讲稿用 `{"page":1,"notes":"晴空时段的站点对照"}`。无备注页时补建并绑定原页。数值型新文案按字符串写入。
- 同步修改数值缓存和内嵌工作簿，独立回读目标格，负柱保留系列颜色。
- 只接收连续行列的数值范围，拒绝公式、外链与非数值格。检查系列单位和统计口径。
- 删页重排在根部写 `"delete":[2],"reorder":[3,1]`，reorder 必须列全剩余原页号。
- 旧 order 可单独给最终保留顺序。禁止删除仍被自定义放映或保留页超链接引用的页。
- 删页清理独占备注、媒体、图表、工作簿、关系与类型声明，保留仍有引用的共享部件。
- 显式 `"edits":[]` 请求只验不改，原样交付时 outcome 为 unchanged_verified。
- `"leaves":[{"at":1,"patches":[]}]` 专门授权清理该页空占位与自动伸缩。
- 新稿例 `{"basis":"base.potx","route":"compose","leaves":[{"at":1,"layout":3,"slots":[{"idx":0,"words":"站点观测"}]}]}`。
- layout 对应 slideLayout 文件数字后缀，idx 对应 ph 的原索引。只填真实文字槽位。

## 按核定方案构建并独立复核
```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/slide_suture.py" edit /app/work/suture.json /input /app/output
python3 -B "$S/scripts/slide_suture.py" verify /app/work/suture.json /input /app/output
```
- edit 与 build 使用同一修订和回读流程。verify 从磁盘重读实际交付稿和核验附件。
- 返回 2 时查 uncertainty，区分待补合同键、必交文件缺失、版式或内容异常。核对修订依据后再执行。

## 验收和回退
- 未改页 XML 及其关系、母版、版式、主题和相应 .rels 按原始字节核对 SHA-256。
- 修改页移除 normAutofit 和 spAutoFit，保留动态 slidenum 域，禁止以遮盖形状替代原文。
- 可用 LibreOffice 时隔离导出 PDF。配合 PyMuPDF 复查页面数、空白、文字越界和重叠。
- 仅对实测有缺陷的修改页试一次小位移。缺陷未严格减少、字符减少或试渲染失败即逐页恢复。
- 回退基准是已完成内容修订的页字节，保留明确要求的改字和数据更新。
- 开放合同实投后核查 proof.pdf 和 previews/slide-001.png 起的逐页预览。缺导出器时仅做 XML 复核并记 warnings。
- 缺 PyMuPDF 明示未验像素。仅在内容与合同均通过时签收，合同必需 PDF 缺失时保留 partial。
- 复核调整记录、负号、裁切、字号和图表编辑窗，打开成稿确认页序及内部跳转。
- result.json 中 status 为 completed 才可签收。检查 all_present、revision、page_map 与 preview。
- 页码映射 null 表示删除。bind 可将合同键绑定到 presentation、page_total 等实际结果。
- allowed_files 缺省或为空时保留完整证据，非空时按名单分流 versions/、change_log.md、content_map.json、reproduce.sh 和回执。
- 新版失败查 delivery_audit.restored。原件或合同已变化时重新验证，避免借用旧版结论。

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

## 局部工具与复核
- 工作副本可用 `python3 -B "$S/scripts/slide_suture.py" replace air.pptx new.pptx 1 2 "298 K" "299 K"`。
- 同入口支持 chart、strip-autofit、delete、reorder，目标须为新文件。细节见 README.md。
- 先用 inspect 核实真实对象编号。选用局部命令时，在工作区另存副本，正式交付仍按清单重建。
- slide_suture 提供 `replace_text_preserve_runs(element, old=None, new=None, font="Noto Sans CJK SC", paragraph=None)`。
- 可用 `strip_autofit(root)`、`sync_chart_and_workbook(pkg, page, shape, series, point, value)`。
- part_witness 提供 `verify_untouched_slides_sha256(before, after, changed=(), order=None)`。
- 具体规则见 references/ooxml_revision_rules.md。自测用 `python3 -B -m unittest discover -s tests -v`。
