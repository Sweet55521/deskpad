---
name: aerosol-talk
description: 将大气观测论文和学术附件编成可追溯的 PPTX 汇报，匹配指定模板或起始稿，核实图文来源、推导、讲稿、时间与实际投影。
---
# 从论文证据组织学术汇报

先回答听众关心的科学问题，再为每个结论选证据、确定版式和解读顺序。

## 1. 只读盘点论文与模板
```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/claim_stage.py" digest --input /input --work /app/work
```
- 先通读 /input/task.md 与 /app/work/digest.md，对照原件写出精修方案 /app/work/talk.json，确认内容完整后再运行 build。
**严禁直接拿未精修的 starter 交卷！必须完整阅读 `/input/task.md`、`/input/case.json` 与源数据/论文/原稿，将真实研究结论、定量证据、清洗/检验口径或逐处 PPT 修订指令写入 `/app/work/talk.json`！**
- 本步仅写 /app/work，digest.md 只摘录任务，不能代替全文。
- 对照听众和时间要求选取论文结论，逐页补齐证据、位置、限定条件和讲稿。不得把自动摘录当成结论。
- 原件和任务附件只读。需要 python-pptx 创建演示稿，PyMuPDF 读取 PDF，LibreOffice 可选。

### 原文与模板
- 多源时在 case 指定 paper 的相对路径，避免把任务、附录或上一版讲稿误当论文。
- PDF 页码按文件顺序从 1 起算，印刷编号另核。纯文本以换页符分隔物理页。
- 对照正文和题注，逐项保留站号、观测时段、样本量、有效位数、不等号、负号、条件与单位。
- 按物理页核实连续引文。PDF 断行或词内连字符经归一后吻合时写入 warnings，数值、量纲、正负号或观测条件变化仍须返修。
- 在 skin 声明 PPTX 或 POTX 模板。核对原模板画幅及 sky_frame.json 的明暗背景、装饰范围与字体。
- 先分清原稿内容和目标模板。若有起始稿，在 seed_deck 指明文件，在对应页给 seed_leaf。
- 按原页版式和已核实的清单重新编排内容。查 flight_changes.csv 确认新增、改编和未选用页。
- 封面不得出现内部 case_id。机构标识、页眉页脚和模板装饰不可覆盖。
- 母版、版式、主题的 XML 与 .rels 按模板原始字节核查 SHA-256。全稿排查两种自动缩放标记。
- 仅原模板锁区逐字节一致的既有自动缩放记为提醒。可用 strict_autofit=true 要求锁区也无标记，任何正文自动缩放均须清除。

### 编排逐页结论
- 逐项核对页数上限和时长。按顶层配置、output_contract、constraints 的次序确认整数限制，再查任务文字。
- 在 talk.json 逐页核定 slides，字段写法参见 [逐页方案](plume_course.json)。示例数字不得带入成稿。
- 每页 point 用一句短结论。facts 最多五条，每条不超过 90 字符。科学单位、时段和方向要完整。
- leaf 指原文物理页，quote 给连续摘录，cite 给可复核的节名、图表号或页定位。
- role 为 cover、result、diagram 或 prior，分别对应封面、研究结果、示意关系和前人对照。
- 示意图明确标注 [Schematic]，不得混入实测柱图。已有方法用 credit 记录实际作者或归属。
- air_limit 填原文限定条件。confidence_band 用 direct 表示直接证据，用 derived 标出算术推导。
- 推导值另列 drift_math，逐个声明原始操作数、算式、结果与单位。不得根据图形高度猜测数值。
- speech 可分为 launch、signal、horizon、questions，分别写开场衔接、核心解读、限定过渡与问答预案。
- 各模块补充现场讲解所需的背景与边界，不照抄页面。逐页 clock 为正整数秒，和须等于 seconds。
- 依据 [科学证据与讲稿](references/column_budget.md) 检查引文、计算与配速。
- flow_shape 取 crosswind 做左右图文，cloudbank 做上图下文，twin_sounding 展示同页双图。
- 复合内容页用 point 写单句结论，标题下方用 kpi 写一至三项关键读数，左栏 facts 解释现象与适用条件。
- 右栏选 bars 原生柱图、grid 原生三线表或 crop 论文真图，搭配四段 speech。所有读数须能追溯至本页引文。
- kpi 可用字符串或字符串数组。旧版 peak_reading 与 peak_text 仍可用。
- 论文真图按 300 DPI 裁取。crop 可选 auto 或显示页归一化的左、上、右、下四坐标。双图另给 peer_crop。
- 自动定位先核实同栏下方题注，旋转页转入显示方向。保持图号、轴名、图例、误差棒和原始比例。
- bars 原生柱图使用 levels、values、unit，逐组绑定引文。负柱保留系列色，核查零点轴。
- grid 原生表格首行写表头，数据行须能从引文逐项核对。保留表头与上下边线。
- 多源实验若分母或校准不同，须在讲稿中说明可比性边界。相关关系不得写成因果结论。

## 2. 按精修后的逐页方案构建
```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/claim_stage.py" build /app/work/talk.json /input /app/work /app/output
```
- 核对成稿页数、配速、引文页与合同文件名。仅在 needs_agent_mapping 仍有缺项时用 --finalize-values 补入实算值。

## 3. 独立复核成稿与证据
```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/talk_lens.py" /app/work/talk.json /input /app/work /app/output
```
- speaker_notes.md 与逐页备注共用四段讲稿，时间写在首段。旧单段 speech 作为核心解读，其他段落提示来源、限定和问答。
- 按 evidence_map.json 的页码、对象编号、原文页、引文、限定条件和推导回查数据。每页讲稿另记 SHA-256。
- 以实际幻灯片底色检查正文、表格和原生坐标轴的 WCAG 对比度，目标至少 4.5:1。渐变与底图须按投影复核。
- 检查 result.json 中的 contrast、warnings、sources、artifacts、change_record 与 uncertainty。
- 读回原生表单元格、柱图缓存和内嵌工作簿。含负值时须保留 autoZero 交叉和低位置的分类轴标签。
- 仅对投影明确溢出的字框试缩 1 pt。未改善时恢复原始字节，按原文精简过长说明。
- 在有实投能力的环境中核查 proof.pdf 和 previews/ 下的逐页 PNG，查看边界、遮挡与缺字。
- soffice 单次转换默认 90 秒，SOFFICE_TIMEOUT 可按秒调整。缺导出器或超时仅能提供线框替代预览。
- 常规版式提醒写入 warnings[]，保持 completed、退出 0。必交件缺失、数值或证据失真须返修。
- 独立复核在临时目录渲染，不覆盖已签收的投影文件。来源、实测数值或备注漂移时须依据原件纠正。
- 公开目录遵守 allowed_files。未获许可的讲稿、复跑器及 result.json 留在工作区。
- reproduce.py 固化核定方案和输入摘要。复跑使用独立目录，避免改写正式交付件。
- 详见 [投影与交付](references/sky_projection.md)。
