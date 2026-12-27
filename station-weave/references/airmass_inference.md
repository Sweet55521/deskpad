# 预设推断、方向与成员范围

在 station_sounding.json 的 soundings 中，每项用 sounding_id 给出唯一的字母、数字、短横线或下划线标识，wind_test 给出方法。推断需要 SciPy。仅做描述时移除该数组，检查全部合格成员及其组内四分位筛查结果。

|wind_test|研究对象与方法|核心量|
|---|---|---|
|crosswind_welch|独立两组，允许方差不同|Welch t、均值差、Satterthwaite 自由度区间|
|crosswind_pooled|独立、可假定方差相同的两组|合并方差 t、均值差及区间|
|crosswind_rank|两独立样本分布差异|双侧 Mann–Whitney U，渐近校正|
|sector_welch、sector_pooled、sector_rank|至少三个有变异的组|Welch 方差分析、经典单因素方差分析、Kruskal–Wallis|
|twin_t、twin_signed|按对象键的双时点观测|配对 t、Wilcoxon 符号秩|
|coflow_pearson、coflow_spearman|同一对象的两个连续变量|Pearson 线性相关、Spearman 秩相关及双侧 p|
|windline_ols|含截距的一元线性回归|截距、斜率、斜率区间、残差、杠杆及再拟合|
|occurrence_fisher、occurrence_chi|两组二分类事件|双侧 Fisher 精确或不作连续性校正的 Pearson 卡方|

## 独立比较

通过 airmass_order 提供组序，未列出的组会记录排除原因。未给顺序时按组名排序。各对按前组减后组报告均值差、原单位 95% 区间、合并标准差归一的 Cohen d 和小样本校正 Hedges g。等方差方法采用合并方差区间，其余独立比较采用 Welch 区间。秩检验的目标不同，报告中的均值差区间仅描述原单位差异，不能解释成秩统计量的区间。

多组比较先看总体，再看所有组对。对同一总体检验的 m 个双侧 p 从小到大排序，依次乘 m、m−1 等系数，取累计最大值并截于 1，随后按原组序还原。不同研究问题之间的校正须另行预设。组内样本不足、标准化尺度退化时保留停估原因。

## 复测与连续关联

同表例 `{"sounding_id":"dawn","wind_test":"twin_t","airmatch":"noon"}`。异表可将 airmatch 改成 `{"file":"return.csv","key":"station","read":"ozone"}`。两个清单按键各自去重和质控，配对仅取交集。单侧有效键仍贡献该侧的边缘均值，不能出现在配对点图。完整配对均值差按复测减首测计算，区间按差值样本标准误和 n−1 自由度求得。Wilcoxon 检验差值秩，要求有意义的对称差值解释。

关联模型中 airmatch 是自变量 x，主读数是 y。OLS 输出的 gap 为斜率，单位是主读数单位除以自变量单位。残差为 y 减拟合值。杠杆 hᵢ = 1/n + (xᵢ−均值)²/离差平方和，大于 4/n 的行另做排除重拟合。重拟合不足三个观测或完全拟合时保留原因。相关和回归均不自动解决时间相关、空间分层或混杂。

## 事件和图件

事件列需用两个不同的有限数值编码，event_mark 默认 1。按组序写出事件与非事件计数 (a,b)、(c,d)。OR = ad/bc，RD = a/(a+b) − c/(c+d)。分母为零时 OR 不可估，不擅自加常数。最小期望频数低于五时卡方近似停估，应按预设设计决定是否改用 Fisher。空边际、只有一种事件或非二乘二资料停止推断。

每个推断的 station_readings 将键映射到组、主读数和配对读数，left_at_station 登记未纳入键。station_passage.csv 逐项列举它们。第一项使用主图名，后续图按编号分开，圈点的 data-station 对应实际键。重合点保留各自元素。总体描述图另列全部合格观测与敏感性均值，并注明总体口径。
