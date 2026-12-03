# 输出数据分析指南

本章说明如何把保存后的标注转成可核验、可比较的分析结果。先确定问题和观察单位，再核对时基与坐标，处理身份、缺口和定位误差，最后选择能回答问题的指标。随章示例以合成轨迹演示这条流程，可作为分析项目的起点。

## 16.1 先确定问题和比较单位

同一份轨迹可以用来比较活动量、观察状态切换、描述空间利用，也可以研究个体之间何时靠近。先写下要比较的对象、对齐点和时间范围，以及什么情况算有足够的观测支持。例如，比较两组是否更活跃，可能要区分「更常移动」与「移动时更快」。这两个问题分别需要运动比例和运动时速度，再结合观测覆盖解释。

确定统计单位是动物、试次、容器还是其他独立分配处理的单位。一个标注文件可含多个 ID，单个动物也可能跨多个文件或在同一文件里分成多条轨迹。用清单记录这种对应关系，并在统计时处理同一个体的重复测量。逐帧位置和反复滑动得到的窗口用于计算轨迹特征，最终样本量按研究设计统计。

把原始记录、核验后的标注、分析配置和每次运行的输出分别保存。先用少量样本核验方法，再批量运行。保留未检出、被排除、区间太短等原因，便于区分数据不足和确实未发生的行为。

## 16.2 核对输入和分析基准

### 16.2.1 输出文件的数据结构

优先读取已核验的 SQLite 标注文件。手工追踪与模型生成后经核验的标注采用同一结构。一行表示某一帧里的一个标注，按 `frame` 对应图片，按 `track_id` 归入当前轨迹。同一帧可以含多个对象，也可能含有需要回查的同 ID 重复行。多段视频合并分析时，在项目清单中给每个片段加样本标识。字段的来源和编辑含义详见 术语、快捷操作与数据约定。

| 读取对象 | 在文件里的存储方式 |
| --- | --- |
| SQLite 标注行 | `reviewed_detections` 表的普通关系数据。核心列有 `frame`、`track_id`、`class`、`x`、`y`、`w`、`h`。`x`、`y` 是标注框中心，`w`、`h` 是宽、高，单位为原图像素。`x_cm`、`y_cm` 等列取决于实际保存的项目 |
| SQLite 元数据 | `metadata(key, value)` 表每行保存一个键，`value` 是 JSON 文本，先用 JSON 解码再取字段。`columns` 列出本次保存的列，`json_columns` 指示含 JSON 的列，`json_value_columns` 标出按 JSON 值编码的整列 |
| SQLite 事件和历史 | 事件也保存在 `events(position, event_json)`，按 `position` 排序，`metadata.info_events` 已有事件列表时直接使用该列表。历史、撤销资料和原始检测可另外存储，轨迹分析直接使用 `reviewed_detections` 中的已保存结果 |
| CSV 轨迹列 | UTF-8（可带 BOM）逗号分隔文本，首行是列名。框和轨迹字段含义与 SQLite 相同。数字需要显式转换，空单元格应按缺失处理 |
| CSV 元数据 | 当前导出将 `info_video`、`info_points`、`info_events`、`scale_calibration`、`camera_anchor_keyframes` 等已有项写成首条数据行中的 JSON 单元格，并将整份元数据写到同名的 `<文件名>.metadata.json`。两处都有同名项时，读取器以有效的内嵌项为准 |

SQLite 表结构可用 `PRAGMA table_info(reviewed_detections)` 检查。当前标注库的 `PRAGMA application_id` 是 `0x41524755`，`PRAGMA user_version` 是 `1`。分析前检查 `metadata.columns` 包含所需列，避免把空项目、未提交的结果或原始推理缓存当成标注。`_review_uid` 是保存时追踪具体行的内部身份，`_row_order` 用于同帧顺序。轨迹重建使用项目标识、`track_id` 和原始 `frame`。

