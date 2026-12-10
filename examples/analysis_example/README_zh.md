# Annotation Reviewer 分析统计示例

示例读取保存的 SQLite 标注、普通 CSV，或带对应配套 JSON 的注册 CSV。示例生成器只使用合成数据。

## 安装与运行

从对应 Reviewer 发行版获取 `AnnotationReviewer-analysis-example.zip`。解压后进入 `analysis_example`。也可从公开试用仓库对应的发行标签复制完整的 `examples/analysis_example`。在 Python 3.11 或更新版本的独立环境中执行。

```bash
python -m pip install ./backend -r requirements.txt
python generate_demo.py
python demo_geometry.py
python analyze_samples.py --workers 1
python aggregate_statistics.py
python analyze_samples.py --workers 2
python aggregate_statistics.py
python -m pytest -q
```

`backend/pyproject.toml` 是 Python 后端的构建配置，列出安装包信息、支持的 Python 版本和依赖。若已下载同一发行版的 `.whl`，用 `python -m pip install "已下载的实际文件路径.whl" -r requirements.txt` 替换第一条。wheel 安装共享几何和源画面时钟模块，导入名为 `ar_analysis_geometry`。需要自行打包时，在示例目录运行 `python -m pip wheel --no-deps ./backend --wheel-dir wheels`。示例脚本始终随 Reviewer 发行。

Windows 安装后也可运行 `run_all.bat`。每次分析会打印一个新的 `output/run_*/` 目录。汇总默认取最近一轮，可以用 `--run-dir` 指定路径。样本失败会记入 `run_manifest.json`，修正后重新运行该批次。

## 核对结果

| 合成案例 | 核对项 |
| --- | --- |
| `demo_pause` | 像素轨迹先停驻后移动，配套文件提供合成时钟证据。 |
| `demo_gap` | 第 5 帧补点，第 9–11 帧保持断开。路程 28 px、时长 0.7 s、均速 40 px/s。 |
| `demo_geometry` | 使用保存的 Scale、Camera 和 Origin。8 个位置中纳入 6 个，3 步共 11 cm、0.20 s、均速 55 cm/s。另可核对参考点、VFR PTS 和可见面积 384 cm²、测量域内面积 168 cm²。 |
| `demo_ruler` | 沿尺一维路程 3 cm、反向 1 次，时长和速度留空。 |

可运行 `python demo_geometry.py --input inputs/demo_geometry.csv` 核对同一几何案例的注册 CSV。自备输入时，`boutlist.csv` 每行指定一个样本，相关路径以该清单所在目录为基准。文件用途、读取规则、指标适用条件及统计分母见[分析指南](ANALYSIS_GUIDE_zh.md)。 [English quick start](README.md)
