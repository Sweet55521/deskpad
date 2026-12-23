---
name: glyph-weather
description: 校正科研 PNG 和 JPEG 标签、核算中英文换行宽度，并按实际图像与逐条实读记录核验单位、上下标、语言和擦除项。
---
# 科研图标签校改

## 直接执行
- 在包根运行首行即可按 case 与标注制订方案，已有候选图和实读记录时直接核验并交付。第二行只审图，第三行复验回执。
```sh
python3 -B scripts/reading_gate.py --auto --input /input --work /app/work --output /app/output
python3 -B scripts/reading_gate.py --audit-only /input/air.png /app/work/candidate.png --work /app/work/inspect
python3 -B scripts/flight_io.py /input /app/output --work /app/work
```
- 自动识别原图及 case 的 labels 或 regions，亦可用 labels.json、regions.json。没有明确范围时先补标注。
- 仅需制作编辑要求时执行 `python3 -B scripts/label_budget.py --auto`。原配置和位置参数仍可用。
- 仅审图时默认输出四角放大图，重复指定 `--region 30 14 240 46` 可按原图坐标选框。此命令不能代替逐字签收。
- 在包根用 `from scripts.label_budget import equivalence, wrap_line`，纯函数签名为 `equivalence(s)`、`wrap_line(line, budget)`。
- 从 scripts.reading_gate 导入 `audit_only(orig, candidate, work_dir, regions=())` 或 `evidence_payload(case, name, language, rows)`。
- 从 scripts.flight_io 导入 `resolve_output_targets(case, out, defaults)` 取得角色与合同相对文件名。

## 确定许可范围
- 读 /input 的 case.json、task.md、原图、术语表和字体规则，核对 output_contract。
- 查看 capability_scope.json 和可选 environment/resources.yaml，确认实际可用的修图与读图工具。
- 原图只读，另建 /app/work，留空 /app/output，64 轮或 900 秒前预留一次复读。
- 只按明确请求翻译。中文提问、中文注释或附带词表都不能单独授权翻译。
- target_language 可取 en、zh、both 或 keep，缺省沿用原语言，冲突须查原文。
- 仅交指定的语言版本，不附赠译图，禁止整图自动找框、擦字再回贴。
- 找全站号、边界条件、化学式、统计符号、单位、上下标，按原图登记。

## 规划文字
- 在 /app/work/ink.json 填原图相对路径和逐项指令，以下是单项示例。
```json
{"image":"air.png","labels":[{"key":"a","region":[30,14,240,46],"text":"Aersol at 298 K","swap":[["Aersol","Aerosol"]],"width":20,"retain":["298 K"]}]}
```
- key 全图唯一，text 完整照录。限定语列入 retain，切勿省略原始站号。
- 每条 region 手工圈定可改像素，顺序为左、上、右、下，左上从零开始，右下不含边界。
- 包含换行所需留白，避开曲线与相邻文字。禁止使用整图区域或相交的目标框。
- 输入文案可用 UTF-8、带 BOM 的 UTF-16 或 GB18030，术语不做兼容归一化。
- swap 顺序指定唯一片段的前后值。只改明示错词，翻译须有任务或 terms.json 词对依据。
- 删除项给 key、text、region 和 erase 为 true，任务原文须在同一句明确写出删除指令及标签全文。
- width 为可用半角字宽，全角计两格，超限尝试平衡两行，不拆数字与单位。
- 在本包执行 `python3 -B scripts/label_budget.py`，先写 partial 并生成工作区 budget.json。
- 两脚本均可依次传配置、输入和输出路径。工作区就是配置所在目录。
- 优先用 Pillow 读取 PNG 和 JPEG。缺库时可读非交错的 8 位灰度、真彩及索引色 PNG。
- 对照实际字体测量近似宽度，复查两行基线及边距。无生图能力时如实保留缺项。

## 修图与核验
- 首选平台原生图像编辑，提交原图和工作区 edit_request.txt，锁定原画布、曲线、箭头和图例。
- 工作区只保留一张 candidate.png、candidate.jpg 或 candidate.jpeg。核字依据是候选图原生像素。
- 仅在已核实区域精修残留错字，禁止全图重绘或批量回贴。审计时将透明区域合成白底并转为 RGB。
- 宽高比相对原图偏差不超过 5% 时，按原图尺寸双线性缩放比对，交付保留候选图分辨率。
- 首次运行 `python3 -B scripts/reading_gate.py`，缺实读记录时返回 2，先查看 zoom.json。
- 在工作区查看 read-序号-3x.png，核对原图位置与 3 倍像素，确认擦除项没有残影。
- 查看最终像素，逐项读字，检查残影、遮挡和裁边。禁止从目标字符串生成实读结果。
- readings.json 的 digest 填候选图实际 SHA-256，reads 是逐项记录数组。
- 每项附 zoom_sha256，按 key 从 zoom.json 的 windows 绑定已实际查看的放大图。
- 记录例 `{"key":"a","observed_text":"Aerosol at 298 K","source":"人工:顶部标题","zoom_sha256":"实读图摘要"}`。
- 正常项给 key、observed_text 和 source，来源以 VLM:、OCR: 或 人工: 开头并写明定位。
- 擦除项给 key、erased 为 true 及核验来源。标签缺失、重复或只填通过均不能签收。
- 仅折叠 µ 与 μ、℃ 与 °C、− 与 - 和空白，严格区分 CO₂ 与 CO2、O₃ 与 O3。
- 再跑 `python3 -B scripts/reading_gate.py`，框外须保持背景与曲线结构稳定，明显越界涂改、实读不符或缺图须返修。
- 在全图最多 64×64 的网格上排除编辑框和估框余量。灰度相关 grid_corr 至少 0.88，RGB 余弦相似度 color_cos 至少 0.95。
- 查 outside_audit。outside_changed 计变化的网格采样点，mae 是框外网格平均绝对通道差，仅作提示。
- 通道转换、允许范围内的尺寸变化、轻微曲线偏移和重编码波动仅记 warnings，不影响交付状态。
- 靠近画布边缘仅记 warnings。已逐字核实且合同齐全时不要因轻微提醒降低状态。
- 优先按 allowed_files 与 required_files 交图。未指定时用 figure.png，file 可在方案中改名。
- 只交允许的核验附件。默认数组，合同 files 中指定 object 时按其字段输出语言及 regions，支持 evidence_schema。
- allowed_files 未许可 result.json 且 required_files 未明列时，回执只写 /app/work/result.json。
- JPEG 候选图解码后无损转存 PNG。candidate_sha256 对应原候选文件，digest 对应实际交付文件。
- bind 将合同键绑定到 figure、digest、language 或 readings，未落实的键保持 partial。
- 输出目录禁止预览、工具日志、备选语言稿。检查 case_id、文件路径和 uncertainty。
- 执行 `python3 -B scripts/flight_io.py /input /app/output` 复核 all_present、原件与交付件哈希。
- 自测用 `python3 -B -m unittest discover -s tests -v`。