元数据中常用 `info_video` 取得尺寸和 FPS，用 `info_points` 读取分析范围和标记，用 `info_events` 读取事件，用 `scale_calibration` 和 `camera_anchor_keyframes` 检查标定和相机补偿。CSV 应使用标准解析器处理 逗号、引号与 JSON 字段。简化成只含轨迹列的 CSV 后，像素位置仍可分析，其余元数据需从配套文件、视频或 Boutlist 核实。备份、交付或导出空表时一起保留配套文件。

### 16.2.2 自行编写读取和分析程序

下面使用 Python 标准库，读入一份标注并按轨迹计算像素路程、有效时长、全程平均速度。先选择核验后的文件，再决定分析帧段与时基。此例直接使用框中心，只累计帧号连续且两端位置都有效的间隔。帧号重复时先回查，再决定纳入哪条记录。文件只有一份，因此项目 ID 由文件本身确定。

```python
import csv
import json
import math
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path

TRACK_COLUMNS = ("frame", "track_id", "x", "y")
CSV_METADATA = (
    "info_video", "info_points", "info_events", "scale_calibration",
    "camera_anchor_keyframes", "annotation_reviewer_metadata",
    "manual_binding_ignored_ranges", "manual_binding_manual_only_ranges",
)

def read_annotations(filename):
    path = Path(filename)
    if path.suffix.lower() in (".sqlite", ".sqlite3", ".db"):
        uri = path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.execute("BEGIN")
            if (db.execute("PRAGMA application_id").fetchone()[0] != 0x41524755
                    or db.execute("PRAGMA user_version").fetchone()[0] != 1):
                raise ValueError("请核对标注库类型和版本")
            metadata = {
                key: json.loads(value)
                for key, value in db.execute("SELECT key, value FROM metadata")
            }
            if (metadata.get("has_reviewed") is False
                    or not set(TRACK_COLUMNS).issubset(metadata.get("columns", []))):
                raise ValueError("缺少已保存的轨迹列")
            db.row_factory = sqlite3.Row
            query = """
                SELECT frame, track_id, x, y
                FROM reviewed_detections
                ORDER BY frame, _row_order
            """
            rows = [dict(row) for row in db.execute(query)]
        return rows, metadata

    if path.suffix.lower() != ".csv":
        raise ValueError("请选择 SQLite 或 CSV 标注文件")
    sidecar = path.with_suffix(".metadata.json")
    metadata = {}
    if sidecar.exists():
        metadata = json.loads(sidecar.read_text(encoding="utf-8-sig"))
        if not isinstance(metadata, dict):
            raise ValueError("CSV 的配套元数据须为 JSON 对象")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not set(TRACK_COLUMNS).issubset(reader.fieldnames or ()):
            raise ValueError("CSV 缺少轨迹列")
        rows = list(reader)
    for key in CSV_METADATA:
        for row in rows:
            text = (row.get(key) or "").strip()
            if text:
                try:
                    metadata[key] = json.loads(text)
                except ValueError:
                    continue
                break
    return rows, metadata

def summarize_motion(rows, confirmed_fps, first_frame, last_frame):
    if not math.isfinite(confirmed_fps) or confirmed_fps <= 0:
        raise ValueError("请先确认恒定帧率")
    tracks = defaultdict(dict)
    for row in rows:
        frame = float(row["frame"])
        if not frame.is_integer() or frame < 1:
            raise ValueError("帧号须为正整数")
        frame = int(frame)
        if not first_frame <= frame <= last_frame:
            continue
        track_id = "" if row["track_id"] is None else str(row["track_id"]).strip()
        if not track_id:
            raise ValueError(f"第 {frame} 帧缺少 ID")
        track = tracks[track_id]
        if frame in track:
            raise ValueError(f"轨迹 {track_id} 在第 {frame} 帧有重复标注")
        try:
            point = (float(row["x"]), float(row["y"]))
        except (TypeError, ValueError):
            point = (math.nan, math.nan)
        track[frame] = point if all(map(math.isfinite, point)) else None

    for track_id, positions in tracks.items():
        points = sorted(positions.items())
        steps = [
            math.dist(a, b)
            for (f0, a), (f1, b) in zip(points, points[1:])
            if f1 == f0 + 1 and a is not None and b is not None
        ]
        elapsed = len(steps) / confirmed_fps
        distance = math.fsum(steps) if steps else None
        speed = distance / elapsed if steps else None
        yield track_id, elapsed, distance, speed

rows, metadata = read_annotations("inputs/demo_gap.sqlite")
# 此合成样本已确认以 10 fps 生成，计划观测区间为第 1 至 12 帧。
for result in summarize_motion(rows, confirmed_fps=10, first_frame=1, last_frame=12):
    print(result)
```

