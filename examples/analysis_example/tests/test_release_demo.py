"""Release regressions for saved geometry, trusted time, repair and spawned workers."""
import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd
import pytest

from aggregate_statistics import main as aggregate
from analyze_samples import analyze_sample, main as analyze
from demo_geometry import verify_geometry
from generate_demo import generate, write_sqlite
from utils import assign_segments, calculate_kinematics, interpolate_short_gaps
from utils.backend import backend_module
from utils.readers import read_csv, read_sqlite


PROJECT = Path(__file__).resolve().parents[1]


def invoke(script, *args, cwd, check=True):
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    return subprocess.run([sys.executable, str(PROJECT / script), *map(str, args)], cwd=cwd, env=env,
                          check=check, capture_output=True, text=True, encoding="utf-8")


@pytest.fixture
def demos(tmp_path):
    path = tmp_path / "inputs"
    generate(path)
    return path


def test_geometry_uses_saved_plane_and_reviewed_camera(demos):
    rows = read_sqlite(demos / 'demo_geometry.sqlite')
    meta = rows.attrs['metadata']
    camera = meta['camera_anchor_keyframes']
    assert camera['review']['policy'] == backend_module('core.camera_geometry').CAMERA_REVIEW_POLICY
    assert camera['review']['timeline']['pts_us'] == meta['geometry_timeline']['pts_us']
    assert meta['scale_calibration']['geometry_engine_version'] == backend_module('core.scale_calibration').PLANAR_SCALE
    assert set(meta['info_points']['markers']) == {'origin', 'beacon'}


