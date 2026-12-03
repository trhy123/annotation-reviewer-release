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

from utils import __version__, assign_segments, calculate_kinematics, classify_stationary
from utils import flag_outliers, interpolate_short_gaps, load_trajectory, smooth_tracks, summarize_bouts
from utils.qc import quality_report
from utils.runtime import run_process_tasks, worker_limit, write_manifest
from utils.direction import direction_persistence, path_curvature
from utils.spatial import grid_coverage, zone_occupancy


PROJECT = Path(__file__).resolve().parent
METRICS = ("valid_time_s", "path_length", "mean_speed", "active_time_s", "stationary_time_s",
           "unknown_time_s", "active_fraction", "movement_bouts", "longest_stationary_s",
           "curvature_rad_per_unit", "direction_persistence", "direction_pairs", "grid_coverage")


def analyze_sample(task):
    sample, annotation, sidecar, start, end, run_dir, config = task
    points = load_trajectory(annotation, sidecar, assume_cfr=config.get("assume_cfr", False),
                             fps=config.get("fps"), frame_origin=config.get("frame_origin"))
    points["sample_id"] = sample
    if start is not None:
        points = points[points["frame"] >= start]
    if end is not None:
        points = points[points["frame"] <= end]
    if points.empty:
        raise ValueError("No annotation rows in the selected window.")
    time_basis = points.attrs["time_basis"]
    unit = points["coordinate_unit"].iloc[0]
    scale = config.get("fixed_px_per_cm")
    if scale is not None and unit == "pixel":
        if not math.isfinite(scale) or scale <= 0 or isinstance(points.attrs["calibration"], dict):
            raise ValueError("Fixed scale needs a positive verified ratio and a uniform coordinate model.")
        points = points.copy()
        points[["x", "y"]] /= scale
        unit = "cm"
        points["coordinate_unit"] = unit

    input_qc = quality_report(points)
    segment_gap = config["segment_gap_s"]
    max_speed = config.get("max_speed")
    points = flag_outliers(points, max_speed=max_speed, max_gap_s=segment_gap)
    if config.get("exclude_isolated_outliers", False):
        points.loc[points.qc_outlier_reason.eq("isolated_excursion"), "point_valid"] = False
    if config["max_gap_frames"] > 0:
        points = interpolate_short_gaps(points, max_gap_s=config["max_gap_s"],
                                        max_gap_frames=config["max_gap_frames"], max_speed=max_speed)
    points = assign_segments(points, max_gap_s=segment_gap)
    columns = ("x", "y")
    if config.get("smooth_sigma_s"):
        points = smooth_tracks(points, sigma_s=config["smooth_sigma_s"])
        columns = ("x_smooth", "y_smooth")
    points = calculate_kinematics(points, coordinate_columns=columns)
    radius = config.get("stationary_radius")
    if radius is not None:
        points = classify_stationary(points, radius=radius, min_duration_s=config["stationary_min_duration_s"],
                                     exit_radius=config.get("stationary_exit_radius"), columns=columns)
    else:
        points["motion_state"] = "unknown"
    bouts = summarize_bouts(points)

    metrics = []
    for track, g in points.groupby("track_id", sort=True):
        valid_time = g.step_dt_s.sum(min_count=1)
        distance = g.step_distance.sum(min_count=1)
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
                            valid_time_s=valid_time, path_length=distance,
                            mean_speed=distance / valid_time if valid_time > 0 else np.nan,
                            active_time_s=active, stationary_time_s=stationary,
                            unknown_time_s=max(0., unknown) if pd.notna(unknown) else np.nan,
                            active_fraction=active / (active + stationary) if active + stationary > 0 else np.nan,
                            movement_bouts=int(these_bouts.state.eq("movement").sum()) if known.any() else np.nan,
                            longest_stationary_s=stationary_bouts.duration_s.max(),
                            curvature_rad_per_unit=path_curvature(g, columns=columns)["value"],
                            direction_persistence=direction["value"], direction_pairs=direction["n_pairs"],
                            grid_coverage=coverage))

    inputs = [annotation]
    candidate = sidecar or Path(annotation).with_suffix(".metadata.json")
    if Path(candidate).is_file():
        inputs.append(candidate)
    # A sample is visible to statistics only after its complete output is in place.
    with tempfile.TemporaryDirectory(prefix=f".{sample}-", dir=run_dir) as staged:
        folder = Path(staged)
        points.to_csv(folder / "processed_trajectory.csv", index=False)
        bouts.to_csv(folder / "movement_bouts.csv", index=False)
        pd.DataFrame(metrics, columns=["sample_id", "track_id", "coordinate_unit", *METRICS]).to_csv(
            folder / "individual_summary.csv", index=False)
        pd.DataFrame([{"stage": "input", **input_qc},
                      {"stage": "processed", **quality_report(points)}]).to_csv(folder / "quality_control.csv", index=False)
        if zones := config.get("radial_zones"):
            zone_occupancy(points, center=zones["center"], zones=zones["zones"]).to_csv(
                folder / "zone_occupancy.csv", index=False)
        write_manifest(folder / "sample_manifest.json", inputs=inputs, config=config, package_version=__version__,
                       extra={"sample_id": sample, "time_basis": time_basis, "coordinate_unit": unit,
                              "first_frame": start, "last_frame": end, "distance_columns": list(columns)})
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
                           estimated_task_mb=config.get("task_peak_mib"))
    if not workers:
        parser.error("The configured resource budget cannot start even one sample.")
    args.output.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="run_", dir=args.output.resolve()))
    tasks = []
    for sample, row in zip(samples, rows.to_dict("records")):
        directory = args.manifest.resolve().parent
        start = int(row["first_frame"]) if row.get("first_frame") else None
        end = int(row["last_frame"]) if row.get("last_frame") else None
        if start is not None and end is not None and start > end:
            parser.error(f"{sample}: first_frame is after last_frame.")
        sidecar = _resolve(row["metadata_file"], directory) if row.get("metadata_file") else None
        tasks.append((sample, _resolve(row["annotation_file"], directory), sidecar, start, end, run_dir, config))
    results = run_process_tasks(analyze_sample, tasks, max_workers=min(workers, len(tasks)), inner_threads=1)
    statuses = [{"sample_id": task[0], "rows": result.get("result"), "error": result.get("error", "")}
                for task, result in zip(tasks, results)]
    write_manifest(run_dir / "run_manifest.json", inputs=[args.manifest, args.config], config=config,
                   package_version=__version__, extra={"workers": min(workers, len(tasks)), "samples": statuses})
    print(run_dir)
    for status in statuses:
        if status["error"]:
            print(f"{status['sample_id']}: {status['error']}")
    return int(any(not result["ok"] for result in results))


if __name__ == "__main__":
    raise SystemExit(main())
