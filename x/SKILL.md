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
- 只需试跑时在包根执行 `python3 -B examples/minimal-demo/run_demo.py`。

## 三步改稿
在包根运行，首行换成真实源稿名。已知页和对象时可直接从第二行开始。
```sh
python3 -B scripts/slide_suture.py inspect /input/air.pptx
python3 -B scripts/slide_suture.py edit --auto
python3 -B scripts/slide_suture.py verify /app/work/suture.json /input /app/output
```
- inspect 给出原页号、部件路径、版式、占位符、图片裁切、图表系列数和文字预览。
- edit 与 build 共用自检链路。目录可用 `--input /input --work /app/work --output /app/output` 指定。
- 自动读取 case.json、可选 revision_plan.json 与 task.md。多份稿件时显式指定 basis。
- 可自动匹配“第 1 页将‘298 K’改为‘299 K’”。命中多个对象时在清单指定页和形状。
- 已有清单直接用 `python3 -B scripts/slide_suture.py edit /app/work/suture.json /input /app/output`。
- verify 重读已交付稿件与审计附件。返回 0 表示核验通过，返回 2 时查回执的 uncertainty。
- 需独立复查合同可用 `python3 -B scripts/flight_io.py /input /app/output`。

## 清单按原页定位
- 最小例 `{"basis":"air.pptx","edits":[{"page":1,"shape":2,"old":"8 K","new":"9 K"}]}`。
- 兼容 leaves[].at、patches、seek/put。page、paragraph、cell、series 和 point 均从 1 起。
- old 唯一命中连续静态文字，可跨 Run 扩写，保留粗体、斜体、颜色和超链接。
- 省略 old 时只接受唯一静态片段，多段用 paragraph 指定。禁止跨换行或动态页码域。
- 表格操作附 `"cell":[1,2]`，代表第一行第二列，合并格先核实真实内容所在格。
- 替图操作 `{"page":1,"shape":7,"image":"station.png"}`，图片路径相对输入目录。
- 支持内嵌 PNG/JPEG，清除旧 srcRect，在原框内等比居中，其他共享原图的对象保持不动。
- 图表操作 `{"page":1,"shape":4,"series":1,"point":2,"value":-0.8}`。
- 同步修改数值缓存和内嵌工作簿，独立回读目标格，负柱保留系列颜色。
- 只接收连续行列的数值范围，拒绝公式、外链与非数值格。检查系列单位和统计口径。
- 删页重排在根部写 `"delete":[2],"reorder":[3,1]`，reorder 必须列全剩余原页号。
- 旧 order 可单独给最终保留顺序。禁止删除仍被自定义放映或保留页超链接引用的页。
- 删页清理独占备注、媒体、图表、工作簿、关系与类型声明，保留仍有引用的共享部件。
- 显式 `"edits":[]` 请求只验不改，原样交付时 outcome 为 unchanged_verified。
- `"leaves":[{"at":1,"patches":[]}]` 专门授权清理该页空占位与自动伸缩。
- 新稿例 `{"basis":"base.potx","route":"compose","leaves":[{"at":1,"layout":3,"slots":[{"idx":0,"words":"站点观测"}]}]}`。
- layout 对应 slideLayout 文件数字后缀，idx 对应 ph 的原索引。只填真实文字槽位。

## 验收和回退
- 未改页 XML 及其关系、母版、版式、主题和相应 .rels 按原始字节核对 SHA-256。
- 修改页移除 normAutofit 和 spAutoFit，保留动态 slidenum 域，禁止以遮盖形状替代原文。
- 可用 LibreOffice 时隔离导出 PDF。配合 PyMuPDF 复查页面数、空白、文字越界和重叠。
- 仅对实测有缺陷的修改页试一次小位移。缺陷未严格减少、字符减少或试渲染失败即逐页恢复。
- 回退基准是已完成内容修订的页字节，保留明确要求的改字和数据更新。
- 缺导出器仅做 XML 复核，缺 PyMuPDF 明示未验像素。合同必需 PDF 缺失时保留 partial。
- 复核调整记录、负号、裁切、字号和图表编辑窗，打开成稿确认页序及内部跳转。
- result.json 中 status 为 completed 才可签收。检查 all_present、revision、page_map 与 preview。
- 页码映射 null 表示删除。bind 可将合同键绑定到 presentation、page_total 等实际结果。
- 按 allowed_files 分流 versions/、change_log.md、content_map.json、reproduce.sh 和回执。
- 新版失败查 delivery_audit.restored。原件或合同已变化时重新验证，避免借用旧版结论。

## 局部工具与复核
- 工作副本可用 `python3 -B scripts/slide_suture.py replace air.pptx new.pptx 1 2 "298 K" "299 K"`。
- 同入口支持 chart、strip-autofit、delete、reorder，目标须为新文件。细节见 README.md。
- 包根用 `from scripts import slide_suture, part_witness` 直接导入。
- slide_suture 提供 `replace_text_preserve_runs(element, old=None, new=None, font="Noto Sans CJK SC", paragraph=None)`。
- 可用 `strip_autofit(root)`、`sync_chart_and_workbook(pkg, page, shape, series, point, value)`。
- part_witness 提供 `verify_untouched_slides_sha256(before, after, changed=(), order=None)`。
- 具体规则见 references/ooxml_revision_rules.md。自测用 `python3 -B -m unittest discover -s tests -v`。
