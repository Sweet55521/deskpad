# flux-inference · 观测数据的统计推断与复算

用一份 CSV、TSV 或 SQLite 快照比较组别、核对配对变化、分析分类事件、估计相关或拟合线性回归。先看原始列与样本流，再读带单位的估计和敏感性结果。`case.json` 的 `output_contract` 优先于默认报告格式。

## 安装与试跑

激活 Python（3.10 或更新版本）环境后，在本包根目录执行以下命令。描述统计可仅用标准库，推断、演示和全量自测需要 NumPy 与 SciPy。

```sh
python3 -B -m pip install numpy scipy
python3 -B examples/minimal-demo/run_demo.py
python3 -B -m unittest discover -s tests -v
```

[合成示例](examples/minimal-demo/README.md) 在系统临时目录分别生成科研报告和严格键值报告，逐项复算后清理。脚本不下载数据。

## 换成自己的数据

1. 将 `case.json`、一份主表和可选的 `task.md` 放入 `/input`。从 [示例合同](examples/minimal-demo/case.json) 起步，修改 `case_id`、`analysis.measure`、`unit` 与 `route`。
2. 多张表须指定 `analysis.dataset`，数据库还可指定 `db_table`。用 `factor`、`sequence` 固定组列和方向，用 `id` 标出唯一观测键。配对、事件和回归配置见[方法与契约](references/methods_and_contract.md)。
3. 输入目录、工作目录和交付目录互不嵌套。使用本次任务专属的空输出目录。下列命令依次运行、从原表复算、核验文件指纹。

```sh
python3 -B scripts/contrast_lab.py --auto --input /input --work /app/work --output /app/output
python3 -B scripts/estimate_replay.py /app/work/hypothesis.json /input /app/output
python3 -B scripts/flight_io.py --input /input --work /app/work --output /app/output
```

## 命令与退出码速查

| 入口 | 用途 | 退出码 |
|---|---|---|
| `python3 -B scripts/contrast_lab.py --auto` | 自动识别并保存 `work/hypothesis.json`，分析并复算 | `0` 完成，`2` 失败或有未决项 |
| `python3 -B scripts/contrast_lab.py /app/work/hypothesis.json /input /app/output` | 按已有方案运行，工作目录为方案所在目录 | 同上 |
| `python3 -B scripts/estimate_replay.py` | 在默认路径重读方案与原件 | `0` 一致，`1` 复算失败，`2` 参数错误 |
| `python3 -B scripts/flight_io.py` | 复核默认目录的合同、原件与交付清单 | `0` 完整，`2` 未通过 |

`allowed_files` 仅列 `stats.json` 和 `report.md` 时，`result.json` 与账本都在 `/app/work`。复核时须保留工作目录。先查回执 `status` 和 `uncertainty`，再依据 `ledgers` 检查排除记录。严格键值报告只含同名数值行，统计解释留在工作回执。详见[评审路线](REVIEWER_GUIDE.md)。
