# 三页观测简报改稿

在包根运行 `python3 -B examples/minimal-demo/run_demo.py`。需要 python-pptx 和 Pillow。脚本在系统临时目录生成三页演示稿，复制本目录的两份 JSON 后调用正式入口，结束时清除临时稿、导出物和回执。

原第 1 页标题中的 West 8 跨两个 Run，要求改成 West 9，原生柱形图第 2 点也要改为 9。第 2 页及其备注作废，第 3 页移到开头。每项编辑用原播放顺序编号。合同只允许交付 `presentation.pptx`。

验收依次核对探测到的图表、变更映射、保留页摘要、重开的标题和图值、输出白名单及独立验收返回的整稿摘要。成功输出含 `completed`、`{"1":2,"2":null,"3":1}`、SHA-256 和实际预览模式的 JSON。摘要随运行时生成的稿件变化。无 LibreOffice 时输出 `xml-only`。
