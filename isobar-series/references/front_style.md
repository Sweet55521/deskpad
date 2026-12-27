# 既有图件的样式、几何与文字复核

## 色板与透明度

五个既有角色的默认 RGB 依次为 title #173858、label #24384A、node #C6E2F2、edge #24668A 和 accent #D55E00。title 是标题，label 是普通标签，node 是普通图元，edge 表示连线，accent 仅在有科学理由时用于强调。连线样式与对象数值相互独立。气象图上依颜色分级的变量不应直接套用节点统一色，应先将此类科学颜色图例与普通示意图分离。

支持 148 个 CSS 命名色及其大小写、三至八位常见十六进制格式、RGB、RGBA、HSL 与 HSLA。HSL 色相按角度循环，饱和度、明度用百分数。透明度支持小数和百分数。按十进制数合成取得有效不透明度。

对原始颜色 alpha 为 0.8、fill-opacity 为 0.5、元素 opacity 为 0.25、父组 opacity 为 0.5、目标角色颜色 alpha 为 0.5 的卡片，结果是 0.025。颜色透明度与通道透明度写回 fill-opacity 或 stroke-opacity，元素与祖先的 opacity 留在原层级。组透明度不能再次烘进所有子节点。

## 系列站点的颜色与线宽

以近岸站和采样管为例，style.json 可以写成下列形式。

```json
{
  "palette": ["#0072B2", "#D55E00", "#009E73"],
  "font_family": "Arial",
  "font_sizes": {"label": 16, "title": 22},
  "text_color": "#172F40",
  "connector_color": "#35485A",
  "stroke_width": 1.5,
  "connector_width": 3,
  "corner_radius": 7,
  "identity_colors": {"coast": "#0072B2"},
  "color_remapping": {"#abc": "#228844"},
  "effect_colors": {"activation": "#12745C", "inhibition": "#AA3840"}
}
```

有序色板保存在 palette_list，首色给 node，次色给 accent。字典可在五个角色以外增加仪器或站点色名，扩展值归入 extra_palette。所有色值都要可解析，即使本批未用到该档。font_family 对应 face，单个 font_size 设置标签字号，font_sizes 和 sizes 可分设标题、标签。未另指定标题色时，text_color 同时供标题和正文使用。connector_color 设置边线色。

普通站点按以下次序定色。
1. 查 identity_colors、class_colors、role_colors。按 id、data-node、data-slot、独立类名或 data-role 匹配，适合锁定关键仪器。
2. 按原稿级联后的通道色查 color_remapping 或 color_map。简写十六进制、RGB 和命名色先统一为六位 RGB。原色透明度仍参加相乘。
3. 查 data-role，card 按 node 处理。data-slot 或 data-index 从零开始索引有序色板，超出长度时循环。具名角色也可引用扩展色。
4. 使用数组且未指定色号时，依次取 data-node、id、排序后的类名组合。身份字符串的 SHA-256 整数对色板长度取余，因此换图、调换处理次序或只增补 C 图都不会改变相同身份的颜色。有限色板可能重色，需要区分的站点请显式指定。没有身份时回到 node。

促进、抑制边按 data-effect 选 effect_colors。箭头跟随连线，保留填充、空心和描边形态。同一 marker 若要承担两种不同颜色，请在原稿中分成两个定义。卡片上原有描边与填色分开核验。若原色 alpha 为 0.5、fill-opacity 为 0.4，目标色不透明，则写回 0.2。再乘元素 0.75 与父组 0.8，台账有效值为 0.12。

## 选择器与视觉角色

旧样式先读取标签、类、id、属性选择器（如 `[data-role="node"]`、`rect[data-slot="0"]`）、简单后代和直接子选择器，将常用 font 简写展开为字号、字体、字重等声明，按 !important、行内声明、选择器特异性、同级声明次序计算胜出值。展开 :root 和祖先上的自定义变量，冻结呈现属性后移除旧 style 区块。未解析变量、循环引用和复杂选择器须先清理原稿。脚本不实现浏览器的全部 CSS 和交互伪类。

原始 data-role 优先。无标签文字在同图中按视觉层级分组，最高一级达到较小字号的 1.2 倍时作为标题。只有一个级别且字号达到 20 时也可认作标题。明确标为标题的孤立小字不会拉低其余标签的基准。嵌套 tspan 继承父文字的最终字号和字体，保留各片段的位置及粗细信息。有复杂的化学排版和上下标偏移时须看预览。

terms.csv 忽略空白行，允许附注列。首个非空行按列名识别 variant/preferred、from/to、old/new、source/target、before/after、alias/standard、raw/canonical，英文不分大小写。中文支持原词/新词、原词/目标词、原术语/统一术语、原文/译文、旧名/新名、原词/定稿。表头可调换列序，无表头时读前两列。缺词和同一原词的冲突定稿都会阻断。

匹配边界包括希腊字母、上下标数字和离子正负号。CO 可在“CO 10 mg”中独立命中，CO2、CO₂、CO²⁺、COD 和带下标 tspan 的 CO₂ 均完整保留。将同一 text 下的文本、嵌套片段和尾文按阅读顺序拼合，在原串上匹配最长词，替换后保留节点。若给出 Fog → Mist、Mist → Haze，原图中的 Fog 只会生成 Mist。复核器另用从左至右逐位查词的方式重算目标串和次数。分属不同 text 的原词不会跨块匹配。

## 线条、背景与空间判定

stroke 或 stroke_width 控制原有描边，默认 2 个用户单位。connector_width 单独控制连线，省略时沿用 stroke。cloud_radius 控制卡片圆角，默认 8，取值不超过框的较短边一半。surface_albedo 指定统一底色。未设时优先读取系列首个已有底层画布矩形，找不到则用白色。补底色时保留开头的 defs、标题、注释和定义，再把画布层放进首个可见图元之前。

检查变换后的外接框，支持平移、缩放、矩阵及旋转。常见长度按每英寸 96 px 换算，支持 px、pt、pc、mm、cm、in。文字按全角与半角字符估宽。路径支持 M/L/H/V/C/Q/S/T/A/Z 和相对写法。平滑段按上段控制点反射，弧段按实际扫角求极值。复核按几何包络估计，遇到曲线给出复看提示，确实越界时仍报裁切。标题和卡片内的文字允许被背景框完全包住，图标与文字即使完全包含也算碰撞。复杂曲线、细小角标和跨行 tspan 的实际轮廓仍需用目标阅读器复看。

读 isobar_watch.csv 的对象编号、术语、标记和有效透明度，结合 isobar_index.json 的渲染引擎、像素摘要及图稿 SHA-256 复查。PNG 压缩差异不影响像素核验，实际改动任一像素则失配。
