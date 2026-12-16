import json, sqlite3
import numpy as np
import pandas as pd
from utils.readers import load_trajectory
from utils.preprocessing import flag_outliers, interpolate_short_gaps, assign_segments
from utils.movement import calculate_kinematics, classify_stationary, summarize_bouts
from utils.direction import path_curvature, direction_persistence
from utils.spatial import zone_occupancy, grid_coverage
from utils.qc import quality_report


def fixture():
    return pd.DataFrame({"sample_id":"s1", "track_id":"1", "frame":[1,2,3,4,5],
        "time_s":[0.,.1,.2,.3,.4], "x":[0.,1.,np.nan,3.,4.], "y":[0.,0.,np.nan,0.,0.],
        "x_raw":[0.,1.,np.nan,3.,4.], "y_raw":[0.,0.,np.nan,0.,0.], "point_valid":[1,1,0,1,1]})


def test_csv_reader_sidecar(tmp_path):
    p=tmp_path/"a.csv"
    pd.DataFrame({"frame":[1,2],"track_id":[7,7],"x":[10,11],"y":[20,21],"w":[3,3],"h":[4,4]}).to_csv(p,index=False,encoding="utf-8-sig")
    p.with_suffix(".metadata.json").write_text(json.dumps({"fps":10,"frame_numbering":"decoded_order_1_based","coordinate_format":"xywh_center_pixels"}))
    assert load_trajectory(p).time_s.tolist()==[0.,.1]
    d=load_trajectory(p, assume_cfr=True, time_evidence='native synthetic rate')
    assert d.time_s.tolist()==[0.,.1]
    assert d.coordinate_unit.iloc[0]=="pixel"
    assert d.x_raw.tolist()==[10,11]


def test_short_gap_interpolation_preserves_raw_and_segments():
    d=fixture().drop(index=2).reset_index(drop=True)
    d=interpolate_short_gaps(d,max_gap_s=.21,max_gap_frames=1)
    assert len(d)==5
    mid=d[d.point_source=="interpolated"].iloc[0]
    assert mid.x==2
    assert pd.isna(mid.x_raw)
    d=assign_segments(d,max_gap_s=.2)
    assert d.segment_id.nunique()==1


def test_long_gap_breaks_segment_and_no_cross_gap_speed():
    d=fixture().drop(index=2).reset_index(drop=True)
    d.loc[[2, 3], "time_s"] = [2.0, 2.1]
    d=assign_segments(d,max_gap_s=.2)
    assert d.segment_id.nunique()==2
    k=calculate_kinematics(d)
    assert k.speed.notna().sum()==2


def test_stationary_and_metrics():
    d=pd.DataFrame({"track_id":"a","frame":range(10),"time_s":np.arange(10)*.1,
                    "x":np.zeros(10)+np.linspace(-.01,.01,10),"y":np.zeros(10)})
    d=assign_segments(d,max_gap_s=.2)
    s=classify_stationary(d,radius=.1,min_duration_s=.5)
    assert (s.motion_state=="stationary").any()
    s=calculate_kinematics(s)
    assert s.step_distance.fillna(0).sum()<.1
    assert len(summarize_bouts(s))>=1


def test_straight_path_direction_and_spatial():
    d=pd.DataFrame({"track_id":"a","frame":range(6),"time_s":np.arange(6)*.1,
                    "x":np.arange(6,dtype=float),"y":np.zeros(6)})
    d=assign_segments(d,max_gap_s=.2)
    assert path_curvature(d)["value"]==0
    assert direction_persistence(d,lag_distance=1)["value"]==1
    z=zone_occupancy(d,center=(0,0),zones={"near":(0,3),"far":(3,10)})
    assert np.isclose(z.occupancy.sum(),1)
    assert grid_coverage(d,bounds=(-1,-1,10,2),cell_size=1)["visited_cells"]==6


def test_qc_flags_without_deleting():
    d=pd.DataFrame({"track_id":"a","frame":[1,2,3,4],"time_s":[0,.1,.2,.3],
                    "x":[0,1,50,3],"y":[0,0,0,0]})
    out=flag_outliers(d,max_speed=20)
    assert len(out)==len(d)
    assert out.qc_outlier.any()