运行此例得到轨迹 `1` 的有效时长 0.5 秒、路程 20 px、平均速度 40 px/s。将输入改为 `inputs/demo_pause.csv` 可验证 CSV 读取。做自己的程序时，可先从 `info_points` 读出窗口作为候选，再用实际实验记录核验。可变帧率用对应每帧的时间戳求相邻点时间差。指标分组前保留 ID 的原始文本，合并两种来源时按项目约定核对 `1` 和 `1.0` 等写法是否指同一身份。大文件可用 SQL 选择所需列和帧区间，或逐批读取。分批累计时，为每条轨迹保存前一观测的帧号、时间和位置状态，批次边界沿用同样的连续性和缺测规则。

### 16.2.3 时间与分析窗口

优先使用与每张图片对应的 PTS，或已核对的 `time_s`／`timestamp_s` 列。逐帧时间通常需从源视频或可靠的对时记录另行取得。在开头、中间、末尾抽查对应关系，遇到裁切、倒序、拼接或可变帧率时再核对分界处。确认帧率恒定时可用 `(frame − frame_origin) / fps`。一基帧号的第 1 帧要对应 0 秒时，`frame_origin` 取 1。播放界面采用的默认帧率只用于预览。时基无法确认的样本可继续做位置核查和点位覆盖，按秒定义的速度、停留和持续时间记为缺失。

分开记录计划观察窗口和实际有效观测。窗口内有 `N` 个连续位置时，按首末点计算共有 `N−1` 个位置间隔。若方法需要计入最后一帧的曝光时间，统一定义该帧支持的时段。保存实际帧号和原时基，绘图或做事件对齐时再另算相对时间，方便回到视频核验。

### 16.2.4 坐标与参考系

先明确位置代表框中心还是已识别的身体部位，再确认它属于原图、相机补偿后的参考画面或实际场地坐标。相机移动时，在同一场地坐标系里量位置和划区域，并用静止参照物核验补偿效果。确认固定标尺适用于整个区域后可换算厘米。比例随位置变化时，按实际标定模型转换坐标，再用已知位置和距离复核。标尺和相机设置见 Scale 与 Camera。

比较方向、边界位置和空间覆盖时，还需统一原点、轴方向和可达范围。像素结果标明单位和观察尺度。汇总厘米与像素的结果时，分别保留两类结果及各自的样本数。

## 16.3 预处理并划分有效观测

### 16.3.1 先处理身份和跳点

按样本、ID 和帧排序。检查一条轨迹中同帧有多个位置、时间倒序、坐标无效、框突然跨过大距离或多个目标交叉时的身份交换。对重复行，回到画面核对要保留哪条。对身份切换，优先在 Reviewer 修正，再计算位移。

预判孤立跳点时，同时看进入和离开该点的两步以及两端的连线。例如，相邻两步速度都很高，两端又能以常见速度连起来，可以标记中间点待核验。连续的快速运动和急转要结合画面、邻近轨迹和定位精度判断。先保存候选原因和原位置，确定排除后再将其置为缺测并按缺口规则处理。

### 16.3.2 修复短缺口并处理长中断

先设定最多缺几帧、两端最长可相隔多久、端点间运动是否合理。门槛应根据帧率、目标速度和附近行为确定。以 25 fps 为例，缺 1 帧时端点相隔约 0.08 秒。若这段时间目标就能穿过整个兴趣区，即使只缺一帧，区域进入和接近事件也值得核验。

只在两端观测有效、身份连续且位移合理的内部缺口做短时插值。线性插值给出端点间的一条近似连线。保留插值来源，时间由邻点估算时也标明。过长的中断、无可靠端点的首尾或身份不明处保留缺失，并把前后作为独立连续段。积累路程、判定状态和计算转角时按段处理。中断前后的有效段仍能各自贡献结果。

