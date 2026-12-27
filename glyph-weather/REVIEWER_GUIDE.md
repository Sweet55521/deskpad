# 评审核查路线

在包根依次运行下列命令。示例和单测均在系统临时目录中工作，不需要联网、真实科研数据或平台账号。

```sh
python3 -B checks/fault_probes.py
python3 -B examples/minimal-demo/run_demo.py
python3 -B -m unittest discover -s tests -v
```

## 先看两条可独立证伪的断言

1. 查看 `examples/minimal-demo/run_demo.py` 中的 `SOURCE_SVG`。脚本在系统临时目录生成原图，配合 `case.json` 和 `terms.csv` 运行。气体名横跨普通文字与加粗片段，箭头引用 marker，温度不在词表内。演示检查两处双语标签、路径原字节、公开文件集合和回执。测试 test_inspect_and_lossless_bilingual_svg 另比对只插入一个副行后的整份字节串。
2. 查看 test_text_only_soft_warning_still_checks_supplied_witness。缺视觉时，文件仍在、状态完成、实读字段未伪造。随后提交缺 zoom_sha256 的记录，会被拒收，先前合法图件仍原样留在磁盘。

## 逐项护栏

|复查入口|预期证据与反例|
|---|---|
|label_budget.py 的 infer_plan、locked|语言锁、对照表冲突、站号、限定语、删除授权。未授权降格 CO₂ 或移除 298 K 均失败|
|label_routes.py 的 svg_labels、edit_svg|XML 命名空间前缀、跨 tspan、实体、原文与目标字节差分。复读非目标字节摘要与文字序列|
|reading_gate.py 的 microscope|RGBA→RGB、缩放和 ±3 噪声只警告。核对 45% 面积边界、局部羽化和全译保留，灰度相关低于 0.65、超限画幅和未改目标分别拦截|
|label_routes.py 的 pillow_edit|现有色块改字后框外像素原样保留，边界跨越曲线即拒绝。检查字体缺字与区域限宽|
|reading_gate.py 的 match_rows|实际候选和切片双摘要、来源、逐项完备、严格核对 Unicode 码位，仅忽略普通空格、制表符和换行|
|flight_io.py 的 verify_delivery|输入和成品指纹，白名单中没有回执时仅工作区可见。改写成品后复验必须失败|

## 对真实案件复核

确认探测报告的目标范围，逐项查看脚本生成的 edit_request.txt 或 SVG 的 XML 改动。核对 `delivery_audit.artifacts` 中实际文件名，再按 [FORMAT.md](FORMAT.md) 检查核验附件。检查工作区 audit_report.json 中的 `UNVERIFIABLE_BITMAP_OCR` 提醒。无真实读数时，语义通过项应标明 edit_request，visual_verified 应为 false。若平台提供人工或视觉工具，可以补真实记录后重跑。字体渲染和标签遮挡需要查看最终图，不从网格相关或 XML 回读推断。

若机器缺少全部 SVG 渲染器，检查强制格式缺失时的 uncertainty、工作区 edited.svg 以及已交付的合规 SVG。切勿把 SVG 改后缀交作 PDF 或 PNG。
