"""Analyze one manifest, with one independent output directory per sample."""
from __future__ import annotations
import argparse
from pathlib import Path
import json
import math
import re
import tempfile

import numpy as np
import pandas as pd

from utils import assign_segments, calculate_kinematics, classify_stationary
from utils import flag_outliers, interpolate_short_gaps, load_trajectory, smooth_tracks, summarize_bouts
from utils.qc import quality_report
from utils.backend import backend_provenance
from utils.runtime import run_process_tasks, worker_limit, write_manifest
from utils.direction import direction_persistence, path_curvature
from utils.spatial import grid_coverage, zone_occupancy


PROJECT = Path(__file__).resolve().parent
METRICS = ("valid_time_s", "path_length", "mean_speed", "active_time_s", "stationary_time_s",
           "unknown_time_s", "active_fraction", "movement_bouts", "longest_stationary_s",
           "curvature_rad_per_unit", "direction_persistence", "direction_pairs", "grid_coverage",
           "valid_samples", "valid_intervals", "timed_intervals")
RULER_METRICS = ("distance_cm", "displacement_cm", "valid_duration_s", "mean_speed_cm_s",
                 "reversals", "reversal_pairs", "valid_samples", "valid_intervals", "timed_intervals")


def write_sample_manifest(folder, sample, annotation, sidecar, start, end, config, points, *,
                          unit, dimension, input_rows, geometry_qc, step_column, time_column, distance_columns):
    candidate = sidecar or Path(annotation).with_suffix(".metadata.json")
    inputs = [annotation, candidate] if Path(candidate).is_file() else [annotation]
    contract = points.attrs.get("metadata", {}).get("metric_coordinate_contract") or {}
    manifest_contract = {key: contract[key] for key in (
        "id", "version", "space", "axes", "ruler_datum", "markers", "scale",
        "scale_reference_frame", "origin_px_in_scale", "camera_solution_sha256",
        "camera_solution_status", "scale_status", "frame_domain",
    ) if key in contract}
    timeline = contract.get("timeline", {})
    time_available = points.attrs["time_available"]
    write_manifest(folder / "sample_manifest.json", inputs=inputs, config=config,
                   extra=dict(sample_id=sample, time_basis=points.attrs["time_basis"],
                              time_diagnostics=points.attrs.get("time_diagnostics"),
                              time_available=time_available, time_verified=points.attrs["time_verified"],
                              time_evidence=points.attrs.get("time_evidence"),
                              timeline={key: timeline[key] for key in ("decoded_picture_count", "end_us", "fps",
                                        "timestamp_source", "cfr_confirmation") if key in timeline},
                              coordinate_unit=unit, coordinate_dimension=dimension, distance_columns=list(distance_columns),
                              geometry_backend=backend_provenance(), coordinate_contract=manifest_contract,
                              first_frame=start, last_frame=end, geometry_admission=geometry_qc,
                              input_rows=input_rows, analyzed_rows=len(points),
                              valid_points=int(points.point_valid.sum()),
                              spatial_intervals=int(points[step_column].notna().sum()),
                              timed_intervals=int(points[time_column].notna().sum())))


