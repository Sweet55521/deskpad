---
name: stratus-fit
description: 为学术演示稿匹配真实模板、迁移旧页并复核母版、数值、对比度与投影几何。适用 PPTX 格式整理及换版。
---
# 学术汇报换版

## 快速运行
- 在本包根目录运行。按实际路径替换复核示例中的模板名及旧稿名。
```sh
python3 -B scripts/layout_compass.py --auto --input /input --work /app/work --output /app/output
python3 -B scripts/frame_bailiff.py /input/template.pptx /app/output /input/case.json /input/starting-deck.pptx --project /app/work
python3 -B scripts/flight_io.py /input /app/output --work /app/work
```
- --auto 从真实 PPTX、case 和任务中识别模板与原稿，把可调整的 fit.json 写到工作目录。
- `from layout_compass import infer_plan, execute` 可在 scripts 路径下直接导入。
- 包根导入用 `from scripts.layout_compass import infer_plan` 和 `from scripts import frame_bailiff, flight_io`。
- 纯函数 `frame_bailiff.ratio(ink, base)` 从两组六位 RGB 十六进制字符串计算对比度。
- `flight_io.resolve_output_targets(case, out, defaults)` 按合同解析各产物相对文件名。
- `infer_plan(case, task, inbox)` 读取输入目录，返回换版配置，多个同类附件需指定来源。
- `execute(job, inp, work, out)` 接受四个 Path，完成换版、复查及合同回执。
- `from frame_bailiff import inspect_file` 后可调用 `inspect_file(skin, deck, tag, old=None)`。
- 该函数返回磁盘复查问题清单。实投另用 `physical(deck, work)`。

## 先锁定输入
- 读 /input/case.json、task.md、附件和可选 environment/resources.yaml。
- 记录原始 case_id、output_contract、页数、听众、语言和禁改对象。
- 逐页核对原稿图表、注释、编号和条件。扫描件需对照原图。
- /input 只读。草案和预览进 /app/work，成稿进 /app/output。
- 64 轮或 900 秒内先跑首稿，预留复查时间。脚本先写 partial。
- 使用 Python 3.9+ 和 python-pptx。实投检查另需 soffice、PyMuPDF。
- 缺排版库时先用标准库提取页文、值串和模板指纹，暂不宣称完成换版。
- 中文工单可用 UTF-8、带 BOM 的 UTF-16 或 GB18030。解码失败回查原件。

## 准备换版清单
- 在 /app/work/fit.json 填模板和旧稿相对路径，例如
  `{"canvas":"night.pptx","prior":"stations.pptx","product":"fitted.pptx"}`。
- 合同明确稿名时按原名交付，如 presentation.pptx。其余情况用 product。
- 仅发布 allowed_files 允许的文件，未获准的回执放工作目录。中文字体按安装情况设 face。
- 仅整理模板现有页面时省略 prior 和 sheets。
- 新建时改用 sheets 数组。每项按下列形式填入原生文字与备注
  `{"heading":"边界层高度下降","text":"站点 007","speech":"解释观测时段。"}`。
- prior 和 sheets 互斥。不得清空旧稿再手打关键结论。
- 合同键异名时在清单顶层加 `"bind":{"deck_path":"product"}`，映射真实产物。
- 先在包目录执行 `python3 -B scripts/layout_compass.py`。
- 已人工修订的配置用原位置参数重跑，勿用 --auto 覆盖。单一现有稿允许就地整理到副本。
- 本地按顺序可追加四个位置参数，即清单、输入、工作、交付目录。

## 对照实物
- 查 result.json 的 surfaces。area 为可用矩形，avoid 为禁区，坐标单位 EMU。
- from、to 分别记录两种画幅。4:3 和 16:9 互换时两个方向共用缩放因子。
- 用 transform 追踪缩放和平移。角标仅阻挡相交对象，先试无损平移。
- 页眉、校徽、页脚等非占位装饰不可覆盖。复核组内图片与旋转对象。
- 保留表格、图表、备注和图例。透明格按下层背景验算 4.5 比 1。
- 逐个区分浅色卡片和深色画布。半透明填充应先与下层颜色合成。
- 渐变和复杂图片背景逐区复核。检查深色母版实际显示的主题色。
- 图片按裁切后的比例排版。宽高比偏差上限 2%。
- 未填占位符清空。动态字段保留。标题和图注不放 case_id。
- 逐页复核旧稿数字出现次数，含负号、末位零、百分号及讲稿。
- 母版、版式、主题的 XML 与 .rels 逐字节复原并核对 SHA-256。全稿检查两种自动调整标记。
- 若模板锁定区自带 Autofit，两项要求冲突。保留原字节并报告 partial。
- 独立复验命令可在末尾附加 `--project /app/work` 重新生成 PDF
  `python3 -B scripts/frame_bailiff.py 模板.pptx 成稿.pptx /input/case.json 旧稿.pptx`。
- 新建时省略最后的旧稿参数。退出码 2 表示存在未决事项。
- 查工作目录 projection.pdf 的图表刻度、裁切、标识、字形和重叠。
- 对照 screen-页号.png 与旧稿。发现空白页或文字挤出边界后修订重跑。
- 无实投环境保留几何检查结果和限制，禁止声称已看过 PDF。
- 对每个合同字段补入证据，再按成稿重查路径、页数和哈希。
- 运行 `python3 -B scripts/flight_io.py` 核验 all_present 与交付文件指纹。
- all_present 仅表示必填项齐备。查看 status 和 uncertainty 判断实投结果。
- 初次迁移会在工作目录留 original.pptx。改坏时恢复此前验收通过的成品。
- 离线自测用 `python3 -B -m unittest discover -s tests`。
