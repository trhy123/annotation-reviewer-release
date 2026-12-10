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

SQLite and CSV use one pipeline that reads final geometry results. Click uncertainty, least-squares fitting, model selection and Camera solving belong to the Reviewer or an explicit upgrade tool. Apply selection followed by Save/Save as stores final Scale parameters, diagnostics and per-picture Camera transforms. Analysis validates and applies those saved results; it does not solve again from rulers or anchors. Original observations remain available for later editing in the Reviewer.

Inspect `metric_coordinate_contract` for Scale and Camera solution fingerprints, reference frames, assumptions, domains and timing. Files containing evidence but no complete final result report `needs_scale_upgrade` or `missing_saved_camera_solution`: upgrade and save a revision first. Do not mix pixel fallback or a transient fit into centimetre analysis. Complete historical models and verified bound CSV values can be replayed under their saved definitions; `scale_mode="saved"` does not invent missing final parameters.

### 16.2.2 Read and analyze the data in Python

This Python standard-library example reads an annotation file and computes path length in pixels, observed duration, and mean speed for each trajectory. Choose a reviewed file and confirm the analysis window and timing. It uses box centers and accumulates intervals only between consecutive frames with valid positions at both ends. Review duplicate frame numbers before choosing a record to include. The example reads one file, so that file identifies the project. This introductory example is for raw pixels in a fixed-camera, verified-CFR clip. It respects explicit `analysis_keep` exclusions. For registered geometry, identity/repair constraints, or VFR, use the shared Reader in §16.5 instead of extending this minimal reader.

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
            columns = {r[1] for r in db.execute("PRAGMA table_info(reviewed_detections)")}
            keep = "analysis_keep" if "analysis_keep" in columns else "1 AS analysis_keep"
            query = f"""
                SELECT frame, track_id, x, y, {keep}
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


def keep_observation(row):
    value = row.get("analysis_keep")
    if str(value).strip().lower() in ("false", "no"):
        return False
    try:
        return float(value) != 0.0
    except (TypeError, ValueError):
        return True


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
        if not keep_observation(row):
            track[frame] = None
            continue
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

### 16.2.4 Coordinates and reference systems

Establish whether a position represents the box centre or a body landmark. Distinguish raw source pixels, Camera-registered pixels, Origin-relative pixels and centimetres. Camera may be disabled for a fixed camera; use fixed scene features to verify registration when it moves. See [Scale](09_Scale_Operations.md), [Camera](10_Camera_Operations.md) and [Markers](11_Markers_and_Events_Operations.md). Match axes, units, origins and measurement domains before comparing results.

#### 16.2.4.1 Read data and check the contract

SQLite uses the shared registration API. To exchange registered coordinates, choose Registered metric CSV (*.csv) in Save as and retain its matching `.metadata.json`. The reader checks snapshot and contract IDs and Camera/Scale/Marker evidence. Version 2 `registered_hive` is Hive-relative; version 3 `registered_origin` uses the single Origin. Compare markers, axes, reference frame, ROI and evidence fingerprints before merging. Do not duplicate Camera/Scale formulas in private analysis or silently treat unverified x_cm/y_cm as registered results.

Raw x/y are source box centres. `registered_x_px/registered_y_px` are stable image positions; `origin_relative_x_px/origin_relative_y_px` use Origin as zero. Metric coordinates follow the same Camera→Scale→Origin chain. Model quality and mathematical validity are distinct.

#### 16.2.4.2 Saved results, historical projects and the analysis boundary

Neither the default `scale_mode='analysis_compatibility'` nor `scale_mode='saved'` performs fitting. The former checks saved results against modern dimensional requirements; the latter can replay a historical model with sufficient final parameters, including the historical Projective 1D extension. Preserve complete valid Uniform/Affine/Homography, explicitly defined 2-D Local fields and explicit new `1d_only` intent. Parsing stored coefficients, matrix multiplication/inversion, evaluating a field and calculating track metrics apply a model; they do not select or refit it.

An older directional ruler is upgraded **in the Reviewer or upgrade tool**. Complete longitudinal evidence defaults to equal perpendicular scale at the first tick while retaining the longitudinal gradient. Apply selection confirms that assumption. Missing ticks or actual interval lengths require correction; direction-only angle bars may have no length. Store the reviewed final 2-D parameters before analysis uses them. Readers no longer derive a different model from raw evidence on each load.

| Saved item | Analysis responsibility |
|---|---|
| `scale_calibration.fit_result_version`, model and final matrix/ruler coefficients/field parameters | Validate and directly evaluate the double-precision result; no least-squares call |
| Measurement ROI, transverse assumption, click uncertainty, fit residuals, holdouts and raw evidence | Interpret provenance, quality and domain; no new model selection |
| `camera_anchor_keyframes.resolved_motion` | Verify evidence binding, complete-solution hash and matrix-payload hash; index stored transforms and quality by source-picture number |
| Raw anchors and ruler clicks with frame/PTS provenance | Retain for later Reviewer edits; not analysis-time solver inputs |
| Exact source PTS and source identity | Establish physical time; retain nominal-time labels and limits when absent |

An enabled Camera with a missing, corrupt or stale saved solution cannot silently become a newly fitted result or a valid identity transform. Those frames have no registered centimetres. Explicit Camera Off for a stationary source is a valid identity assumption.

Changing a Camera model does not necessarily invalidate Scale: when the calibration is explicitly defined in one fixed source picture, that picture's pixel-to-cm map is unchanged; Camera changes how other pictures are registered to it. Record the binding basis. Multi-picture or ambiguous evidence still needs re-registration and review. No invalid Camera frame becomes valid through this exception.

**Batch upgrades: preflight, review, then publish independent revisions**

Start with a read-only inventory: `python scripts/plan_scale_migration.py sample.sqlite --out migration_plan`. This samples records and does not replace publication-time validation. Run the full-row preflight with `python scripts/write_scale_migration.py --manifest projects.json --out review_plan`. The manifest is a JSON list: each entry requires `source` and may include `video`, `bout_id`, `analysis_range` and `source_sha256`. A registered Boutlist may supply `scale_px_per_cm` only when no calibration is present. A supplied video is checked for its actual decoded pictures and PTS; without it, nominal FPS is not described as verified timing.

| Preflight case | Action |
|---|---|
| Complete, readable historical 2-D model or explicit 1-D intent | Preserve the model. Freeze the existing Camera policy if necessary; missing modern labels alone do not trigger model replacement |
| Complete longitudinal intervals but no transverse scale evidence | Build a complete 2-D candidate using equal transverse scale at the first tick, retaining the longitudinal gradient; automatic publication is available when all numerical and domain checks pass without review items |
| Ordinary clicks inside the accepted error budget, with only informational residual warnings and a complete valid mapping | Preserve the point warnings and allow automatic migration; a yellow warning alone is not a failed model |
| Complete candidate needing a shared primary-ruler interval budget, uncertain holdout predictions or other conditional review | `needs_review`; inspect the candidate and per-ruler diagnostics, then confirm the current `approval_id`. Keep the chosen model and original clicks |
| Missing ticks, missing declared interval lengths, corrupt matrix, conflicting clock or unidentifiable measurement space | A specific blocked/pending state; restore the missing evidence rather than overriding it with a larger uncertainty or approval token |
| Complete Scale and Camera with only a manual Origin lacking its source observation frame | Pending by default. Explicit `publication_scope: "geometry_only"` saves final transforms with `geometry_published=true` and `analysis_ready=false`; it does not invent an Origin or valid origin-relative centimetres |
| A saved final Camera solution covers only part of the declared window, with a valid Scale and no other invalid source IDs or Scale mapping errors | Standard analysis publication still requires review. Explicit `publication_scope: "geometry_only"` can publish an independent geometry copy, retaining all raw rows and invalid frame states; valid frames remain readable. `analysis_ready=false`; unregistered frames never become valid metric coordinates. A window with no registered frame remains unpublished |

The report separates all-row status from status in the analysis window and records Camera coverage, coordinate changes, model fingerprints, source identity and an `approval_id`. Extrapolated points are counted separately. Their presence alone does not reject a complete model or convert them into in-domain observations; analysis still uses the stated domain and admission policy.

For a deliberate Local field to Homography change, specify `"target_model": "homography"`, inspect the report and supply its `approval_id`. The same review mechanism accepts a complete directional-upgrade candidate requiring conditional review without `target_model`. Ordinary in-budget `noise_tolerated_ruler_observation` / `noise_tolerated_residual` warnings alone do not require manual approval. Shared interval budgets, uncertain holdouts, ambiguity and unknown review reasons still do. Approval binds the original revision, final model, Camera, clock, analysis range, click uncertainty and exclusion receipt. Changed inputs require a fresh preflight. Complete historical 2-D models are not automatically refitted.

A reviewed per-click uncertainty can be supplied as `click_sigma_px` for a directional upgrade or an explicit model target. It is a justified standard deviation for one click, not a number automatically increased until a fit passes. The report and SQLite revision record the prior value, requested value and source; raw points and physical interval lengths remain unchanged. Changing uncertainty on a complete model requires an explicit model target to avoid accidental recalibration.

Historical rows with picture IDs such as `-2/-1/0` before the declared window can be retained with an explicit exclusion receipt. Supply `analysis_range`, `invalid_rows_policy: "preserve_exclude_outside_analysis"` and a nonempty `invalid_rows_reason`. The original table and IDs remain intact; the receipt stores source row positions, frame IDs, count and an evidence hash. Fractional IDs inside the window or unknown IDs that cannot be located in time remain blocked. Do not guess a frame shift. Acceptance applies to the declared window.

Add `--apply` to publish independently validated SQLite copies. Prefer separate preflight and publication directories: a different report cannot overwrite an earlier one. Copies include committed WAL records, preserve the entire annotation table and prior geometry, and are reopened with Scale and Camera solving disabled to compare coordinates, statuses and contracts. Reusing an existing output also checks all revision metadata and historical provenance, not merely its revision ID.

`written-revisions.json` reports `publication_summary` counts for saved geometry, analysis-ready published projects, geometry-only published projects and unpublished projects. `geometry_ready` means the stated window has usable geometry and source-frame coverage. `metric_time_ready` requires verified PTS or an evidenced CFR declaration. Only both together make `analysis_ready=true`; study-specific inclusion rules still apply. Unverified nominal FPS permits saving geometry, but the project stays out of the analysis-ready registry. An apply exit code of 0 means every item was published with `analysis_ready=true` (both geometry and timing ready); 1 means review or geometry-only completion remains; 2 means a blocking error occurred.

When source inspection establishes genuine CFR, the manifest can include `confirmed_cfr_fps` and nonempty `timing_evidence`. The declaration and its evidence are stored in SQLite and retain `user_confirmed_cfr` after reopening. Existing PTS takes precedence. A 50i label is not a declaration of 50 decoded pictures per second, and an average VFR rate cannot replace the source clock.

To finish an Origin-only case, open the source video in the Reviewer, record or verify Origin/Hive on an identifiable picture and save its source observation frame. Do not default an unknown frame to picture 1 or replace a previously defined Hive with an arbitrary image origin. Complete Scale and Camera results remain reusable; adding this provenance does not mean the entire ruler failed.

Rows without final Scale parameters are marked `excluded_needs_scale_upgrade`, not admitted to centimetre statistics. Registered CSV requires the matching sidecar, valid coordinate contract and solution identity. Replaying stored historical CSV values does not trigger fitting. Keep the original database, contract and analysis outputs when saving a new revision.

#### 16.2.4.3 Determine which metrics are supported

Check `coordinate_dimension`, `coordinate_unit`, `metric_status` and `metric_quality`:

| Dimension and unit | Data and supported metrics |
|---|---|
| `2d`, `cm` | `registered_x_cm/registered_y_cm`; distance, 2-D direction, area and Voronoi require the same valid 2-D contract |
| `1d`, `cm_along_ruler` | `registered_ruler_s_cm`, normalized by the reader to `ruler_s_cm`; along-ruler positions, signed displacement, absolute steps, speed, path length, reversals and interval duration; no 2-D area, bearing or transverse distance |
| `pixel` | Registered or raw pixels; declare the actual space and unit and do not pool with centimetres |

`ruler_datum` identifies whether the ruler zero is Origin's projection or the first tick. Group 1-D tracks by class and ID. A reversal compares two consecutive admitted along-ruler steps. `reversal_pairs` counts these opportunities; leave `reversals` missing when none exist, not zero. Mean speed is the sum of valid steps with reliable time divided by their total duration; leave it missing if there are no valid steps. `metric_status=valid` is valid within the declared domain; `extrapolated` is calculable outside that domain; do not treat `camera_unregistered`, `scale_invalid` or similar states as valid metric coordinates. `metric_quality`, e.g. `conditional_plane`, `exploratory_local_field` or `legacy_*`, describes assumptions/evidence, not a blanket exclusion rule.

#### 16.2.4.4 Compare strict and extrapolated analysis

The default includes valid in-domain points. Historical projects without an ROI default to the reference-image rectangle; Camera coverage can extend beyond it. Check the physical measurement area rather than automatically enlarging it to improve admission rates. Mathematically valid extrapolation can be used in a separate sensitivity analysis; retain its status and count. Run this example from the installed example directory with a working copy.

~~~python
from pathlib import Path
from utils.readers import read_sqlite, read_csv

path = Path("reviewed.sqlite")
strict = read_sqlite(path)
expanded = read_sqlite(path, include_extrapolated=True)
legacy = read_sqlite(path, scale_mode="saved")
for result in (strict, expanded, legacy):
    print(result.attrs.get("analysis_geometry_qc"))
    print(result.attrs.get("time_basis"), result.attrs.get("time_verified"))
    if "ruler_s_cm" in result:
        print(result[["frame", "ruler_s_cm", "ruler_distance_cm", "ruler_velocity_cm_s"]].head())
    else:
        print(result.loc[result.point_valid, ["frame", "track_id", "x", "y"]].head())
# Read CSV with its matching metadata JSON:
# read_csv(Path("reviewed.csv"), metadata_path=Path("reviewed.metadata.json"))
~~~

Record original/effective fingerprints, assumption source, extrapolation counts and admission denominators. Inspect coordinate differences by project, interval and metric, not just means. Keep derived and historical results in separate directories.

The public Reader respects explicit `analysis_keep=0/false` in both 2-D and 1-D records. It retains stored coordinates but labels the rows `excluded_analysis_keep`, excluding them from `point_valid` and the admitted denominator.

#### 16.2.4.5 Reference markers, FOV and time-dependent metrics

Targets and Hive/other reference markers use the single Origin. `target_global - reference_global` gives a relative vector; its norm is distance. Bearing may use global +X or an optional reference direction, which does not establish another coordinate system. Project actual visible image boundaries through the same Camera, Scale and Origin mapping as tracks; report visible footprint and the part inside the measurement domain separately. Local field/legacy areas describe their fitted coordinate charts. If boundary, interior or inverse checks fail, mark affected footprint metrics missing. Use the same footprint for boundary distance and clipped Voronoi cells, including holes and disconnected components.

When the source video has a verified picture index, Save and Save as record the decoded-picture PTS and a source fingerprint even with Camera off. Use those PTS in `geometry_time_us` and check `timeline.timestamp_source`. The reader reports conflicts between exact indexes or their source fingerprints. For an older registered CSV, a verified clock can update timestamps independently of the coordinate definition. Historical `fps_derived` is based on nominal FPS, not necessarily reliable real time: 50i fields/s are not decoded pictures/s, and average VFR rate does not replace PTS. Verify the source timebase before interpreting thresholds in physical seconds. Camera unregistered/source-fallback frames retain raw pixels but no registered centimetres. Split continuous distance and speed at invalid intervals; label any explicit interpolation. See §16.2.3 and §16.3 for windows and denominators.

If the source has been independently confirmed to have a constant 25 decoded pictures/s, use `read_sqlite(path, assume_cfr=True, fps=25)` (likewise for CSV) to correct the nominal rate. The contract records `user_confirmed_cfr`; the source file is unchanged, and PTS takes precedence. Do not reuse 25 for other sources or VFR. `rate_verified=false` marks nominal time that still needs verification. This corrects the analysis clock, not the saved Camera fit; review Camera separately when its recovery thresholds depend on time.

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

Download `AnnotationReviewer-analysis-example.zip` from the matching Reviewer release and open the extracted `analysis_example` directory. You can also use `examples/analysis_example` from that release's tag in the public trial channel. Keep the complete example, including `backend/`, together. Use Python 3.11 or later. [Public trial channel releases](https://github.com/trhy123/annotation-reviewer-release/releases)

| Path | Purpose |
| --- | --- |
| `README.md`, `README_zh.md`, `ANALYSIS_GUIDE.md`, `ANALYSIS_GUIDE_zh.md` | English and Chinese quick starts and full guides to readers, metrics, and statistics. |
| `requirements.txt` | Dependencies of the example scripts and regression tests. |
| `backend/pyproject.toml`, `backend/src/` | Shared backend build and dependency settings, installable module sources, and their release manifest. |
| `boutlist.csv`, `analysis_config.json` | Input paths and frame windows, and unit-specific thresholds and resource limits. |
| `generate_demo.py`, `demo_geometry.py` | Generate synthetic inputs and check the geometry, timing, and measurements against known values. |
| `analyze_samples.py`, `aggregate_statistics.py` | Analyze a batch with one or more workers and summarize a completed run. |
| `run_all.bat`, `run_analysis.bat`, `run_statistics.bat` | Windows entry points for the full demo, analysis, and statistics. |
| `utils/`, `tests/` | Reusable reading and metrics utilities and the regression tests. |
| `inputs/`, `output/` | Directories created locally for synthetic inputs and run results. |

`pyproject.toml` tells `pip` how to build the backend, which Python versions it supports, and which libraries it needs. A `.whl` is the prebuilt installable backend. To use it, replace the first command below with `python -m pip install "path/to/the-downloaded-file.whl" -r requirements.txt`, using the actual filename from the same release. The example scripts and synthetic generator are in the ZIP. The example follows the Reviewer release, and the backend's wheel version and source commit identify the installed backend.

Run these commands in the example directory with your project's Python interpreter.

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

Each analysis prints a new `output/run_*/` directory. Statistics uses the latest run under the default output directory. Pass the printed path with `--run-dir` to select a specific run. The Windows shortcuts `run_all.bat`, `run_analysis.bat` and `run_statistics.bat` use the same scripts after installation.

| Synthetic input | What to check |
| --- | --- |
| `demo_pause.csv` and its sidecar | A stop followed by movement. The source time column has explicit synthetic timing evidence. |
| `demo_gap.sqlite` | Frame 5 is repaired and labelled. The gap at frames 9–11 remains separate. |
| `demo_geometry.sqlite` | Saved affine Scale, translating/rotating/rescaling Camera, Origin, Hive alias and an independent beacon. Variable picture PTS take precedence over the nominal 50 FPS. Six of eight positions are admitted and contribute three steps, 11 cm in 0.20 s at 55 cm/s. |
| `demo_geometry.csv` and its sidecar | A registered export of the same geometry case. Check it with `python demo_geometry.py --input inputs/demo_geometry.csv`. Include only one representation of this case in a statistical run. |
| `demo_ruler.sqlite` | Explicit ruler-only coordinates give 3 cm travelled and one reversal. The nominal clock supplies no duration or speed. |

The geometry verifier also checks the independently specified beacon distances, full reference-frame image footprint (384 cm²) and its intersection with the measurement domain (168 cm²). The tests disable Scale and Camera fit entry points during readback and compare both file formats with the independent truth file. The generator builds synthetic annotations and a synthetic picture clock, so the exercise does not require a source video.

### 16.5.2 Reuse the reader and choose eligible metrics

Copy `utils/` into a project, install the shared backend from the same release, and install the dependencies from `requirements.txt`. Use the saved Camera and Scale result for registration. Define your study's regions, behavioural metrics and statistical units on that coordinate contract.

```python
from utils import assign_segments, calculate_kinematics, load_trajectory

points = load_trajectory("inputs/demo_geometry.sqlite")
contract = points.attrs["metadata"]["metric_coordinate_contract"]
print(contract["coordinate_dimension"], contract["coordinate_unit"])
print(points.attrs["time_basis"], points.attrs["time_verified"])
print(points["analysis_admission"].value_counts())

# This is a 2-D example. Segmentation retains all source rows and their boundaries.
steps = calculate_kinematics(assign_segments(points, max_gap_s=0.15))
print(steps[["frame", "step_distance", "step_dt_s", "speed"]])
```

For an explicit ruler, use `ruler_s_cm` and the along-ruler step columns. For uncalibrated data use the declared pixel coordinates. Read `analysis_time_s` for verified positions on the source clock. A nominal `time_s` can remain available for inspection. Use `time_evidence` in the metadata sidecar or reader call to document a separately verified external seconds column. Use `assume_cfr=True, fps=<verified picture rate>` only for known decoded-picture cadence. The example leaves second-based metrics blank without verified time.

Review `point_valid` and the admission counts before computing metrics. Explicit exclusions, unregistered or unsupported geometry and duplicate identities split links. The pixel gap repair uses verified time, a frame bound and a duration bound. Registered rows need individually verified geometry and the example retains their gaps. Set thresholds for each coordinate unit in `analysis_config.json` under `by_unit`.

### 16.5.3 Run batches and trace results

Copy the example to a fresh directory for your data and keep the original inputs. In `boutlist.csv`, give each sample a unique `sample_id` and its `annotation_file` relative to the manifest, or use an absolute path. Optional `metadata_file` names its matching sidecar. `first_frame` and `last_frame` are inclusive source-picture numbers. Choose a different manifest, configuration or destination with `--manifest`, `--config` and `--output`. For a failed batch, correct the issue and rerun the intended manifest into a new run; the statistics command requires a complete run.

Choose workers from measured peak memory and available cores. The example uses separate SQLite readers and output directories with one computation thread per worker. Compare one and two workers on a representative set before scaling up.

| Output | What to audit |
| --- | --- |
| `run_manifest.json` and `sample_manifest.json` | Input hashes, backend version and fingerprint, configuration, input and valid row counts, spatial/timed interval counts, and the saved geometry and timing evidence. |
| `processed_trajectory.csv` | Raw and used positions, exclusion/repair status, segment, verified time and available steps. |
| `individual_summary.csv` | Metrics and denominators per track within each sample. |
| `quality_control.csv`, `movement_bouts.csv`, `zone_occupancy.csv` | Quality and movement reports for 2-D or pixel inputs. Zone durations require configured zones and verified time. |
| `statistics/` | Track summaries, equal-weight sample means and descriptive metrics by dimension and unit. Check `__n_tracks`, `count`, `samples_total` and `samples_missing`. Blank numeric cells indicate missing values. |

## 16.6 Validate and document the method

1. **Check trajectories by hand.** Verify formulas and boundary cases with straight motion, stationary positions, a return trip, missing frames, and a boundary crossing. After filling one internal missing frame in `demo_gap`, the observed duration is 0.7 s, the path length is 28 px, and mean speed is 40 px/s. An isolated position at the end helps locate the target and contributes no duration without an adjacent valid interval.
2. **Verify with real clips.** Check that SQLite and CSV exports of the same annotations yield consistent frames, IDs, and coordinates. Include manual tracks, missing metadata, camera motion, and occlusions. Review clips near decision thresholds against the calculated classifications.
3. **Reproduce the results.** Record input versions and exclusions, the actual timing basis and coordinate space, valid observations, repair and smoothing rules, metric denominators, statistical units, and code version. Rerun a representative sample from its manifest and configuration and compare the main results.
