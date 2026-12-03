# 16 Output Data Analysis Guide

[Back to the chapter index](00_Annotation_Reviewer_User_Manual.md)

This chapter explains how to turn saved annotations into analysis results that can be checked and compared. Start with the question and unit of observation, then verify timing and coordinates. Resolve identity errors, gaps, and measurement noise before choosing metrics. The accompanying example uses synthetic trajectories and can serve as a starting point for an analysis project.

## 16.1 Define the question and unit of comparison

A trajectory can describe activity, changes in movement state, use of space, or when individuals approach one another. Write down what you will compare, how you will align observations, which time window you will use, and what counts as adequate observation. For example, a more active group may move more often or move faster when active. Use time spent moving and speed while moving to distinguish these possibilities, and interpret both in light of observation coverage.

Decide whether the statistical unit is the animal, trial, enclosure, or another unit independently assigned to treatment. One annotation file can contain several IDs, and one animal can appear in several files or several tracks within a file. Record those relationships in a manifest and account for repeated observations of the same animal. Use positions and sliding windows to compute features, then determine sample size from the study design.

Keep the original records, reviewed annotations, analysis configuration, and outputs from each run. Validate the method on a small set of samples before running a batch. Record why observations are unavailable, excluded, or too short, so that incomplete data can be distinguished from an observed absence of behavior.

## 16.2 Verify inputs and analysis conventions

### 16.2.1 Data stored in annotation files

