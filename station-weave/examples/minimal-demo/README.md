# 海岸与内陆站点

在包根执行 `python3 -B examples/minimal-demo/run_demo.py`。本例需要 SciPy，可选 PyMuPDF。程序复制 case.json 与 demo_stations.csv 到系统临时目录，按逆序建立 SQLite 读数镜像，按键联表并执行两独立组 Welch 比较。脚本结束后会移除演示产物。

原始表有 12 行，002 在两份来源中各出现两次。直接联接会得到 14 行，按键归并后得到 11 个不同站点，剔除不合格的 010 和缺测的 011 后剩下 9 个，沿海与内陆分别为 5 和 4。005 的 50 仅从敏感性轨移除。检查两组差是否为 5.7 μg/m³。示例还从另一空目录运行生成的 reflight_stations.py，比对十三份数据、图件及报告的字节。
