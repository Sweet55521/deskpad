---
name: cirrus-revise
description: 从指定 PPTX 模板新建学术汇报，或按对象局部修改已有稿的文字、表格和内嵌图表并核验。
---
# 学术汇报改稿清单
## 先锁范围
- 通读 /input/case.json、task.md、工单和附件，有 environment/resources.yaml 则核对字体与导出器。
- 抄下实际 case_id、output_contract、听众、页数、时长、语言和允许改动的对象。
- /input 只读，草稿放 /app/work，交付到 /app/output，64 轮或 900 秒内给复核留时间。
- 按原件逐页记录站点、时段、分母、单位与页表位置，保留互相矛盾的证据。
- 精修选 revise，禁止重建原稿或用新形状盖住旧内容。
- 新建选 compose，直接沿用目标版式，先确认模板中的样页允许替换。
- 先解压查看 presentation.xml 及关系表，用播放次序编号，隐藏页也计入。
- 确认包级关系、形状树、版式到母版均真实存在。禁止把测试 XML 片段当作成稿。
- 每页只讲一个可验证的发现，备注补条件与衔接，按听众试讲计时。
- 首屏不得出现 case_id，检查图内标签和备注是否泄漏工单信息。

## 无配置入口
在包根执行，默认读 /input，自动清单写入工作区。
```sh
python3 -B scripts/slide_suture.py --auto
python3 -B scripts/part_witness.py /app/work/suture.json /input /app/output
python3 -B scripts/flight_io.py /input /app/output
```
- 本地可给 `--input 原料目录 --work 工作目录 --output 交付目录`。
- 自动识别真实 PPTX、明确页码和替换对，例如“第 1 页将‘298 K’改为‘299 K’”。
- 多份源稿、原文命中多处或仅有笼统美化目标时，按证据明确对象再动稿。
- 先用 `python3 -B scripts/part_witness.py inspect air.pptx` 读页码和形状 ID。
- 单步改文字用 `python3 -B scripts/slide_suture.py replace air.pptx new.pptx 1 2 "298 K" "299 K"`。
- 单步改图用 `python3 -B scripts/slide_suture.py chart air.pptx new.pptx 1 4 1 2 -7`。
- 整页清理用 `python3 -B scripts/slide_suture.py strip-autofit air.pptx new.pptx 1`。
- 单步写工作区新文件，再执行 `python3 -B scripts/part_witness.py verify air.pptx new.pptx --changed 1`。
- 可从 slide_suture 导入 `replace_text_preserve_runs(element, old, new, font)` 和 `strip_autofit(root)`。
- `sync_chart_and_workbook(pkg, page, shape, series, point, value)` 直接修改 packets 读取的部件字典。
- 从 part_witness 导入 `verify_untouched_slides_sha256(before, after, changed=(), order=None)`。
- 包根用 `from scripts import part_witness, flight_io`，纯函数 `part_witness.digest(data)` 计算字节摘要，`flight_io.resolve_output_targets(case, out, defaults)` 解析产物名。
## 需定向补充时使用 /app/work/suture.json
- 根键 basis 是相对输入目录的 PPTX 文件名，route 指定模式，leaves 是页清单。
- file 默认 talk.pptx，east 可指定可用的中文字体，bind 将原合同字段指向实际结果键。
- 精修例 `{"basis":"air.pptx","page":2,"shape":7,"seek":"8 K","put":"9 K"}`，多项改用 edits 数组。
- 页面条目加 evidence 记录出处与理由，at 从 1 起，shape 取 cNvPr 的 id。
- 删页或调序在根部加 `"order":[3,1]`，表示仅保留原第 3、1 页，并按此顺序呈现。
- 省略 order 保留全部页。纯重排可用空 leaves；所有修改仍按原页号定位。
- 先查自定义放映与跨页跳转。禁止删除仍被引用的页，不可重定向到其他结论。
- 表格修改在同一操作加 cell 数组，顺序为行、列，从 1 起，先检查合并格。
- 图值操作例 `{"shape":9,"series":1,"point":2,"value":-0.8}`，按系列和数据点顺序计数。
- 只对连续行列的数值缓存和内嵌工作簿同步写值，外链与公式单独核实。
- 负柱保留系列颜色。复核数值缓存、工作表地址与单位，防止共享图表波及锁定页。
- 修改段内唯一短语，跨 run 保留粗体颜色，禁止跨换行和 a:fld 页码域。
- 新建例 `{"basis":"base.pptx","route":"compose","leaves":[{"at":1,"layout":3,"slots":[{"idx":0,"words":"气溶胶观测"}]}]}`
- layout 对应 slideLayout 数字后缀，idx 取该版式 ph 的原索引，省略值按 0。
- 仅填真实文字槽位，遇媒体或复杂引用先在工作副本中确认关系与来源。
- 未动页存在空槽时先确定清理授权，授权后把该页列入清单并给空 patches。
- 文字框关闭自动伸缩只限授权对象。空 patches 表示授权清理该页的空槽及伸缩。

## 执行与回读
- 从包目录运行，两个脚本均可依次传清单路径、输入目录、输出目录。
- `python3 -B scripts/slide_suture.py` 先写 partial，导出后自动回读。
- `python3 -B scripts/part_witness.py` 另起进程核对成稿与原始页签名。
- `python3 -B scripts/flight_io.py /input /app/output` 核实合同产物和 all_present。
- 配置与案例可读 UTF-8 或 UTF-16，保留中英文、单位、上下标和负号。
- 检查未改页 XML、母版、版式和主题的 SHA-256，任何漂移都须查明。
- 打开成稿核对表格、图表数据编辑窗、字体和动态页码，确认已删空占位。
- 导出用隔离的 LibreOffice 配置，在工作区保存与成稿哈希关联的 PDF。
- 合同要求交付 PDF 时另设 pdf 文件名；不得将旧导出物用于新版本。
- preview 记录边缘墨色、文字边界和可疑重叠，放大复查裁切、字体、负号和单位。
- 缺导出器时仅做结构回读并说明；缺 PyMuPDF 时明确未验像素，必需 PDF 缺失保留 partial。
- 核对 versions/ 两端版本、change_log.md 和 content_map.json 的来源及页序。
- 严守 allowed_files，未获许可的版本、日志、复跑脚本与映射留在工作区。
- old_to_new 用原页号查去向，null 表示删除。超链接目标与动态域须保持原样。
- `sh reproduce.sh "$S"` 可复跑，S 指向本包 scripts 目录，之后可传输入、工作、输出目录。
- 可绑定 presentation、revision、page_total、changes、history、ledger 等实际值。
- 对照原合同补齐嵌套类型、逐条依据和已核验路径，未决字段保留 partial，主命令返回 2。
- 同源修订失败自动恢复上版文件，查 delivery_audit.restored 与原因，原件变化须另复核。
- 自测用 `python3 -B -m unittest discover -s tests -v`。
