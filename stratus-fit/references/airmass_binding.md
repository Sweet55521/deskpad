# 气团来源与逐页绑定

## 从旧稿迁移

在 fit.json 中以 canvas 和 prior 分别指定目标模板和原稿，路径相对 /input。逐页声明按演示文稿的实际播放顺序从 1 计。请先核定源占位符与目标版式的 p:ph/@idx，勿把它和形状的 cNvPr/@id 混淆。

```json
{
  "canvas": "template.pptx",
  "prior": "source.pptx",
  "cloud_log": [
    {"pressure_level": 1, "advection": "ice_core"},
    {"pressure_level": 2, "advection": "crosswind", "wind_slots": [
      {"sonde_idx": 0, "core_sample": "Station 012", "airmass": "Station 012 at sunset"}
    ]}
  ]
}
```

ice_core 在来源比对中锁定原文字、备注、内嵌图像、图表 XML 和工作簿。为保留主题锁及可见几何，段落字体色和框的位置仍可适配。crosswind 要求原始全文一致、两端占位符存在且唯一，目标句不得凭空增加数字、图号或单位。相同原句出现多次时先澄清，不按顺序猜测。未声明的旧稿页保留文字、备注、图像和工作簿，图表轴标色可以适配。只有声明冻结的页才对整份原生图表 XML 做字节锁定。

## 从论文直接套版

准备单一 PPTX 模板与可读 PDF。sounding 取论文相对路径，radiosonde 逐页给出原文证据和文案。pressure_level 指论文物理页，从 1 计，和印刷页眉编号无关。core_sample 应为该物理页的一段连续文字。抽取时仅折叠空白，不连接跨页残句。先查工作区 pressure_levels.json，确保两栏论文的阅读顺序和数学符号正确。

|airframe|文案和证据要求|
|---|---|
|cloudbase|heading 为封面标题，thermals 至多一条副题，封面不放内部编号|
|isopleth|一至四条指标，保留原始小数、单位和比较时段|
|front_pair、front_triad|两栏或三栏对照，同一变量应共用量纲和统计口径|
|jet_stream|二至五步，按文字顺序由左向右，方向须有原文支持|
|radar_echo|一段解读，beam_window 为可见 PDF 页的左、上、右、下坐标，单位为点。300 DPI 裁片独立重新生成并对比字节。也可改填 image 引用输入目录内的本地图件，保留原始 SHA-256|
|soundings|isobars 为等列字符串矩阵。表头索引为 0，sea_level 与 ridge 指向不同数据行。仅在原文明确基准和评价方向后设置|

每页可给 wind_note 写与标题和关键句互补的讲稿。数字核验涵盖正负号、小数、常用空气质量单位、温度、风速、指数及图表编号。语义上的因果、样本是否具代表性、罕见单位与图中图例仍须人工核原文。OCR 识别错误和跨栏错序应先修正文字层。
