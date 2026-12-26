# 模板与投影复查

## 从模板选择页面

先查 sky_frame.json 的 extent_emu 确认画幅，再看深浅背景、字体缺失和装饰位置。missing_fonts 为 null 表示无法枚举系统字体，须在投影端复看。skin 确定目标模板，seed_deck 标明起始稿，seed_leaf 绑定要改编的原始页。原稿里的图值、旧论点和原引用都需重新核当前论文本身。查 flight_changes.csv 记录的对应关系，分别看替换页和新页。优先按起始页同名版式重新编排，目标模板缺少同名版式时按页面角色匹配。脚本保留改编关系，实际内容由清单重建。原稿每个形状、动画、既有讲稿不会自动随页继承，必要内容须纳入清单。

|flow_shape|适用证据|主要检查|
|---|---|---|
|crosswind|单幅图配简短解释|图例与文字留有独立区域|
|cloudbank|横向剖面或时间序列|宽图置顶，连续横轴和轴名完整|
|twin_sounding|同一物理页的两个观测面板|crop 与 peer_crop 各有明确的可见范围，方向一致|
|peak_reading|可见的核心读数|peak_text 与原文的有效数字、单位和适用条件一致|

需要同页强调观测量与证据时，将结论写入 point，顶部 kpi 填一至三条带单位的实测读数，左侧 facts 给出比较方向、观测条件与局限。右侧只选 bars、grid 或 crop 中的一项。用四段 speech 分别写衔接、解读、边界和问答，避免把图内数字逐个照念。

## 论文真图与原生对象

自动裁图先用 PDF 的物理页与 cite 搜索题注。在未旋转坐标中核对水平重叠和上下间距，再映射到显示方向。两栏题注有歧义、矢量路径没有可定位图像，或图题与面板分开时，给出显示页矩形。crop 的四项依次是左、上、右、下，均为 0 至 1 的比例，左小于右，上小于下。裁图留足刻度、误差棒、图例和面板字母，撤销整页旋转后按 300 DPI 采样，实际打印前放大检查。不能将低分辨率源图按更高采样率输出后宣称增加了细节。

原生柱图要求 levels 与 values 等长且分组唯一，unit 来自原始引文。负柱保持系列色，检查 invertIfNegative 为 0、轴穿过零点，不能因类别跨轴而遮挡组名。独立复核既查图表缓存也查工作簿数据。原生表 grid 为 2–8 行、至多 6 列的等宽字符串矩阵，原文逐行证据、单位和组序均须一致。

## 模板保护与真实投影

母版、版式、主题与其关系文件需要逐一比对 SHA-256。不允许重序列化已锁定部件。若模板本身含禁止的自动缩放标记，先明确冲突。可按实际文件名运行下列副本检查，工具不会就地修改输入。

```sh
S=/skills/weekly-skill
python3 -B "$S/scripts/talk_lens.py" polish_and_audit_deck /app/output/talk.pptx /input/template.pptx /app/work/recheck
python3 -B "$S/scripts/talk_lens.py" /app/work/talk.json /input /app/work /app/output
python3 -B "$S/scripts/flight_io.py" /input /app/output --work /app/work
```

先查缩放清理结果、模板部件摘要与画幅边界，再打开 proof.pdf 和逐页图查看实际字体替代、图片裁切、遮挡和标签。没有 soffice 时只凭线框无法证明投影可读。在 warnings 中说明缺少的工具，合同要求 PDF 时仍需补齐。真实演练时把逐页讲稿与投影并排阅读，核查坐标、限定语、单位和讲述时间。

## 复跑与版本

公开目录默认包含来源与模板画像、逐页证据、改动清单、讲稿和复跑器。白名单受限时从工作区取未许可文件。保留原始材料的目录结构，在新的工作和输出目录执行复跑，比较科学内容和模板指纹。例如可在前述同一 shell 运行 `python3 -B /app/output/reproduce.py --skill-dir "$S" --input /input --work /app/second-work --output /app/second-out`。若前一版已完成且来源未变，后续改坏的版本恢复时须复查 delivery_audit.restored。不要把有恢复记录的失败尝试当作新版本签收。
