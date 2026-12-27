## 两个双语标签

在包根运行 `python3 -B examples/minimal-demo/run_demo.py`。只需标准库。脚本将本目录的 `case.json` 和 `terms.csv` 复制到系统临时目录，在那里动态写出 `source.svg`，再依次执行探测、编辑和独立验真。

检查 `Ozone` 跨越两个文字片段时是否保留原来的粗体，`Time` 下方是否另起一行，温度、曲线和箭头是否保留。输出目录只允许 `field.svg` 和 `checks.json`，回执留在临时工作区。成功时打印 `V completed` 和两项标签计数，退出后清理全部演示产物。
