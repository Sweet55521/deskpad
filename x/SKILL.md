---
name: aerosol-talk
description: 将论文、图版与数值证据整理成可编辑的学术 PPTX，核对论点、数据归属、配速及投影视图。适合按给定时长制作论文汇报。
---
# 从论文证据组织报告

## 快速运行
- 在本包根目录执行。首行自动识别原件并构建，第二行复验，后两行是独立工具示例。
```sh
python3 -B scripts/claim_stage.py --auto --input /input --work /app/work --output /app/output
python3 -B scripts/talk_lens.py /app/work/talk.json /input /app/work /app/output
python3 -B scripts/talk_lens.py polish_and_audit_deck /app/output/presentation.pptx /input/template.pptx /app/work
python3 -B scripts/claim_stage.py audit_science_coverage /app/output/presentation.pptx /input/paper.pdf
```
- 示例中的稿名、原件名以实际合同为准。--auto 无需预先创建 talk.json。
- 自动抽取有原文支持的短句，按任务中的页数与时长排布。无指定时默认至多八页、每页四十秒。
- 原件不唯一时用 case 的 paper 和 skin 指定。无正文或证据页数不足会指出缺项。
- 自动模式生成的 talk.json 可手工调整，修订后用旧位置参数重跑，勿再用 --auto 覆盖。

## 确定依据
- 只读 /input 下的 case.json、task.md、附件和可选 environment/resources.yaml。
- 确认语言、页数、听众、时长、必引材料及 output_contract 所有原键。
- 对照正文、图注、表注和补充材料。按 PDF 物理页定位，扫描页需人工核字。
- 在 64 轮或 900 秒内尽早保存首稿，脚本先向 /app/output 写 partial。
- 只在 /app/work 保存计划、提取图和渲染记录，成品放 /app/output。
- 需 python-pptx。PDF 取图用 PyMuPDF，实投另需 soffice。
- 缺排版库时保留已验证证据与讲稿，待补齐依赖后沿用原清单生成。

## 在 /app/work/talk.json 排好页序
- 顶层填 paper、seconds、slides。可填 skin 指向 PPTX 模板、face 指定中文字体。
- paper 和 skin 用输入根目录相对路径。合同稿名优先，未指定时 product 默认 talk.pptx。
- paper 可用 PDF 或 UTF-8、UTF-16、GB18030 文本。文本按换页符划分物理页。
- slides 每项一页，最小写法如下
  `{"point":"通量转负","role":"result","leaf":1,"cite":"图一","quote":"图一 通量转负","clock":20,"speech":"先说明垂向通量的符号约定。" }`。
- point 一句一结论。facts 可放最多五条短语，禁止复制论文段落。
- leaf 从 1 起。quote 保留原文，cite 必须出现在该页，保留实际图号。
- role 选 cover、result、diagram 或 prior。已有基线在 credit 填引文中的归属。
- diagram 自动标注 [Schematic]，不得混入实测柱图或宣称验证有效。
- 数字、符号、误差、单位和分母逐一回查，不猜图中点值或无出处的估计。
- clock 为整数秒，总和必须等于 seconds。speech 写解读、限制或转场。
- 封面禁用 case_id。未报告的误差或样本量如实说明，不虚构。

## 图形与运行
- PDF 的 crop 填 auto 时按物理页自动取图。多图按 cite 识别同栏下方题注。
- 旋转页自动换算到显示方向。题注歧义或矢量图改填显示页归一化左上右下四坐标。
- 脚本按 240 DPI 裁取，保留坐标和图例。源图分辨率不足应另行说明。
- 可改用 bars 生成可编辑柱图，例如
  `{"unit":"ppb","levels":["East","West"],"values":[-3,7]}`。
- 依原文逐组核值。负柱禁用反色，示意曲线不得重构为观测。
- 用 grid 建原生表，如 `[["站点","浓度"],["东站","23 ppb"]]`。引文须能逐行复核。
- 每页在 crop、bars、grid 中至多选一种。优先保留原件复杂误差图。
- 若合同要求 deck_path，在清单顶层填 `"bind":{"deck_path":"product"}`，映射实际字段。
- 手工计划运行 `python3 -B scripts/claim_stage.py`。
- 默认路径可按清单、输入、工作、交付目录的顺序追加四个位置参数。
- 用同样参数运行 `python3 -B scripts/talk_lens.py` 独立核对磁盘文件。
- 对照原生表、柱图缓存与内嵌工作簿，逐项核实数值、组名、单位。
- 模板母版、版式、主题的 XML 与 .rels 逐字节复原并核对 SHA-256。锁定区含 Autofit 时报告冲突。
- 缺导出器或显式传 --wire 时只查 SVG 线框，返回 2 并保留 partial。
- 检视 proof.pdf、screen-页号.png 的可读性、字形、原图裁边和母版装饰。
- 逐页试讲并核对内嵌备注和 briefing.md。修订后重新生成预览。
- 打开终稿和 result.json，核对实际文件、证据范围、时长及未决字段。
- 运行 `python3 -B scripts/flight_io.py` 按原合同复核 all_present 和文件哈希。
- all_present 只表示交付齐备。投影空白、重叠、溢框时修复再跑。
- 新版未通过会按字节恢复上次验收的文件，在 delivery_audit 查 restored。
- allowed_files 限制交付时，未被允许的讲稿与回执留在工作区，不能改名偷放。
- 从 scripts 导入 `from talk_lens import polish_and_audit_deck, audit_science_coverage`。
- 包根导入用 `from scripts.claim_stage import infer_plan` 和 `from scripts import talk_lens, flight_io`。
- 纯函数 `talk_lens.science_fragments(text)` 逐项返回科学术语、限定语、数值与短句的类型和原文。
- `flight_io.resolve_output_targets(case, out, defaults)` 按合同解析各产物相对文件名。
- `polish_and_audit_deck(pptx_path, template_path, work_dir)` 在工作目录生成修订副本。
- 返回 path、removed、drift、overflow 和 view。比较模板指纹，检查画幅、边界及真实投影。
- `audit_science_coverage(pptx_path, source_paths)` 接收单一路径或多个论文路径。
- 返回 missing 字符串清单及 items 的原页、幻灯片页和正文、表格或备注位置。
- 两个脚本均提供同名子命令，输出 JSON。退出 2 时查看缺失或风险，不擅自补数字。
- 编号匹配不能证明科学含义相同。复核相关与因果、方向、条件和归属。
- 包内自测用 `python3 -B -m unittest discover -s tests`。
