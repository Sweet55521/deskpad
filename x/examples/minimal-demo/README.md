在本包根目录运行 `python3 -B examples/minimal-demo/run_demo.py`。脚本复制 `case.json` 与 `ridge_flux.csv` 到系统临时目录，先读列画像，再绘制两区均值与 95% 置信区间、风速回归带。它检查实际 Welch 检验、显著性括号与子图标识，在另一个空目录复跑并核对表格、图注和报告。退出时清理所有运行产物。