### 16.3.3 按分析目的处理定位抖动

用人工核验过的静止段估计定位噪声，再用真实快速运动检查平滑是否削弱有效变化。路程和速度容易受短步长抖动影响，可在连续段内用温和的时间窗平滑。转向或通过区域边界的时刻对平滑窗更敏感，建议对照原位置和修复后的位置抽查。各指标可选适合的输入版本，结果中注明版本和参数。

同时保留原始、修复和平滑坐标。按样本记录重复、跳点、插值、连续段数和有效时长。用一组合理的缺口、平滑和静止阈值复算主要指标。结论随微小参数变化而改变时，报告这部分不确定性并回查相关片段。

## 16.4 按分析问题选择指标

先在每个连续段内建立相邻位置之间的有效间隔。记 `dt = t₁ − t₀`、`dx = x₁ − x₀`、`dy = y₁ − y₀`、`ds = hypot(dx, dy)`。有效间隔须有可靠位置、连续身份和正的时间差，并符合 16.3 的缺口规则。下列总和均取对应的有效间隔。以 `T_obs = Σdt` 表示有效观测时长，用 `T_obs / T_window` 报告窗口覆盖率。统计时间从所选窗口边界计算，分母为零的比率记缺失。保留实际测得的零和缺失值各自的含义。

### 16.4.1 活动量和移动强度

| 问题 | 基础指标和计算 |
| --- | --- |
| 走了多远 | 累计路程 `L = Σds`。观察更久通常积累更多路程，比较时同时报告窗口与有效时长 |
| 距起点多远 | 同一连续段的净位移是起止坐标的欧氏距离。一次完整往返可具有较长路程和很小的净位移 |
| 平均有多快 | 全程平均速度 `L / T_obs`，包括有效静止间隔。每步速率 `v = ds / dt`，间隔时长不等时按 `dt` 加权 |
| 移动时有多快 | 只累计已判为运动的路程和时长，以二者之比估计移动时速度。配合 16.4.2 的运动占比解释 |
| 瞬时变化有多大 | 用连续间隔速度之差除以两个区间中点的时间差。根据问题选定时间尺度，报告分位数时说明按间隔或按时长加权 |

速度峰值和加速度对定位噪声、短间隔及对时误差尤其敏感。可同时保留原始尺度下的区间速率和较宽时间窗的局部平均，用人工核验的片段抽查峰值。

例如三个位置相隔一秒，位置依次为 0、3、3 cm。两段均有效时，总路程 3 cm，全程平均速度 1.5 cm/s。若分别分类为运动、静止，运动比例为 50%，运动时速度为 3 cm/s。中间插入长时间缺测时，按有效连续段重新累计，并报告缺测时长。

### 16.4.2 静止、运动和状态转换

若问题是「目标是否在同一处持续停留」，可用空间驻留定义静止。在足够长的一段时间内，位置始终处于某一中心的半径范围内，即形成候选驻留段。确认后固定中心，越过离开半径时结束。让离开半径略大于进入半径可减少边界抖动。若持续用随目标移动的中心，缓慢漂移也可能被算成长时间驻留。若研究的是「速度是否低于某值」，则采用速度门槛和最短时长，说明其与驻留定义的区别。

把连续的同状态间隔合并成状态段。从持续时间、发生次数或单位已观测时长内的转换率中选择和问题最直接相关的量。观察开始时已经静止、结束时仍在移动，以及缺口两侧的状态段，都标记时长只观察到一部分。统计完整持续时间或比较最长段时，说明如何处理这些截尾段。报告阈值下无法判定的时间。

| 问题 | 基础指标和计算 |
| --- | --- |
| 活动时间占多少 | 每类时长为该状态下 `Σdt`。若只比较已分类的区间，运动比例为 `T_move / (T_move + T_rest)`，另报未分类时长 |
| 多久换一次状态 | 对有证据的相邻状态段计转换数 `N_switch`，除以该规则下可判定的时长。左边界已在某状态的片段可计持续时间，只有观测到进入时才记起始事件 |
| 单次状态维持多久 | 每段累计该段 `dt`，报告中位数等分布摘要，并标记两端能否完整观察。阈值与缺测规则须在组间一致 |