Use reviewed SQLite annotations when available. Manually tracked annotations and reviewed model outputs use the same structure. A row represents one annotation in one image. Use `frame` to locate the image and `track_id` to group positions. One image can contain multiple objects or duplicate rows for the same ID that require review. In analyses spanning multiple videos, assign each segment a sample identifier in the manifest. See [Data Fields](15_Terminology_Shortcuts_and_Data_Conventions.md#153-data-fields) for field meanings and provenance.

| Data | Storage |
| --- | --- |
| SQLite annotation rows | Relational data in `reviewed_detections`. Core columns include `frame`, `track_id`, `class`, `x`, `y`, `w`, and `h`. The first coordinate pair is the box center and the second is its width and height, all in original-image pixels. Additional columns such as `x_cm` and `y_cm` depend on the saved project. |
| SQLite metadata | The `metadata(key, value)` table stores a key and a JSON value on each row. Decode the JSON before using the value. `columns` lists the saved columns, `json_columns` identifies columns containing JSON, and `json_value_columns` identifies entire columns encoded as JSON values. |
| SQLite events and history | Read `info_events` in metadata when present. Events are also stored in `events(position, event_json)` in `position` order. History, undo data, and raw detections can have separate storage. For trajectory analysis, read the saved results in `reviewed_detections`. |
| CSV trajectory columns | Comma-separated UTF-8 text with a header row and an optional BOM. Box and trajectory fields have the same meaning as in SQLite. Convert numeric values explicitly and handle empty cells as missing. |
| CSV metadata | The current exporter writes available items such as `info_video`, `info_points`, `info_events`, `scale_calibration`, and `camera_anchor_keyframes` as JSON cells in the first data row. It writes the complete metadata to the matching `<name>.metadata.json` file. The reader prefers valid embedded values when the same key occurs in both places. |

Inspect the SQLite schema with `PRAGMA table_info(reviewed_detections)`. The current annotation format uses `PRAGMA application_id` of `0x41524755` and `PRAGMA user_version` of `1`. Check that `metadata.columns` lists the required fields and that the project contains reviewed rows. `_review_uid` identifies individual records internally, and `_row_order` preserves the order within each frame. Reconstruct trajectories using the project identifier, `track_id`, and original `frame`.

Use `info_video` for dimensions and FPS, `info_points` for analysis windows and markers, `info_events` for events, and `scale_calibration` and `camera_anchor_keyframes` to review calibration and camera compensation. Use a CSV parser that handles commas and quoting, including quoted JSON. A CSV with only trajectory columns still supports pixel-based analysis. Obtain additional metadata from the companion file, video, or Boutlist. Keep companion files when archiving or sharing exports, including empty exports.

### 16.2.2 Read and analyze the data in Python

This Python standard-library example reads an annotation file and computes path length in pixels, observed duration, and mean speed for each trajectory. Choose a reviewed file and confirm the analysis window and timing. It uses box centers and accumulates intervals only between consecutive frames with valid positions at both ends. Review duplicate frame numbers before choosing a record to include. The example reads one file, so that file identifies the project.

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
                raise ValueError("Verify the annotation database type and version")
            metadata = {
                key: json.loads(value)
                for key, value in db.execute("SELECT key, value FROM metadata")
            }
            if (metadata.get("has_reviewed") is False
                    or not set(TRACK_COLUMNS).issubset(metadata.get("columns", []))):
                raise ValueError("Saved trajectory columns are missing")
            db.row_factory = sqlite3.Row
            query = """
                SELECT frame, track_id, x, y
                FROM reviewed_detections
                ORDER BY frame, _row_order
            """
            rows = [dict(row) for row in db.execute(query)]
        return rows, metadata

    if path.suffix.lower() != ".csv":
        raise ValueError("Choose a SQLite or CSV annotation file")
    sidecar = path.with_suffix(".metadata.json")
    metadata = {}
    if sidecar.exists():
        metadata = json.loads(sidecar.read_text(encoding="utf-8-sig"))
        if not isinstance(metadata, dict):
            raise ValueError("CSV companion metadata must be a JSON object")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not set(TRACK_COLUMNS).issubset(reader.fieldnames or ()):
            raise ValueError("Trajectory columns are missing from the CSV")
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
        raise ValueError("Verify the constant frame rate first")
    tracks = defaultdict(dict)
    for row in rows:
        frame = float(row["frame"])
        if not frame.is_integer() or frame < 1:
            raise ValueError("Frame numbers must be positive integers")
        frame = int(frame)
        if not first_frame <= frame <= last_frame:
            continue
        track_id = "" if row["track_id"] is None else str(row["track_id"]).strip()
        if not track_id:
            raise ValueError(f"Missing ID in frame {frame}")
        track = tracks[track_id]
        if frame in track:
            raise ValueError(f"Duplicate annotation for track {track_id} in frame {frame}")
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
# The synthetic sample has a verified 10 fps rate and a planned window of frames 1–12.
for result in summarize_motion(rows, confirmed_fps=10, first_frame=1, last_frame=12):
    print(result)
```

For track `1` in the example, the observed duration is 0.5 s, the path length is 20 px, and the mean speed is 40 px/s. Use `inputs/demo_pause.csv` to check the CSV reader. In your own program, take a candidate window from `info_points` and verify it against your records. For variable-frame-rate material, obtain time differences from the timestamps of the corresponding images. Preserve the original ID text when grouping. When combining sources, check whether forms such as `1` and `1.0` refer to the same identity. For a large file, select only the columns and frame range you need in SQL, or read batches. In a batched calculation, carry the previous frame, time, and position status for each track across batch boundaries.

### 16.2.3 Time and analysis windows

Prefer per-image presentation timestamps (PTS) or verified `time_s` and `timestamp_s` fields. Obtain timestamps from the source video or a reliable synchronization record. Spot-check the beginning, middle, and end, plus boundaries created by trimming, reversing, concatenating, or changing the frame cadence. With a verified constant frame rate, use $t=(f-f_0)/\mathrm{fps}$, where $f$ is the frame number and $f_0$ is the frame at time zero. Set $f_0=1$ for one-based numbering with frame 1 at zero seconds. A preview default can be used for playback. Keep position and coverage checks for samples with unknown timing and mark time-based results such as speed and dwell duration as missing.

Record the planned observation window and valid observations separately. A sequence of $N$ positions has $N-1$ intervals between the first and last position. If the method includes the final frame's exposure, define the time supported by that frame consistently. Retain frame numbers and the original time basis. Derive relative times for plots or event alignment so the source frames remain easy to locate.

### 16.2.4 Coordinates and reference frames

Identify whether the position represents a box center or a tracked body part, and whether the coordinates refer to the original image, a stabilized reference image, or the physical arena. With a moving camera, use a common arena coordinate system for positions and regions and verify the compensation against stationary landmarks. Convert to centimeters after checking that a fixed scale applies throughout the analysis area. When scale varies with position, transform the coordinates with the calibration model and check them against known positions and distances. See [Scale](09_Scale_Operations.md) and [Camera](10_Camera_Operations.md).

Use a consistent origin, axis orientation, and accessible area for comparisons of direction, boundary position, or spatial coverage. Label pixel results with their unit and measurement scale. Report results in physical units and pixels separately, with the sample size for each.

## 16.3 Preprocess and identify valid observations

### 16.3.1 Resolve identity errors and position jumps

Sort by sample, ID, and frame. Check for multiple positions in the same frame of a track, out-of-order times, invalid coordinates, large box jumps, and identity swaps where objects cross. Review the images before picking a duplicate record. Correct identity switches in the Reviewer before calculating displacements.

To flag a candidate isolated jump, check the steps into and out of the position as well as the connection between the flanking points. A point is worth reviewing if both steps imply unusually high speeds while the endpoints can be connected at a typical speed. Check fast motion and sharp turns against the images, neighboring trajectories, and localization precision. Keep the flagged reason and original position. Once exclusion is confirmed, mark the position missing and apply the gap rules.

### 16.3.2 Repair short gaps and split long interruptions

Set the maximum number of skipped frames, the maximum time between endpoints, and a plausibility criterion for the displacement. Choose thresholds using frame rate, target speed, and nearby behavior. At 25 fps, a single missing frame leaves about 0.08 s between endpoints. If the target can cross an entire region of interest in that time, verify region entries and proximity events even for a one-frame gap.

Interpolate only internal gaps with valid endpoints, continuous identity, and plausible motion. Linear interpolation approximates the path by connecting the endpoints. Record interpolated positions and any estimated times. Leave long interruptions, unobserved starts or ends, and uncertain identities missing. Treat observations on either side as separate continuous segments. Accumulate distance, classify states, and compute turns within those segments. Each valid segment can still contribute to the result.

### 16.3.3 Handle localization jitter according to the question

Estimate localization noise from manually verified stationary segments. Check the effect of smoothing on genuine fast movements. Distance and speed are sensitive to short-step jitter, so use a modest time window within continuous segments when appropriate. Exact turn and region crossing times can shift with smoothing. Check them against original and repaired positions. Choose the input version appropriate to each metric and record the version and parameters.

Keep original, repaired, and smoothed coordinates. Record duplicates, jumps, interpolated positions, segment counts, and valid durations per sample. Recompute key metrics across a reasonable range of gap, smoothing, and stationary thresholds. If small parameter changes affect the conclusions, report the sensitivity and revisit the relevant clips.

## 16.4 Choose metrics for the analysis question

Construct intervals between consecutive valid positions within each continuous segment. Define $\Delta t=t_1-t_0$, $\Delta x=x_1-x_0$, $\Delta y=y_1-y_0$, and $\Delta s=\sqrt{(\Delta x)^2+(\Delta y)^2}$. An eligible interval needs reliable positions, a continuous identity, a positive time difference, and compliance with the gap rules in 16.3. Index $i$ in each sum runs over the relevant eligible intervals. Observed duration is $T_{\mathrm{obs}}=\sum_i\Delta t_i$, and window coverage is $T_{\mathrm{obs}}/T_{\mathrm{window}}$. Compute the planned duration from the window boundaries. Ratios with zero denominators are missing. Preserve the distinction between measured zeros and unavailable values.

### 16.4.1 Activity and movement intensity

| Question | Metric and calculation |
| --- | --- |
| How far did it travel? | Path length $L=\sum_i\Delta s_i$. Longer observations usually accumulate more distance. Report both the planned window and observed duration. |
| How far did it move from the start? | Net displacement is the Euclidean distance between the first and last points of one continuous segment. A complete return trip can have a long path and little net displacement. |
| How fast was it on average? | Mean speed $L/T_{\mathrm{obs}}$ includes valid stationary intervals. Step speed is $v=\Delta s/\Delta t$. Weight by $\Delta t$ when intervals differ in duration. |
| How fast did it move while active? | Divide the distance accumulated in moving intervals by their total duration. Interpret it alongside the fraction of time spent moving in 16.4.2. |
| How quickly did speed change? | Divide the difference between neighboring interval speeds by the time between their midpoints. Choose a time scale for the question and report whether quantiles are weighted by interval count or duration. |

Speed peaks and acceleration are especially sensitive to noise, short intervals, and timing errors. Keep step speeds at the original scale and local averages over a wider time window when helpful. Spot-check peaks against reviewed footage.

For example, consider positions 0, 3, and 3 cm spaced one second apart. With both intervals valid, the path length is 3 cm and mean speed is 1.5 cm/s. If the first interval is moving and the second stationary, the moving fraction is 50% and speed while moving is 3 cm/s. If a long gap occurs, recompute from the valid continuous segments and report missing time.

### 16.4.2 Stationarity, movement, and state transitions

For a question about staying in one place, define a candidate dwell as a minimum period during which positions stay within a radius of a center. Fix the center on confirmation and end the dwell once the target crosses the exit radius. A slightly larger exit radius reduces boundary chatter. A center that continually moves with the target can classify slow drift as a long dwell. If the question is about speed below a threshold, use a speed cutoff and minimum duration and explain how those criteria differ from spatial dwell.

Merge consecutive intervals of the same state into bouts. Choose durations, counts, or transition rates per observable time according to the question. Flag bouts observed only in part, such as an animal already stationary at the start, still moving at the end, or interrupted by a gap. Specify how these censored bouts enter comparisons of complete durations or longest bouts. Report the time left unclassified by the rule.

| Question | Metric and calculation |
| --- | --- |
| How much time was spent moving? | Time in each state is $\sum_i\Delta t_i$ for that state. Among classified intervals, the moving fraction is $T_{\mathrm{move}}/(T_{\mathrm{move}}+T_{\mathrm{rest}})$. Also report unclassified time. |
| How often did the state change? | Count supported transitions $N_{\mathrm{switch}}$ and divide by classifiable time. Include observed duration for a state already present at the start of a window, and record an onset only when entry into the state was observed. |
| How long did individual bouts last? | Sum $\Delta t$ within each bout. Report a distribution summary such as the median, and flag whether each endpoint was observed. Use consistent thresholds and missing-data rules across groups. |

### 16.4.3 Space use, entry, and dwell

Decide whether you want to measure where a target visited or where it spent its time. For a time distribution, divide time in each region by valid observation time and include stationary time in the region. When consecutive points straddle a boundary, approximate time on each side by movement along a straight line at constant speed. Use a spatial buffer for entry and exit or a minimum dwell duration to avoid repeated entries caused by jitter. Record an initial position inside a region as an initial state, and an appearance inside after a long gap as an entry of unknown timing.

| Question | Metric and calculation |
| --- | --- |
| How long did it stay in the region? | Let $q_i$ be the fraction of eligible interval $i$ spent in the region. Estimate $T_{\mathrm{zone}}=\sum_i q_i\Delta t_i$ and report the fraction $T_{\mathrm{zone}}/T_{\mathrm{obs}}$. Consider accessible area when comparing regions of different sizes. |
| How often did it enter? | Count confirmed outside-to-inside transitions. Mark continuity across a gap as unknown and report the initial state if observation starts inside. |
| How much space did it visit? | Count visited grid cells or their area. Divide visited area by accessible area for a proportion. Point visits depend on sampling density, and the area swept by a path depends on the estimated path and buffer radius. |
| How concentrated was space use? | Assign valid time to cells to obtain $p_k=T_k/\sum_j T_j$. Use a heat map for the distribution or summarize it as $H=-\sum_k p_k\ln(p_k)$ over cells with $p_k>0$. |

Use the same cell size, coordinate space, accessible area, and observation window for group comparisons of coverage, heat maps, or entropy. Distinguish unobserved areas from cells with short visits. Count a visited cell once for area coverage and add the duration of every visit for dwell time.

### 16.4.4 Direction, turning, and path shape

Displacement vectors estimate movement direction. Body orientation requires tracking body parts that establish an orientation. When displacement is comparable to localization error, successive angle measurements can vary widely. Use a minimum usable step length or sample each segment at fixed arc-length increments. Compute turning with circular differences. For example, the shortest turn from 179° to −179° is 2°. Document the axis orientation and signed-angle convention.

| Question | Metric and calculation |
| --- | --- |
| In which direction did it move? | Use $\theta=\operatorname{atan2}(\Delta y,\Delta x)$. The circular mean direction is $\operatorname{atan2}\bigl(\sum_i\sin\theta_i,\sum_i\cos\theta_i\bigr)$. The mean direction is poorly determined when the vector sum is near zero. |
| How strongly did it turn? | Wrap successive direction differences into a signed half-turn interval. For turning per unit distance, divide total absolute turn by the corresponding path length. Per-time measures can express angular speed. |
| How straight was the path? | Divide net displacement by path length over the same time or arc-length window. Alternatively, compare the dot products of direction vectors at a specified arc-length lag and report the number of usable pairs. |

Report the sampling or resampling scale for angles and path geometry. Leave these metrics missing for tracks without enough movement or usable positions. Review images near the largest shifts in angle, speed, or path shape.

### 16.4.5 Proximity and joint observation

Calculate distance between individuals when both have reliable positions at the same time and in the same coordinate system. Synchronize different sources and define an acceptable tolerance for time matching. Use time when both are visible for proximity fractions and rates. Retain that joint time and the pairing rule so that occlusions can be accounted for when comparing event counts.

Define a proximity bout using a distance threshold and minimum duration. Base the distance on a verified physical scale or body size, and record the exit rule and treatment of short gaps. For body contact, verify the relevant body parts or review the images. When analyzing many pairs, retain shared individuals, groups, and trials and aggregate using units appropriate to the study design.

| Question | Metric and calculation |
| --- | --- |
| How far apart were the individuals? | Simultaneous distance is $d_{AB}=\sqrt{(x_A-x_B)^2+(y_A-y_B)^2}$. Summarize distances over jointly observed intervals, weighting by duration. For example, approximate an interval's distance by the mean of its endpoint distances. |
| How much time did they spend close together? | During joint observation time $T_{\mathrm{joint}}$, accumulate time satisfying the proximity definition as $T_{\mathrm{near}}$. Report $T_{\mathrm{near}}/T_{\mathrm{joint}}$ and specify how borderline intervals count toward the minimum-duration rule. |
| How often did they approach? | Divide confirmed proximity onsets by $T_{\mathrm{joint}}$. If they are already close when first observed together, record the initial state and the unknown onset. |

### 16.4.6 Event alignment and phase comparisons

To determine whether movement changes around an event, define the reference event and time origin, then set equal-duration windows or apply a predefined window rule to each trial. Align frames or intervals using [Markers and Events](11_Markers_and_Events_Operations.md). Keep the original frame numbers and calculate relative time on a common basis. When event windows overlap, specify whether one interval can contribute to more than one window.

A latency to first entry or first action requires a defined start condition and endpoint. If the event has yet to be seen at the end of a trial, record the time through which it was observed. Check whether coverage and missing data differ by phase. Summarize results within animal or trial first, then account for pairing and repeated measures in group comparisons.

| Question | Metric and calculation |
| --- | --- |
| How much did the measure change near the event? | Align observations with $t_{\mathrm{rel}}=t-t_{\mathrm{event}}$. Compute the same metric before and after the event and take the paired within-trial difference $\Delta M=M_{\mathrm{after}}-M_{\mathrm{before}}$. Keep both observed durations and apply the missing-data rule to windows with inadequate coverage. |
| How long until the first action? | Measure elapsed time from the reference start to the first confirmed action. If no event occurred by the end of observation, record the cutoff time and right censoring. If an event may have occurred during a gap, record timing uncertainty or interval censoring. |
| When did the response occur? | Use common relative-time bins. Compute metrics within each bin using the available observation time and report the number of valid trials or animals. Identify independent statistical units before aggregating repeated events. |

## 16.5 Start an analysis project from the example

### 16.5.1 Example analysis and statistics project

[analysis_example](https://github.com/trhy123/annotation-reviewer-release/tree/main/examples/analysis_example) runs as a standalone project. It includes scripts, a sample manifest, configuration, and utilities. The generator creates `inputs/` and each analysis run writes to `output/`.

```text
analysis_example/
├─ README.md                        # Quick start and commands
├─ ANALYSIS_GUIDE.md                # Input formats, methods, and examples
├─ IMPLEMENTATION_STATUS.md         # Implemented features and limits
├─ requirements.txt                 # Python dependencies
├─ boutlist.csv                     # Samples and input paths
├─ analysis_config.json             # Parameters, thresholds, and worker settings
├─ generate_demo.py                 # Generate synthetic annotations
├─ analyze_samples.py               # Compute per-sample metrics
├─ aggregate_statistics.py          # Summarize sample results
├─ run_all.bat                      # Generate, analyze, and summarize
├─ run_analysis.bat                 # Run analysis only
├─ run_statistics.bat               # Run statistics only
├─ utils/                           # Reusable utility modules
│  ├─ __init__.py                   # Public utility imports
│  ├─ readers.py                    # Read annotations and metadata
│  ├─ preprocessing.py              # Gaps, jitter, and continuous segments
│  ├─ movement.py                   # Displacement, speed, and states
│  ├─ spatial.py                    # Region dwell and coverage
│  ├─ direction.py                  # Directional persistence and turning
│  ├─ qc.py                         # Quality summaries
│  └─ runtime.py                    # Worker limits and run records
├─ tests/                           # Automated checks
│  └─ test_core.py                  # Core regression tests
├─ inputs/                          # Inputs created by the generator
└─ output/                          # Analysis and statistics results by run
```

### 16.5.2 Run, adapt, and reuse

Install the dependencies and run these commands in the example directory. On Windows, `run_all.bat` can run the last three steps.

```bash
python -m pip install -r requirements.txt
python generate_demo.py
python analyze_samples.py
python aggregate_statistics.py
```

The generator writes two synthetic inputs, a CSV with embedded metadata and an SQLite file with gaps. Analysis writes per-sample outputs under `output/run_*/`. The statistics script reads those results from one run and summarizes them by coordinate unit. The defaults suit the synthetic data. For measured samples, copy the project, update `boutlist.csv` and `analysis_config.json`, and adapt the analysis and statistics scripts. Keep a versioned copy of the project for reproducibility.

Each line in `boutlist.csv` identifies one sample and includes at least `sample_id` and `annotation_file`. Use `metadata_file` to specify a companion file and `first_frame` and `last_frame` to define an inclusive window. Relative paths are resolved from the manifest directory. Add fields such as animal ID, treatment, trial ID, and observation conditions for use by the statistics script. Use `--manifest` and `--config` to select other inputs and settings, and `--run-dir` to choose the run to summarize.

For a different workflow, copy `utils/` and `requirements.txt` and call the functions you need. This example uses the synthetic SQLite file with a verified frame rate to compute displacement and speed for each point. Verify the time basis of real footage as described in 16.2 and set appropriate gap thresholds.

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

The example implements basic motion, spatial, and path geometry metrics. Implement and validate camera compensation, nonuniform calibration, arbitrary regions, pairwise behavior, and statistical models for the needs of your project.

### 16.5.3 Batch processing and traceability

Assign one independent sample to each task, use a separate read-only SQLite connection, and write to a separate output directory. Measure the peak memory of a representative task and limit concurrency to the lower of the memory and CPU budgets. Keep resources available for the system and other programs and limit computation threads per worker. Compare single-process and parallel results on the same small batch before scaling up.

Review `run_manifest.json` and each `sample_manifest.json`. They record input hashes, settings, utility versions, and run status. The sample manifest also records the timing basis, units, and analysis window used. Each sample directory contains processed positions, quality reports, state bouts, and individual summaries. If one sample fails, review the log and input and rerun that sample after correcting the issue. Keep counts of available results for each metric and specify the observation unit used for summaries.

Use the file that matches the level of analysis. Each CSV has a header, and missing numeric values are written as empty cells. Project and run settings are stored in the corresponding JSON files.

| Output | What one row represents |
| --- | --- |
| `processed_trajectory.csv` | One trajectory point, with sample, ID, frame, coordinates, and preprocessing information |
| `quality_control.csv` | Quality summary for one processing stage |
| `movement_bouts.csv` | One continuous moving or stationary bout within a trajectory |
| `individual_summary.csv` | Summary of one track ID within a sample |
| `zone_occupancy.csv` | Valid observation and dwell durations for one trajectory in a defined region. Generated when regions are configured. |
| CSV files in `statistics/` | Trajectories, sample means, or metric summaries across samples. The filename indicates the aggregation level. |

## 16.6 Validate and document the method

1. **Check trajectories by hand.** Verify formulas and boundary cases with straight motion, stationary positions, a return trip, missing frames, and a boundary crossing. After filling one internal missing frame in `demo_gap`, the observed duration is 0.7 s, the path length is 28 px, and mean speed is 40 px/s. An isolated position at the end helps locate the target and contributes no duration without an adjacent valid interval.
2. **Verify with real clips.** Check that SQLite and CSV exports of the same annotations yield consistent frames, IDs, and coordinates. Include manual tracks, missing metadata, camera motion, and occlusions. Review clips near decision thresholds against the calculated classifications.
3. **Reproduce the results.** Record input versions and exclusions, the actual timing basis and coordinate space, valid observations, repair and smoothing rules, metric denominators, statistical units, and code version. Rerun a representative sample from its manifest and configuration and compare the main results.