def test_sqlite_reader_is_read_only_and_uses_dynamic_columns(tmp_path):
    p=tmp_path/"review.sqlite"
    con=sqlite3.connect(p)
    con.execute("PRAGMA application_id=1095911253")  # 0x41524755
    con.execute("PRAGMA user_version=1")
    con.execute("CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
    con.execute("CREATE TABLE reviewed_detections(_review_uid TEXT PRIMARY KEY,_row_hash TEXT NOT NULL,_row_order INTEGER NOT NULL,frame INTEGER,track_id INTEGER,x REAL,y REAL)")
    con.executemany("INSERT INTO metadata VALUES (?,?)",[("columns",json.dumps(["frame","track_id","x","y"])),("json_columns","[]"),("fps","10")])
    con.executemany("INSERT INTO reviewed_detections VALUES (?,?,?,?,?,?,?)",[("a","h",0,1,3,10.,20.),("b","h",1,2,3,11.,20.)])
    con.commit(); con.close()
    before=p.read_bytes()
    d=load_trajectory(p)
    assert d.track_id.tolist()==["3","3"]
    assert d.time_s.tolist() == [0., .1] and not d.attrs['time_verified']
    assert p.read_bytes()==before


def _square_or_fail(value):
    if value == 2:
        raise RuntimeError("synthetic failure")
    return value * value


def test_process_runner_keeps_order_and_isolates_failures():
    from utils.runtime import run_process_tasks
    results = run_process_tasks(_square_or_fail, [1, 2, 3], max_workers=2)
    assert [r["ok"] for r in results] == [True, False, True]
    assert results[0]["result"] == 1 and results[2]["result"] == 9


def test_compact_csv_metadata_and_integer_identity(tmp_path):
    p = tmp_path / "compact.csv"
    pd.DataFrame({"frame": [999, 1000, 1001], "track_id": ["1.0", "1", "1"],
                  "x": [20., 21., np.inf], "y": [30., 30., 30.],
                  "info_video": ['{"fps":25,"scale_calibration":20}', None, None],
                  "info_points": ['{"analysis_start_frame":999}', None, None]}).to_csv(p, index=False)
    d = load_trajectory(p, assume_cfr=True, time_evidence='native synthetic rate')
    assert d.track_id.tolist() == ["1"] * 3
    assert d.point_valid.tolist() == [True, True, False]
    assert d.attrs["calibration"] == 20
    assert d.attrs["metadata"]["info_points"]["analysis_start_frame"] == 999
    assert np.isclose(d.time_s.iloc[1] - d.time_s.iloc[0], .04)


def test_timestamp_precedence_and_complete_coordinate_pairs(tmp_path):
    import pytest
    p = tmp_path / "time.csv"
    df = pd.DataFrame({"frame": [1, 2, 3], "track_id": ["1", "1", "1"],
                       "x": [20., 21., 22.], "y": [30., 30., 30.],
                       "timestamp_s": [0., .03, .10]})
    df.to_csv(p, index=False)
    assert load_trajectory(p, assume_cfr=True, fps=25, frame_origin=1).time_s.tolist() == [0., .03, .10]
    df["x_cm"] = df["x"] / 10
    df.to_csv(p, index=False)
    with pytest.raises(ValueError, match="both x_cm and y_cm"):
        load_trajectory(p)


def test_short_gap_requires_positive_time_and_unique_endpoints():
    d = fixture().drop(index=2).reset_index(drop=True)
    d.loc[2, "time_s"] = .05
    assert len(interpolate_short_gaps(d, max_gap_s=.21)) == 4
    overlap = pd.concat([d, d.iloc[[1]]], ignore_index=True)
    assert len(interpolate_short_gaps(overlap, max_gap_s=.21)) == 5
    duplicate_adjacent = assign_segments(overlap, max_gap_s=.3)
    assert (duplicate_adjacent.loc[duplicate_adjacent.frame.eq(2), "segment_id"] == -1).all()


def test_excursion_is_local_and_repair_keeps_the_original_position():
    d = pd.DataFrame({"track_id": "a", "frame": [1, 2, 3, 4, 5], "time_s": np.arange(5)*.04,
                      "x": [0., 1., 100., 95., 4.], "y": 0.})
    d["x_raw"] = d["x"]
    d = flag_outliers(d, max_speed=30)
    assert d.loc[d.qc_outlier_reason.eq("isolated_excursion"), "frame"].tolist() == [3, 4]
    d["point_valid"] = ~d.qc_outlier
    d = interpolate_short_gaps(d, max_gap_s=.13)
    assert np.allclose(d.x, np.arange(5))
    assert d.loc[d.point_source.eq("interpolated"), "x_raw"].tolist() == [100, 95]
    assert not d.time_imputed.any()


def test_zone_crossing_and_time_use_only_valid_segments():
    d = pd.DataFrame({"track_id": "a", "frame": [1, 2, 102, 103], "time_s": [0., 1., 101., 102.],
                      "x": [-2., 2., 0., 0.], "y": 0.})
    d = calculate_kinematics(assign_segments(d, max_gap_s=1.1))
    assert d.step_dt_s.sum() == 2.0
    assert d.step_distance.sum() == 4.0
    z = zone_occupancy(d, center=(0, 0), zones={"inner": (0, 1)}).iloc[0]
    assert z.valid_time_s == 2.0
    assert z.duration_s == 1.5


def test_stationary_intervals_do_not_chain_after_leaving_reference():
    d = pd.DataFrame({"track_id": "a", "frame": np.arange(11) + 1, "time_s": np.arange(11.),
                      "x": np.arange(11.) / 10, "y": 0.})
    d = assign_segments(d, max_gap_s=1.1)
    d = classify_stationary(d, radius=.11, min_duration_s=2)
    bouts = summarize_bouts(d)
    assert bouts.duration_s.sum() == 10.0
    assert bouts.loc[bouts.state.eq("stationary"), "duration_s"].max() <= 2.0
    assert bouts.state.eq("movement").any()


def test_direction_uses_arc_length_and_grid_clips_boundary():
    d = pd.DataFrame({"track_id": "a", "frame": [1, 2, 3, 4], "time_s": np.arange(4)*.1,
                      "x": [0., 1., 1., 0.], "y": 0.})
    r = direction_persistence(d, lag_distance=1)
    assert r["n_pairs"] == 1 and r["value"] == -1
    assert np.isclose(path_curvature(d)["value"], np.pi / 2)
    p = pd.DataFrame({"x": [0., 10.], "y": [0., 10.]})
    assert grid_coverage(p, bounds=(0, 0, 10, 10), cell_size=10)["visited_area"] == 100.0
    assert grid_coverage(p, bounds=(0, 0, 10, 10), cell_size=6)["visited_area"] == 52.0


def test_resource_budget_does_not_force_a_worker():
    import pytest
    from utils.runtime import run_process_tasks, worker_limit
    cap = worker_limit(cpu_budget=4, memory_budget_mb=128, estimated_task_mb=256)
    assert cap == 0
    assert run_process_tasks(_square_or_fail, [], max_workers=cap) == []
    with pytest.raises(ValueError, match="Resource budget"):
        run_process_tasks(_square_or_fail, [1], max_workers=cap)


def test_ruler_summary_uses_elapsed_time_and_class_identity(tmp_path, monkeypatch):
    import analyze_samples
    import pandas as pd
    raw = pd.DataFrame(dict(frame=[1,2,3,1], track_id=[1]*4, time_s=[0.,.1,.4,0.],
        coordinate_unit=['cm_along_ruler']*4, point_valid=[True]*4,
        ruler_distance_cm=[None,1.,1.,None], ruler_velocity_cm_s=[None,10.,1/.3,None],
        ruler_speed_cm_s=[None,10.,1/.3,None], ruler_direction=[None,1.,1.,None],
        ruler_displacement_cm=[None,1.,1.,None], ruler_reversal=[False]*4))
    raw['class'] = ['bee','bee','bee','hornet']
    raw.attrs.update(time_basis='pts', time_available=True, time_verified=True)
    monkeypatch.setattr(analyze_samples, 'load_trajectory', lambda *args, **kwargs: raw.copy())
    source = tmp_path / 'input.sqlite'
    source.touch()
    analyze_samples.analyze_sample(('ruler', source, None, None, None, tmp_path, {}))
    result = pd.read_csv(tmp_path / 'ruler/individual_summary.csv').set_index('class')
    assert abs(result.loc['bee','mean_speed_cm_s'] - 5.) < 1.e-10
    assert pd.isna(result.loc['hornet','distance_cm'])