### 16.4.3 空间利用、进入和停留

先决定问题是「到过哪里」还是「把时间花在哪里」。时间分布可用进区时长除以有效观测时长，静止在区内的时间也计入。若相邻点跨界，可以按区间内直线匀速的近似分配时长。位置点在边界附近反复跳动时，以空间滞回或最短驻留时间定义一次进入。轨迹首点已在区内、长缺口后首次出现在区内等情形，分别记录为已在区内和进入时刻未知。

| 问题 | 基础指标和计算 |
| --- | --- |
| 在区域内待了多久 | 令 `q` 为每个有效间隔内所占时间比例，按 `T_zone = Σ(q × dt)` 累计。用 `T_zone / T_obs` 表示观察时间份额。比较面积不同的区域时，结合可达面积解释该份额 |
| 多常进入 | 按确认的区外到区内转换计次数。区内停留跨过缺口时记录连续性未知，首次观测已在区内则记录起始状态 |
| 到过多少地方 | 统计被访问的网格或其面积，占比可用访问面积除以可达面积。点访问取决于采样疏密，轨迹扫过面积还取决于路径估计和缓冲半径 |
| 位置使用有多集中 | 将有效时长分配给网格得到 `p_k = T_k / ΣT_k`，用热图查看分布，或用 `H = −Σ(p_k × ln(p_k))` 概括集中度，仅累计 `p_k > 0` 的格子 |

对覆盖率、热图或熵的组间比较，要统一网格大小、坐标空间、可达场地及观察窗口。区分未观测区域与经过但停留很少的区域。同一格内的多次访问在空间覆盖面积中只计一次，在停留时间中按各次时长累计。

### 16.4.4 运动方向、转向和路径形状

位移向量可估计运动方向，身体朝向需要另外追踪可定向的部位。位移与定位误差接近时，角度可能在相邻帧大幅变化。设置最小可用步长，或在连续段内按固定弧长取样。转角用圆周差处理，例如从 179° 转到 −179° 的最短角度差为 2°。记录坐标轴方向和正负角约定。

| 问题 | 基础指标和计算 |
| --- | --- |
| 朝哪个方向移动 | 用 `θ = atan2(dy, dx)`。跨越角度周期时用圆周统计，平均方向可由 `atan2(Σsin(θ), Σcos(θ))` 得到，向量和接近零时平均方向缺乏代表性 |
| 转向强度有多大 | 把相邻方向差环绕到一个有符号半周范围。用总绝对转角除以对应路程可比较单位路程转向强度，也可按时间输出角速度 |
| 走得直还是常折返 | 在相同弧长或时间窗口计算净位移除以路程。也可比较指定弧长间隔的方向向量点积，报告有效方向对的数量 |

角度与路径几何指标要说明采样或重采样尺度。轨迹很短或停留很久时，允许几何指标缺失。角度、速度或曲折度变动最大的位置宜回放确认。

### 16.4.5 个体接近和共同观测

先保证两条轨迹在同一时刻、同一坐标系都有可靠位置，再计算个体间距离。不同来源需要先对时，并限定允许配对的时间误差。个体各自的有效时长不能替代二者共同可见的时长。比较接近比例或接近率时记录共同观测时间和配对规则，防止遮挡较多的记录看起来事件更少。

把一次接近定义为进入某距离并持续满足条件的一段时间。阈值可按已验证的物理尺度或目标体型定义，将离开规则和短缺测的处理写入方法。若研究身体接触，另核对相关身体部位或画面。统计多对个体时，保留共享个体、群组和试次信息，用符合实验设计的单位汇总。

| 问题 | 基础指标和计算 |
| --- | --- |
| 两个对象相距多远 | 同一时刻的距离 `d_AB = hypot(x_A − x_B, y_A − y_B)`。按共同观测时长加权汇总间隔距离，例如以端点距离均值近似该间隔内的平均距离 |
| 接近占了多少时间 | 在共同观测时间 `T_joint` 内估计满足接近定义的累计时间 `T_near`，用 `T_near / T_joint` 表示接近时间比例。指定最短持续时间时说明临界区间的计入规则 |
| 接近多常发生 | 确认的接近开始次数除以 `T_joint`。若初次同时可见时已接近，记录起始状态及未知的事件起点 |

