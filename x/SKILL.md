---
name: glyph-weather
description: 按原图、对照表与交付合同校改科研图标签，处理可编辑 SVG、受控位图编辑、局部字体回退和逐项核验。
---
# 科研图标签校改

先锁定目标语言、改字依据与合同文件。原图只读，按下列顺序在包根运行。
```sh
python3 -B scripts/label_budget.py inspect --input /input --work /app/work --output /app/output
python3 -B scripts/reading_gate.py --auto --input /input --work /app/work --output /app/output
python3 -B scripts/flight_io.py /input /app/output --work /app/work
```
- 第一行只探测并制订方案。V、P 可直接接第二行，G 须先由平台编辑并存入候选图。
- 第二行也可独立运行。第三行复核交付清单及原件、产物指纹。
- 退出码 0 表示本步成功，2 表示需看 uncertainty 或参数错误。只有交付回执 completed 才代表完成。
- 纯文本环境可给第二行加 `--text-only`，或在 environment/resources.yaml 声明 text_only 为 true。

## 读输入与锁定文字
- 对照 case.json、task.md、capability_scope.json、environment/resources.yaml 和原图，确认可用工具。
- 原图支持 SVG、PNG 和 JPEG，多图时用 image 指定相对路径。
- 从 terms.json、CSV 和 Markdown 表格读原文与目标词，目标冲突进入 D。
- 查看工作区 inspect_report.json 的 target_language、output_contract、recommended_channel 和 label_tasks。
- target_language 取 keep、zh、en 或 both。未明确翻译时保持原语言，中文提问和附带词表不能单独授权翻译。
- 原稿保留站号、限定语、数值、上下标、单位和不等号。删除须在任务同句明确列出原文。
- 查看 width_ratio 和 atomic_wrapped_text。半角计一格，全角计两格，数值与单位整体换行。
- 带框标签可从 case 的 labels、regions 或 labels.json、regions.json 读取。
- region 为原图左上角起算的 [左,上,右,下]，右下不含，框间不得重叠，禁止整幅圈选。
- 旧入口仍接受 `python3 -B scripts/label_budget.py /app/work/ink.json /input /app/output`。
- 对应交付命令为 `python3 -B scripts/reading_gate.py /app/work/ink.json /input /app/output`。

## 按通道操作
- V 适用于保留 text 或 tspan 的可编辑 SVG。优先按唯一 id 定位，否则核对唯一原文。
- 仅拼接授权文字的 UTF-8 字节，双语保留主行，追加缩小的 tspan 副行。
- 核对 svg_audit，未改区段、曲线、标记、颜色与坐标系保持原字节，另从 XML 回读标签。
- 合同需要 PNG 或 PDF 时从同一 SVG 依次尝试 PyMuPDF、CairoSVG、resvg-py、rsvg-convert。
- 无可用引擎时保留 SVG，明示缺失的格式。缺必交文件不能签收。
- G 适用于位图或明确指定原生编辑的任务。将原图与 edit_request.txt 一起交给平台原生图像编辑工具。
- 限改授权标签，禁止整图重画。把实际输出存成工作区唯一的 candidate.png、candidate.jpg 或 candidate.jpeg。
- P 仅用于无生图工具且有明确框的位图。要求边缘背景近似均匀，字形完整、字号放得下。
- 核对 renderer 为 Pillow_fallback。字库不足、框压线或无留白时停止，禁止强行覆盖。
- D 在原图损坏、硬冲突或工具不足时记录 label_checks.json、uncertainty 与 partial，不制造图件。

## 审核图件与证据
- 位图优先用 Pillow，透明区域合白底后转 RGB。无 Pillow 时仅支持有限的非交错 PNG。
- 宽高比偏差至多 5%，仅在比对时双线性缩放，保留候选分辨率。
- 在最高 64×64 的平滑网格上检查框外结构。grid_corr 至少 0.88，color_cos 至少 0.95。
- 通道差异、容差内缩放、框外小幅色差与边缘提醒只写 warnings。换图、未改字框或错误语言须返修。
- 只审位图可用 `python3 -B scripts/reading_gate.py --audit-only /input/air.png /app/work/candidate.png --work /app/work/audit`。
- 可重复指定 `--region 30 14 240 46`。没有框时独立审计默认给出四角取样。
- 逐字实读时查 zoom.json 和 read-序号-3x.png，核对原生像素、裁切、残影及行间距。
- readings.json 写候选 digest 和 reads。每项写 key、zoom_sha256、来源及 observed_text，删除项写 erased 为 true。
- source 以 VLM:、OCR: 或 人工: 起头，写明实读依据。禁止从目标字符串填造实读记录。
- 只折叠 µ 与 μ、℃ 与 °C、− 与 - 和空白。CO₂ 与 CO2、O₃ 与 O3 必须区分。
- 有实读记录时即使在纯文本环境也严格核验，过期哈希、漏项、错字或错误断行均阻断。
- 纯文本环境无法实读时标记 UNVERIFIABLE_BITMAP_OCR 和 visual_verified=false。
- 结构、语言方案和合同均通过时，上述警告不影响 completed 和退出码 0，保留合法图件。
- 旧式人工核字流程未声明纯文本时，首次可返回 2 供逐条实读，补齐后再运行交付命令。

## 合同与复用
- 按 required_files、allowed_files、files 与字段声明交付。未许可的回执仅写工作区 result.json。
- 核验附件支持数组或按字段命名的对象，详见 FORMAT.md。禁止往输出目录附加切片、日志或其他语言稿。
- 在包根从 scripts.label_budget 导入 equivalence(s)、wrap_line(line, budget)、infer_plan(case, task, inbox)。
- 从 scripts.reading_gate 导入 audit_only(orig, candidate, work_dir, regions=()) 或 evidence_payload(case, name, language, rows)。
- 从 scripts.flight_io 导入 resolve_output_targets(case, out, defaults) 解析精确文件名。
- 演示用 `python3 -B examples/minimal-demo/run_demo.py`，测试用 `python3 -B -m unittest discover -s tests -v`。