def test_saved_geometry_and_csv_use_no_fit(demos, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Analysis tried to solve instead of applying a saved transform")
    for module, names in {
        "core.scale_calibration": ("fit_ruler_line", "ruler_line_calibration", "fit_directional_scale", "_fit_line_run",
                                   "fit_planar_calibration", "_lm_fit", "derive_calibration", "fixed_local_field"),
        "core.camera_geometry": ("fit_camera_motion", "saved_camera_motion"),
        "core.camera_solution": ("freeze_camera_solution", "saved_camera_motion"),
    }.items():
        for name in names:
            monkeypatch.setattr(backend_module(module), name, forbidden)
    sqlite, csv, truth = (demos / name for name in ("demo_geometry.sqlite", "demo_geometry.csv", "demo_geometry_truth.json"))
    before = sqlite.read_bytes()
    from_sqlite = verify_geometry(sqlite, truth)
    from_csv = verify_geometry(csv, truth)
    assert from_sqlite.keys() == from_csv.keys()
    for key, value in from_sqlite.items():
        if isinstance(value, float) or key == 'distance_to_marker_cm':
            np.testing.assert_allclose(value, from_csv[key], atol=1e-8)
        else:
            assert value == from_csv[key]
    assert sqlite.read_bytes() == before
    assert read_sqlite(sqlite, include_extrapolated=True).loc[lambda df: df.point_valid, "frame"].tolist() == [
        1, 2, 3, 4, 5, 7, 8]


@pytest.mark.parametrize(("kind", "clock", "expected_duration"), [
    ("2d", {}, None),
    ("2d", {"geometry_timeline": {"cfr_confirmation": {"fps": 25, "source": "known source",
                                                     "evidence": "25 decoded pictures each second"}}}, .08),
    ("2d", {"geometry_timeline": {"pts_us": [0, 40000, 80000], "end_us": 120000}}, .08),
    ("2d", {"geometry_timeline": {"pts_us": [0, 40000, 140000], "end_us": 200000}}, .14),
    ("pixel", {}, None),
])
def test_nominal_fps_and_verified_source_time(tmp_path, kind, clock, expected_duration):
    source = tmp_path / "motion.sqlite"
    meta = dict(info_video=dict(width=100, height=100, fps=50, total_frames=3), **clock)
    if expected_duration is not None:
        meta['geometry_timeline']['experiment_time'] = dict(mode='original', evidence='synthetic original')
    if kind == "2d":
        meta["scale_calibration"] = 10.
    write_sqlite(source, pd.DataFrame(dict(frame=[1, 2, 3], track_id=1, x=[10., 20., 30.], y=10.)), meta)
    analyze_sample(("motion", source, None, None, None, tmp_path,
                    dict(max_gap_frames=1, segment_gap_s=.25, stationary_radius=1, stationary_min_duration_s=.10)))
    result = pd.read_csv(tmp_path / "motion/individual_summary.csv").iloc[0]
    assert result.path_length == (2 if kind == "2d" else 20)
    if expected_duration is None:
        assert result.valid_time_s == pytest.approx(.04)
        assert result.mean_speed == pytest.approx((2 if kind == '2d' else 20) / .04)
        assert result.timed_intervals == 2
    else:
        assert result.valid_time_s == pytest.approx(expected_duration)
        assert result.mean_speed == pytest.approx(2 / expected_duration)
    manifest = json.loads((tmp_path / "motion/sample_manifest.json").read_text(encoding="utf-8"))["extra"]
    assert manifest["time_verified"] == (expected_duration is not None)


def test_external_seconds_preserve_evidence_status(tmp_path):
    path = tmp_path / "external.csv"
    pd.DataFrame(dict(frame=[1, 2, 3], track_id=1, x=[1., 2., 3.], y=1., timestamp_s=[0., .08, .1])).to_csv(path, index=False)
    for evidence in (None, "Timestamps independently matched to decoded pictures."):
        points = read_csv(path, time_evidence=evidence)
        steps = calculate_kinematics(assign_segments(points))
        assert steps.step_distance.sum() == 2
        assert steps.step_dt_s.count() == 2
        assert points.attrs['time_verified'] == bool(evidence)


@pytest.mark.parametrize("blocked", ["analysis_keep", "metric_status", "analysis_duplicate_flag", "repair_no_link_before"])
def test_repair_protects_hard_boundaries(tmp_path, blocked):
    path = tmp_path / "blocked.csv"
    source = pd.DataFrame(dict(frame=[1, 2, 3], track_id=1, x=[1., np.nan, 3.], y=1., time_s=[0., .1, .2]))
    source[blocked] = {
        "analysis_keep": [1, 0, 1],
        "metric_status": ["valid", "camera_unregistered", "valid"],
        "analysis_duplicate_flag": [False, True, False],
        "repair_no_link_before": [False, True, False],
    }[blocked]
    source.to_csv(path, index=False)
    points = read_csv(path, time_evidence="Synthetic timestamps.")
    repaired = interpolate_short_gaps(points, max_gap_s=.25, max_gap_frames=1)
    assert repaired.point_valid.tolist() == [True, False, True]
    assert repaired.point_source.eq("observed").all()
    linked = calculate_kinematics(assign_segments(repaired, max_gap_s=.25))
    assert linked.step_distance.isna().all()


@pytest.mark.parametrize("sample", ["demo_ruler", "demo_geometry", "empty"])
def test_statistics_for_one_dimension_or_no_usable_points(tmp_path, demos, sample):
    source = demos / (sample + ".sqlite")
    if sample == "empty":
        write_sqlite(source, pd.DataFrame(dict(frame=[1, 2], track_id=1, x=[1., 2.], y=1., analysis_keep=0)), {})
    analyze_sample((sample, source, None, None, None, tmp_path, dict(max_gap_frames=0, segment_gap_s=.15)))
    (tmp_path / "run_manifest.json").write_text(json.dumps(dict(extra=dict(samples=[dict(sample_id=sample, error="")]))),
                                               encoding="utf-8")
    aggregate(["--run-dir", str(tmp_path)])
    stats = pd.read_csv(tmp_path / "statistics/descriptive_summary.csv").set_index("metric")
    if sample == "demo_ruler":
        assert "path_length" not in stats.index
        assert stats.at["distance_cm", "mean"] == 3.
        assert stats.at["reversals", "mean"] == 1.
        assert stats.at["mean_speed_cm_s", "mean"] == pytest.approx(75.)
        assert stats.at["mean_speed_cm_s", "samples_missing"] == 0
    else:
        assert "distance_cm" not in stats.index
        assert stats.at["path_length", "count"] == (0 if sample == "empty" else 1)


@pytest.mark.parametrize(("keep", "last_x", "expected_count", "expected_pairs"), [
    ([0, 0, 0], 20., None, 0),
    ([1, 1, 0], 20., None, 0),
    ([1, 1, 1], 20., 1, 1),
    ([1, 1, 1], 40., 0, 1),
])
def test_ruler_reversal_requires_comparable_steps(tmp_path, keep, last_x, expected_count, expected_pairs):
    from demo_geometry import ruler_fixture
    rows, meta = ruler_fixture()
    rows.loc[rows.frame == 3, 'x'] = last_x
    rows['analysis_keep'] = keep
    source = tmp_path / 'ruler.sqlite'
    write_sqlite(source, rows, meta)
    analyze_sample(('ruler', source, None, None, None, tmp_path,
                    dict(max_gap_frames=0, segment_gap_s=.15)))
    result = pd.read_csv(tmp_path / 'ruler/individual_summary.csv').iloc[0]
    assert result.reversal_pairs == expected_pairs
    if expected_count is None:
        assert pd.isna(result.reversals)
    else:
        assert result.reversals == expected_count
    (tmp_path / 'run_manifest.json').write_text(json.dumps(dict(extra=dict(samples=[dict(sample_id='ruler', error='')]))), encoding='utf-8')
    aggregate(['--run-dir', str(tmp_path)])
    stat = pd.read_csv(tmp_path / 'statistics/descriptive_summary.csv').set_index('metric').loc['reversals']
    assert stat['count'] == int(expected_count is not None)


def test_explicit_two_workers_uses_a_two_core_machine(tmp_path, demos, monkeypatch):
    manifest = tmp_path / "boutlist.csv"
    manifest.write_bytes((PROJECT / "boutlist.csv").read_bytes())
    monkeypatch.setattr(os, "cpu_count", lambda: 2)
    calls = []
    def check_pool(worker, tasks, *, max_workers, inner_threads):
        calls.append(max_workers)
        return [{"ok": True, "result": 1} for _ in tasks]
    monkeypatch.setattr("analyze_samples.run_process_tasks", check_pool)
    assert analyze(["--manifest", str(manifest), "--output", str(tmp_path / "runs")]) == 0
    assert analyze(["--manifest", str(manifest), "--output", str(tmp_path / "runs"), "--workers", "2"]) == 0
    assert calls == [1, 2]


def test_documented_cli_with_sqlite_first_and_spawn(tmp_path):
    # The CLI can be called from a separate working directory without PYTHONPATH.
    inputs = tmp_path / "inputs"
    invoke("generate_demo.py", "--output", inputs, cwd=tmp_path)
    manifest = tmp_path / "boutlist.csv"
    manifest.write_bytes((PROJECT / "boutlist.csv").read_bytes())
    results = []
    for workers in (1, 2):
        completed = invoke("analyze_samples.py", "--manifest", manifest, "--output", tmp_path / "runs",
                           "--workers", workers, cwd=tmp_path)
        run = Path(completed.stdout.strip())
        invoke("aggregate_statistics.py", "--run-dir", run, cwd=tmp_path)
        statuses = json.loads((run / "run_manifest.json").read_text(encoding="utf-8"))["extra"]
        assert statuses["workers"] == workers
        assert [sample["sample_id"] for sample in statuses["samples"]][:2] == ["demo_gap", "demo_pause"]
        assert all(not sample["error"] for sample in statuses["samples"])
        positions = pd.read_csv(run / "demo_gap/processed_trajectory.csv")
        assert positions.loc[positions.point_source.eq("interpolated"), "frame"].tolist() == [5]
        results.append({path.relative_to(run): path.read_bytes() for path in run.rglob("*.csv")})
    assert results[0] == results[1]
    summary = pd.read_csv(run / "statistics/descriptive_summary.csv")
    assert set(summary.coordinate_dimension) == {"1d", "2d", "pixel"}

    mixed = tmp_path / "broken.csv"
    mixed.write_text(manifest.read_text(encoding="utf-8") + "missing,inputs/missing.csv,,,,\n", encoding="utf-8")
    fail = invoke("analyze_samples.py", "--manifest", mixed, "--output", tmp_path / "runs",
                  "--workers", 2, cwd=tmp_path, check=False)
    assert fail.returncode and "missing:" in fail.stdout
    broken_run = Path(fail.stdout.splitlines()[0])
    assert invoke("aggregate_statistics.py", "--run-dir", broken_run, cwd=tmp_path, check=False).returncode
    invoke("aggregate_statistics.py", "--run-dir", broken_run, "--allow-partial", cwd=tmp_path)
    partial = broken_run / "statistics_partial"
    report = json.loads((partial / "status.json").read_text())
    assert report["partial"] and report["failures"][0]["sample_id"] == "missing"
    assert pd.read_csv(partial / "descriptive_summary.csv").partial.all()