### 16.4.6 事件对齐和阶段比较

要回答「某事件前后运动是否改变」，先固定参考事件的含义和时间原点，再为每个试次建立等长或按事先规则划分的观察窗口。可用 Markers 与 Events 提供的帧或时间范围对齐。保存原始帧位，从统一时基计算相对时间。相邻事件窗口有重叠时，明确一个轨迹间隔能否重复进入汇总。

首次进入、首次行动等延迟指标需要观察起始条件与终点。若试次结束时事件仍未观察到，记录截至何时仍在观察。分组比较时，一并检查窗口覆盖和缺失是否集中在某阶段。做组间统计前，先在每个个体或试次内汇总，再按研究设计处理配对或重复测量。

| 问题 | 基础指标和计算 |
| --- | --- |
| 事件前后差多少 | 以 `t_rel = t − t_event` 对齐。分别算事件前后的同一指标，再做试次内配对差 `ΔM = M_after − M_before`。保留前后窗口有效时长，覆盖不足的一侧按缺失规则处理 |
| 事件后多久首次行动 | 从参考时钟起点到首次确认行动的时间差。窗口结束仍未发生时记录右截尾和截止时间。中断期间可能已发生的事件应记录时点不确定或区间截尾 |
| 反应主要出现在哪一段 | 以相同的相对时间分箱，每箱按实际可用时长计算指标，标明每箱有效试次或个体数。先确立独立统计单位，再合并多次事件 |

## 16.5 从单目录示例建立分析项目

### 16.5.1 示例目录

`Annotation_Reviewer_Trajectory_Analysis_Preview.zip` 解压后得到一个可独立运行的 `analysis_example/`。批处理脚本、清单、配置和工具都在此目录。`inputs/` 由样本生成脚本创建，`output/` 收集各轮结果。

```text
analysis_example/
├─ README.md                        # 快速开始与运行命令
├─ ANALYSIS_GUIDE.md                # 输入格式、分析方法和示例
├─ IMPLEMENTATION_STATUS.md         # 已实现的功能与适用范围
├─ requirements.txt                 # Python 依赖
├─ boutlist.csv                     # 待分析样本及文件路径
├─ analysis_config.json             # 参数、阈值和并行设置
├─ generate_demo.py                 # 生成合成标注输入
├─ analyze_samples.py               # 逐样本计算指标
├─ aggregate_statistics.py          # 对样本结果做统计汇总
├─ run_all.bat                      # 生成、分析、汇总
├─ run_analysis.bat                 # 只运行分析
├─ run_statistics.bat               # 只运行汇总
├─ utils/                           # 可单独复制的工具模块
│  ├─ __init__.py                   # 集中导出常用函数
│  ├─ readers.py                    # 读标注与元数据
│  ├─ preprocessing.py              # 处理缺口、噪声与连续段
│  ├─ movement.py                   # 位移、速率与状态
│  ├─ spatial.py                    # 区域停留与覆盖
│  ├─ direction.py                  # 方向持续性与转角
│  ├─ qc.py                         # 质量检查汇总
│  └─ runtime.py                    # 并行和运行记录
├─ tests/                           # 自动核验
│  └─ test_core.py                  # 核心功能回归测试
├─ inputs/                          # 运行生成器后出现的输入目录
└─ output/                          # 每轮分析与统计结果
```

### 16.5.2 运行、修改与复用

在示例根目录中安装依赖，再运行以下命令。Windows 可用 `run_all.bat` 完成后三步。

```bash
python -m pip install -r requirements.txt
python generate_demo.py
python analyze_samples.py
python aggregate_statistics.py
```

生成器写入两份合成输入，一份带内嵌元数据的 CSV 和一份含缺口的 SQLite。分析按样本写入 `output/run_*/`，统计读同一轮的样本结果，并按坐标单位汇总。示例参数适用于随包合成数据。应用于实测样本时，在复制的项目目录中更新 `boutlist.csv`、`analysis_config.json` 和分析、统计脚本，保留单独的项目版本以便复现。

