---
name: aerosol-talk
description: 将大气观测论文和学术附件编成可追溯的 PPTX 汇报，匹配指定模板或起始稿，核实图文来源、推导、讲稿、时间与实际投影。
---
# 从论文证据组织学术汇报

先回答听众关心的科学问题，再为每个结论选证据、确定版式和解读顺序。
容器安装点为 /skills/weekly-skill，当前工作目录可为 /app。本地测试把 S 改为本包根目录。

```sh
S=/skills/weekly-skill
python3 -B "$S/scripts/claim_stage.py" transect --input /input --work /app/work
python3 -B "$S/scripts/claim_stage.py" --auto --input /input --work /app/work --output /app/output
python3 -B "$S/scripts/talk_lens.py" /app/work/talk.json /input /app/work /app/output
python3 -B "$S/scripts/flight_io.py" /input /app/output --work /app/work
```

## 工时与输入
- 最多 64 轮 / 900 秒。前 8 轮或 120 秒明确来源、研究问题、听众、语言、页数与演讲时长。
- 第 9–30 轮查图、整理证据、划分页序并完成首稿，累计不超过 450 秒。
- 第 31–50 轮完成讲稿、图表回读和实投修订，累计不超过 730 秒。
- 最后 14 轮、170 秒给独立复核和交付检查。不要用重复试探耗完渲染时间。
- 读取 /input/case.json、task.md、所需附件与可选 environment/resources.yaml。原件始终只读。
- 工作资料进 /app/work。新稿和证据进 /app/output。两个目录应与输入目录分开。
- 需要 python-pptx 生成原生对象，PyMuPDF 处理 PDF 与截图，LibreOffice 的 soffice 负责投影导出。

## 阶段一　按物理页建立证据索引
- 执行命令块中的 transect，核对 column_air.json 记录的文件指纹、物理页、原文和图表题注。
- 多源时在 case 指定 paper 的相对路径，避免把任务、附录或上一版讲稿误当论文。
- PDF 页码按文件顺序从 1 起算，印刷编号另核。纯文本以换页符分隔物理页。
- 对照正文和题注，逐项保留站号、观测时段、样本量、有效位数、不等号、负号、条件与单位。
- 摘录只取连续原文，不能将跨页片段拼成论文原句。可读文字不足时先核准文字层。

## 阶段二　核查模板与起始稿
- 在 skin 声明 PPTX 或 POTX 模板。核对原模板画幅及 sky_frame.json 的明暗背景、装饰范围与字体。
- 先分清原稿内容和目标模板。若有起始稿，在 seed_deck 指明文件，在对应页给 seed_leaf。
- 按原页版式和已核实的清单重新编排内容。查 flight_changes.csv 确认新增、改编和未选用页。
- 封面不得出现内部 case_id。机构标识、页眉页脚和模板装饰不可覆盖。
- 母版、版式、主题的 XML 与 .rels 按模板原始字节核查 SHA-256。全稿排查两种自动缩放标记。
- 遇到锁定区自带自动缩放的冲突，明确保留原始材料和冲突依据。

## 阶段三　写逐页论点和互补讲稿
- 自动入口根据真实论文和任务生成 /app/work/talk.json。多份同类附件或复杂推导请先确认清单。
- 可从 [逐页草稿](plume_course.json) 修改 paper、skin、seconds 和 slides，保存为工作区 talk.json。
- 改过清单后运行 `python3 -B "$S/scripts/claim_stage.py" /app/work/talk.json /input /app/work /app/output`。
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
- peak_reading 用 peak_text 突出核心读数。说明适用条件，避免让单个代表值冒充整组分布。
- 论文真图用 crop。可选 auto 或显示页归一化的左、上、右、下四坐标。双图另给 peer_crop。
- 自动定位先核实同栏下方题注，旋转页转入显示方向。保持图号、轴名、图例、误差棒和原始比例。
- bars 原生柱图使用 levels、values、unit，逐组绑定引文。负柱保留系列色，核查零点轴。
- grid 原生表格首行写表头，数据行须能从引文逐项核对。每页只承载一组主图表。
- 多源实验若分母或校准不同，须在讲稿中说明可比性边界。相关关系不得写成因果结论。

## 阶段四　从磁盘独立验收
- 先打开成稿，再分别核对 briefing.md、幻灯片备注和每页时间。表格与科学术语应可直接选中。
- 打开 plume_links.json 查来源、定位、摘录、限定语及结论。回查推导的原始量与计算方向。
- 用命令块的 talk_lens.py 重读原文和成稿，复查标题、图像、原生表、图表缓存、内嵌工作簿与备注。
- 查实际渲染的 proof.pdf 和逐页图，确认无空白、越界、遮挡、缺字或负柱反色。
- 对照 plume_brief.md 与 flight_changes.csv 查排版和科学证据，修订后再独立核验。
- 用 flight_io.py 核对输入、公开产物、合同和回执。all_present 表示必填项齐全，另查 status 和 uncertainty。
- 已验收成品遇到改坏的后续版本时，核对 delivery_audit.restored 与上版文件指纹。
- 退出码 0 表示本步通过。退出码 2 时先排除实际缺口，禁止补造数字。详见 [投影与交付](references/sky_projection.md)。

|故障|核查和处理|
|---|---|
|论文加密、文字层为空或页数不足|取得可读来源，核对物理页，禁止从任务说明编造结果|
|同栏题注有歧义|按显示页明确指定矩形并检查轴线及图例|
|缺 python-pptx、模板或目标字体|保留可取得的索引与核验记录，补齐对应依赖|
|缺导出器或只做线框检查|保留 partial，不宣称已查看投影|
|稿件和原文不一致|查组名、单位、引文、备注和配速，核查推导后重新生成|

## 合同特例
- 常规任务交付完整成稿、讲稿、来源记录、改动表、说明、复跑器与回执。仅在 allowed_files 限制时分流未许可文件到工作区。
- 按合同指定的相对文件名交付，未获许可的 result.json 留在工作区。已有口头稿字符串和原位置参数仍可用。