def analyze_sample(task):
    sample, annotation, sidecar, start, end, run_dir, config = task
    points = load_trajectory(annotation, sidecar, assume_cfr=config.get("assume_cfr", False),
                             fps=config.get("fps"), frame_origin=config.get("frame_origin"),
                             time_evidence=config.get("time_evidence"), fps_override_reason=config.get("fps_override_reason"),
                             include_extrapolated=config.get("include_extrapolated", False))
    metadata = points.attrs.get("metadata", {})
    start = metadata.get("analysis_start_frame") if start is None else int(start)
    end = metadata.get("analysis_end_frame") if end is None else int(end)
    points["sample_id"] = sample
    if start is not None:
        points = points[points["frame"] >= start]
    if end is not None:
        points = points[points["frame"] <= end]
    if points.empty:
        raise ValueError("No annotation rows in the selected window.")
    input_rows = len(points)
    time_available = points.attrs["time_available"]
    geometry_qc = (points.analysis_admission.value_counts().to_dict() if 'analysis_admission' in points else {})
    unit = points["coordinate_unit"].iloc[0]
    if unit == 'cm_along_ruler':
        # A sliced interval has no incoming step at its first sample.
        identity = [name for name in ('class', 'track_id') if name in points]
        tracks = points.groupby(identity, dropna=False)
        cut = tracks.cumcount().eq(0)
        clock = 'analysis_time_s' if 'analysis_time_s' in points else 'time_s'
        if time_available:
            duration = tracks[clock].diff()
            gap_limit = config.get("segment_gap_s", np.inf)
            cut |= duration.le(0) | duration.gt(gap_limit + 1e-12)
        else:
            duration = pd.Series(np.nan, index=points.index)
        points.loc[cut, ['ruler_distance_cm', 'ruler_direction', 'ruler_displacement_cm']] = np.nan
        dt = duration.where(points.ruler_distance_cm.notna() & duration.gt(0))
        points['ruler_velocity_cm_s'] = points.ruler_displacement_cm / dt
        points['ruler_speed_cm_s'] = points.ruler_velocity_cm_s.abs()
        previous_direction = tracks.ruler_direction.shift()
        comparable = points.ruler_direction.notna() & previous_direction.notna()
        points['ruler_reversal'] = (points.ruler_direction * previous_direction).lt(0).astype('boolean').where(comparable)
        points['timed_distance_cm'] = points.ruler_distance_cm.where(dt > 0)
        points['valid_duration_s'] = dt.where(dt > 0)
        summary = tracks[['ruler_distance_cm', 'ruler_displacement_cm', 'timed_distance_cm', 'valid_duration_s']].sum(min_count=1)
        summary = summary.rename(columns={'ruler_distance_cm': 'distance_cm', 'ruler_displacement_cm': 'displacement_cm'})
        summary['mean_speed_cm_s'] = summary.pop('timed_distance_cm') / summary.valid_duration_s
        summary['reversals'] = tracks.ruler_reversal.sum(min_count=1)
        summary['reversal_pairs'] = tracks.ruler_reversal.count()
        summary['valid_samples'] = tracks.point_valid.sum()
        summary['valid_intervals'] = tracks.ruler_distance_cm.count()
        summary['timed_intervals'] = tracks.valid_duration_s.count()
        with tempfile.TemporaryDirectory(prefix=f".{sample}-", dir=run_dir) as staged:
            folder = Path(staged)
            points.to_csv(folder / 'processed_trajectory.csv', index=False)
            summary.assign(sample_id=sample, coordinate_unit=unit, coordinate_dimension='1d').to_csv(
                folder / 'individual_summary.csv')
            write_sample_manifest(folder, sample, annotation, sidecar, start, end, config, points, unit=unit,
                                  dimension='1d', input_rows=input_rows, geometry_qc=geometry_qc,
                                  step_column='ruler_distance_cm', time_column='valid_duration_s', distance_columns=('ruler_s_cm',))
            folder.rename(Path(run_dir) / sample)
        return len(points)
    scale = config.get("fixed_px_per_cm")
    if scale is not None and unit == "pixel":
        if not math.isfinite(scale) or scale <= 0 or isinstance(points.attrs["calibration"], dict):
            raise ValueError("Fixed scale needs a positive verified ratio and a uniform coordinate model.")
        points = points.copy()
        points[["x", "y"]] /= scale
        unit = "cm"
        points["coordinate_unit"] = unit
    dimension = "pixel" if unit == "pixel" else "2d"
    points["coordinate_dimension"] = dimension
    config = {**config, **config.get("by_unit", {}).get(unit, {})}

    input_qc = quality_report(points)
    segment_gap = config["segment_gap_s"]
    max_speed = config.get("max_speed")
    points = flag_outliers(points, max_speed=max_speed, max_gap_s=segment_gap)
    if config.get("exclude_isolated_outliers", False):
        points.loc[points.qc_outlier_reason.eq("isolated_excursion"), "point_valid"] = False
    if time_available and config["max_gap_frames"] > 0 and 'camera_frame_status' not in points:
        points = interpolate_short_gaps(points, max_gap_s=config.get("max_gap_s", segment_gap),
                                        max_gap_frames=config["max_gap_frames"], max_speed=max_speed)
    points = assign_segments(points, max_gap_s=segment_gap)
    points["point_valid"] = points.segment_id.ge(0)
    columns = ("x", "y")
    if time_available and config.get("smooth_sigma_s"):
        points = smooth_tracks(points, sigma_s=config["smooth_sigma_s"])
        columns = ("x_smooth", "y_smooth")
    points = calculate_kinematics(points, coordinate_columns=columns)
    radius = config.get("stationary_radius")
    if time_available and radius is not None:
        points = classify_stationary(points, radius=radius, min_duration_s=config["stationary_min_duration_s"],
                                     exit_radius=config.get("stationary_exit_radius"), columns=columns)
    else:
        points["motion_state"] = "unknown"
    bouts = summarize_bouts(points)

    metrics = []
    for track, g in points.groupby("track_id", sort=True):
        valid_time = g.step_dt_s.sum(min_count=1)
        distance = g.step_distance.sum(min_count=1)
        timed_distance = g.loc[g.step_dt_s.notna(), 'step_distance'].sum(min_count=1)
        known = g.motion_state.isin(("movement", "stationary")) & g.step_dt_s.notna()
        unknown = valid_time - g.step_dt_s[known].sum()
        active = g.step_dt_s[g.motion_state.eq("movement")].sum() if known.any() else np.nan
        stationary = g.step_dt_s[g.motion_state.eq("stationary")].sum() if known.any() else np.nan
        these_bouts = bouts[bouts.track_id.eq(track)]
        stationary_bouts = these_bouts[these_bouts.state.eq("stationary")]
        lag = config.get("direction_lag_distance")
        direction = direction_persistence(g, lag_distance=lag, columns=columns) if lag else {"value": np.nan, "n_pairs": 0}
        grid = config.get("grid")
        coverage = grid_coverage(g, **grid)["coverage"] if grid else np.nan
        metrics.append(dict(sample_id=sample, track_id=track, coordinate_unit=unit,
                            coordinate_dimension=dimension,
                            valid_time_s=valid_time, path_length=distance,
                            mean_speed=timed_distance / valid_time if valid_time > 0 else np.nan,
                            active_time_s=active, stationary_time_s=stationary,
                            unknown_time_s=max(0., unknown) if pd.notna(unknown) else np.nan,
                            active_fraction=active / (active + stationary) if active + stationary > 0 else np.nan,
                            movement_bouts=int(these_bouts.state.eq("movement").sum()) if known.any() else np.nan,
                            longest_stationary_s=stationary_bouts.duration_s.max(),
                            curvature_rad_per_unit=path_curvature(g, columns=columns)["value"],
                            direction_persistence=direction["value"], direction_pairs=direction["n_pairs"],
                            grid_coverage=coverage, valid_samples=int(g.point_valid.sum()),
                            valid_intervals=int(g.step_distance.notna().sum()),
                            timed_intervals=int(g.step_dt_s.notna().sum())))

    # A sample is visible to statistics only after its complete output is in place.
    with tempfile.TemporaryDirectory(prefix=f".{sample}-", dir=run_dir) as staged:
        folder = Path(staged)
        points.to_csv(folder / "processed_trajectory.csv", index=False)
        bouts.to_csv(folder / "movement_bouts.csv", index=False)
        pd.DataFrame(metrics, columns=["sample_id", "track_id", "coordinate_unit", "coordinate_dimension", *METRICS]).to_csv(
            folder / "individual_summary.csv", index=False)
        pd.DataFrame([{"stage": "input", **input_qc},
                      {"stage": "processed", **quality_report(points)}]).to_csv(folder / "quality_control.csv", index=False)
        if time_available and (zones := config.get("radial_zones")):
            zone_occupancy(points, center=zones["center"], zones=zones["zones"], columns=columns).to_csv(
                folder / "zone_occupancy.csv", index=False)
        write_sample_manifest(folder, sample, annotation, sidecar, start, end, config, points, unit=unit,
                              dimension=dimension, input_rows=input_rows, geometry_qc=geometry_qc,
                              step_column='step_distance', time_column='step_dt_s', distance_columns=columns)
        folder.rename(Path(run_dir) / sample)
    return len(points)