`boutlist.csv` 每行指定一个待分析样本，至少有 `sample_id` 和 `annotation_file`。可填 `metadata_file` 指定配套文件，用 `first_frame`、`last_frame` 约束包含端点的分析窗口。相对路径基于清单所在目录。项目可以再加动物编号、处理、试次和观察条件，并在自定义统计脚本中使用。`--manifest` 和 `--config` 可指定其他清单和配置，统计用 `--run-dir` 选定具体批次。

需要重写项目流程时，把整个 `utils/` 和 `requirements.txt` 复制到新项目目录，按需调用函数。下面使用示例中已确认帧率的 SQLite，得到逐点位移和速度。真实素材应按 16.2 核实时基，并重新设定缺口限制。

```python
from utils import (
    load_trajectory, flag_outliers, interpolate_short_gaps,
    assign_segments, calculate_kinematics,
)

points = load_trajectory("inputs/demo_gap.sqlite", assume_cfr=True)
points = flag_outliers(points)
points = interpolate_short_gaps(points, max_gap_s=0.30, max_gap_frames=2)
points = assign_segments(points, max_gap_s=0.15)
points = calculate_kinematics(points)
points.to_csv("output/processed_trajectory.csv", index=False)
```

示例实现了基础运动、空间与路径几何指标。相机坐标补偿、非均匀标定、任意形状的区域、配对行为与统计模型，由项目按用途实现和验证。

### 16.5.3 批量运行与追溯

一个任务处理一个独立样本，单独打开 SQLite 只读连接并写入自己的输出目录。先用代表性样本测量单任务内存峰值，按内存和 CPU 预算取允许的较小并发数。给系统和其他软件留出余量，并限制每个任务内部的计算线程。用同一批小样本对照单进程和多进程结果，再扩大批次。

检查 `run_manifest.json` 和样本的 `sample_manifest.json`。它们记录输入哈希、配置、工具版本和状态，样本清单还记录实际使用的时基、单位及分析窗口。样本目录包含处理后的轨迹、质量报告、状态段和个体摘要。发现某个样本报错时先核对日志和输入来源，解决后可针对该样本复跑。统计报表保留各指标的可用数量，明确计算中使用的观察单位。

读取示例结果时，根据表的粒度选择文件。下列 CSV 的首行是列名，缺失数值以空单元格表示。项目和运行级设置记录在相应的 JSON 文件中。

| 输出 | 一行代表什么 |
| --- | --- |
| `processed_trajectory.csv` | 一个轨迹点，保留样本、ID、帧号、坐标及预处理信息 |
| `quality_control.csv` | 某一处理阶段的质量汇总 |
| `movement_bouts.csv` | 同一轨迹中连续的一段运动或静止状态 |
| `individual_summary.csv` | 某样本中一个轨迹 ID 的汇总结果 |
| `zone_occupancy.csv` | 某条轨迹在一个定义区域的有效观察与停留时长，配置区域后生成 |
| `statistics/` 中的 CSV | 跨样本的轨迹、样本均值或指标汇总。按表名确认汇总单位 |

## 16.6 核验并记录方法

1. **用可手算轨迹验证。** 用直线、静止、折返、缺帧和穿越区域边界的轨迹核对公式及边界。合成示例 `demo_gap` 填补一个内部缺帧后，得到有效时长 0.7 秒、路程 28 px、平均速度 40 px/s。末尾的孤立位置可用于定位，缺少连续间隔时不贡献时长。
2. **用真实片段验证。** 比较同一份标注的 SQLite 和 CSV 是否读出一致的帧、ID 及坐标。抽查人工追踪、缺少元数据、相机移动和频繁遮挡等样本。把阈值附近的片段回放，与分析判定逐一对照。
3. **复现结果。** 记录输入版本和排除理由、实际时基和坐标空间、有效观测、修复和平滑规则、指标分母、统计单位及代码版本。用清单和配置重跑一份代表性样本，核对主要结果。
