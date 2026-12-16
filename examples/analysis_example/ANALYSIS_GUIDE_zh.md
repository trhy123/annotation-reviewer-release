# 将分析示例接入自己的项目

[快速入门](README_zh.md) · [English](ANALYSIS_GUIDE.md)

先按快速入门生成合成样本。手册第 16 章说明指标定义、适用条件与统计设计。本指南介绍如何把示例接入自己的脚本。

## 读取单个样本

使用 Python 3.11 或更高版本，在示例目录运行 `python -m pip install -r requirements.txt`，然后在同一目录执行以下代码。

```python
from pathlib import Path
from utils import load_trajectory
from utils.backend import backend_provenance

rows = load_trajectory(Path("inputs/demo_geometry.sqlite"))
print(backend_provenance()["sha256"])
print(rows.attrs["time_available"], rows.attrs["time_verified"])
print(rows[["frame", "track_id", "analysis_time_s"]].head())
```

- `utils/readers.py` 支持 SQLite、普通 CSV，以及注册 CSV 和对应的元数据 JSON。成对文件用 `load_trajectory(csv_path, metadata_path)` 读取，两者应来自同一次保存。读取器直接应用已保存的 Camera、Scale、Origin 和参考点，不重新拟合。常规分析无需原视频。
- 先看坐标约定，再选字段和阈值。像素、平面厘米和沿尺一维距离分开处理。筛选过程中保留质量标记和测量域排除信息。`demo_geometry.py` 用独立设定的真值检查可纳入的位置、距离、时长和面积。
- 当 `time_available` 为真时使用 `analysis_time_s`。`time_verified` 表示时间依据是否已核实。只有正值 FPS 时可按原速恒定帧率估算。PTS 描述播放时间，保存的实验时间映射用于换算变速。缺少可用时间时仍保留空间和帧级结果。

## 批处理与汇总

在 `boutlist.csv` 中为每个样本填写唯一编号和相对于清单的标注路径。注册 CSV 另填元数据路径。起止帧均包含在窗口内。按样本需要填写 `confirmed_fps`、`frame_origin`、`time_evidence` 和 `fps_override_reason`。从样本清单核对实际采用的时钟及覆盖记录。

```bash
python analyze_samples.py --manifest boutlist.csv --config analysis_config.json --workers 2
python aggregate_statistics.py
```

排查单个问题时可用 `--workers 1`。汇总指定批次时，在统计命令后加 `--run-dir` 和分析程序打印的路径。核对 `statistics/status.json` 的计划与实际纳入样本数。批次不完整时，可显式加 `--allow-partial` 汇总成功样本，并报告遗漏。对照 `track_summaries.csv`、`sample_means.csv`、`descriptive_summary.csv` 的汇总层级，再确定推断统计的独立单位。

## 维护项目副本

把项目入口、配置和研究专用指标放在 `utils/` 外。复制完整的 `utils/` 和依赖清单。更新时整体替换此目录，按清单补齐变动的依赖，再跑合成测试。`utils/_release.json` 记录接口版本和模块哈希，每次分析应保留返回的指纹。独立 wheel 供直接导入 `ar_analysis_geometry` 的程序选用。