def _resolve(path, relative_to):
    return (relative_to / path).resolve()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=PROJECT / "boutlist.csv")
    parser.add_argument("--config", type=Path, default=PROJECT / "analysis_config.json")
    parser.add_argument("--output", type=Path, default=PROJECT / "output")
    parser.add_argument("--workers", type=int)
    args = parser.parse_args(argv)
    geometry_backend = backend_provenance()
    config = json.loads(args.config.read_text(encoding="utf-8-sig"))
    rows = pd.read_csv(args.manifest, dtype=str, encoding="utf-8-sig", keep_default_na=False)
    if rows.empty:
        parser.error("The input boutlist has no samples.")
    if not {"sample_id", "annotation_file"} <= set(rows.columns):
        parser.error("The boutlist requires sample_id and annotation_file.")
    samples = rows.sample_id.str.strip()
    if samples.str.casefold().duplicated().any() or not samples.map(
            lambda key: bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", key))).all():
        parser.error("Use unique sample IDs containing letters, digits, underscores or hyphens.")
    workers = worker_limit(cpu_budget=args.workers if args.workers is not None else config.get("workers", 1),
                           memory_budget_mb=config.get("memory_budget_mib"),
                           estimated_task_mb=config.get("task_peak_mib"),
                           reserve_cpus=0 if args.workers is not None else 1)
    if not workers:
        parser.error("The configured resource budget cannot start even one sample.")
    args.output.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="run_", dir=args.output.resolve()))
    tasks = []
    for sample, row in zip(samples, rows.to_dict("records")):
        directory = args.manifest.resolve().parent
        sidecar = _resolve(row["metadata_file"], directory) if row.get("metadata_file") else None
        settings = config.copy()
        if any(key in row for key in ("confirmed_fps", "time_evidence", "frame_origin", "fps_override_reason")):
            settings.update(assume_cfr=bool(row.get("confirmed_fps")), fps=row.get("confirmed_fps") or None,
                            frame_origin=row.get("frame_origin") or None, time_evidence=row.get("time_evidence") or None,
                            fps_override_reason=row.get("fps_override_reason") or None)
        tasks.append((sample, _resolve(row["annotation_file"], directory), sidecar,
                      row.get("first_frame") or None, row.get("last_frame") or None, run_dir, settings))
    results = run_process_tasks(analyze_sample, tasks, max_workers=min(workers, len(tasks)), inner_threads=1)
    statuses = [{"sample_id": task[0], "rows": result.get("result"), "error": result.get("error", "")}
                for task, result in zip(tasks, results)]
    write_manifest(run_dir / "run_manifest.json", inputs=[args.manifest, args.config], config=config,
                   extra={"workers": min(workers, len(tasks)), "samples": statuses,
                          "geometry_backend": geometry_backend})
    print(run_dir)
    for status in statuses:
        if status["error"]:
            print(f"{status['sample_id']}: {status['error']}")
    return int(any(not result["ok"] for result in results))


if __name__ == "__main__":
    raise SystemExit(main())
