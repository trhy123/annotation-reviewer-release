"""Offline timing and provenance at the public reader boundary."""
import json

import pandas as pd
import pytest

from utils.readers import load_trajectory


def sample(tmp_path, timeline):
    path = tmp_path / 'clip.csv'
    pd.DataFrame(dict(frame=[1, 2, 3], track_id=1, x=[0, 1, 2], y=0)).to_csv(path, index=False)
    meta = dict(info_video=dict(fps=25, video_sample_sha256='A'), frame_numbering='decoded_order_1_based',
                geometry_timeline=dict(decoded_picture_count=3, **timeline))
    path.with_suffix('.metadata.json').write_text(json.dumps(meta))
    return path


def test_provisional_frames_report_uncertainty_even_with_playback_pts(tmp_path):
    path = sample(tmp_path, dict(frame_mapping='provisional', pts_us=[0, 40000, 80000],
                                experiment_time=dict(mode='original', evidence='source card')))
    data = load_trajectory(path)
    assert data.attrs['time_available'] and not data.attrs['time_verified']
    assert data.attrs['time_diagnostics']['provisional_frames']
    assert data.analysis_time_s.tolist() == pytest.approx([0., .04, .08])


def test_confirmed_cfr_records_actual_evidence_and_diagnoses_conflicts(tmp_path):
    path = sample(tmp_path, {})
    args = dict(assume_cfr=True, fps=25, frame_origin=1, time_evidence='source card, native recording')
    data = load_trajectory(path, **args)
    assert data.attrs['time_evidence'] == args['time_evidence']
    with pytest.raises(ValueError, match='frame_origin'):
        load_trajectory(path, **dict(args, frame_origin=0))
    for kwargs in ({}, dict(args, time_evidence=' ')):
        default = load_trajectory(path, **kwargs)
        assert default.attrs['time_available'] and not default.attrs['time_verified']
        assert default.analysis_time_s.tolist() == pytest.approx([0., .04, .08])
        assert default.attrs['time_diagnostics']['assumed_cfr']
    changed = load_trajectory(path, assume_cfr=True, fps=30)
    assert changed.attrs['time_diagnostics']['fps_differs']
    assert changed.analysis_time_s.iloc[-1] == pytest.approx(2/30)
    override = load_trajectory(path, **dict(args, fps=30, fps_override_reason='verified camera log'))
    assert override.attrs['time_diagnostics']['nominal_fps'] == 25
    assert override.time_s.iloc[-1] == pytest.approx(2/30, abs=1e-6)


@pytest.mark.parametrize('rate', [None, 25])
def test_identity_without_pts(tmp_path, rate):
    with pytest.raises(ValueError, match='video_sample_sha256'):
        load_trajectory(sample(tmp_path, dict(video_sample_sha256='B')), assume_cfr=bool(rate),
                        fps=rate, time_evidence='native')


def test_playback_is_not_experiment_time(tmp_path):
    pts = dict(pts_us=[0, 40000, 85000])
    raw = load_trajectory(sample(tmp_path, pts))
    assert not raw.attrs['time_verified'] and raw.attrs['time_available']
    assert raw.analysis_time_s.iloc[-1] == pytest.approx(.085)
    assert raw.attrs['time_diagnostics']['assumed_original']
    unknown = load_trajectory(sample(tmp_path, dict(pts, experiment_time=dict(mode='unknown', source='reviewer'))))
    assert not unknown.attrs['time_available'] and unknown.analysis_time_s.isna().all()
    assert unknown.point_valid.all()
    assert raw.point_valid.all()
    known = dict(mode='original', evidence='unedited')
    data = load_trajectory(sample(tmp_path, dict(pts, experiment_time=known)),
                           assume_cfr=True, fps=30, time_evidence='external')
    assert data.attrs['time_diagnostics']['ignored_override']
    assert data.analysis_time_s.iloc[-1] == pytest.approx(.085)
    assert data.attrs['time_evidence'] == 'unedited'


def test_slow_motion_and_mapping(tmp_path):
    for policy, expected in [
        (dict(mode='fixed', capture_fps=100, factor=.25), [.0,.01,.02]),
        (dict(mode='mapped', experiment_us=[0,10000,30000], source_frames=[1,2,4]), [.0,.01,.03]),
        (dict(mode='mapped', knots=[[1,0],[3,60000]]), [.0,.03,.06])]:
        clock = dict(pts_us=[0,40000,80000], experiment_time=dict(policy, evidence='source log'))
        rows = load_trajectory(sample(tmp_path, clock))
        assert rows.analysis_time_s.tolist() == pytest.approx(expected)
        assert rows.playback_time_s.tolist() == pytest.approx([0,.04,.08])


def test_window_and_evidence_conflicts(tmp_path):
    path = sample(tmp_path, {})
    side = path.with_suffix('.metadata.json')
    metadata = json.loads(side.read_text())
    metadata.update(analysis_end_frame='', info_points=dict(analysis_end_frame=3))
    side.write_text(json.dumps(metadata))
    assert load_trajectory(path).attrs['metadata']['analysis_end_frame'] == 3
    side.write_text(json.dumps(dict(metadata, analysis_end_frame=2)))
    with pytest.raises(ValueError, match='analysis_end_frame'):
        load_trajectory(path)


def test_per_sample_cadence_and_evidence(tmp_path):
    import analyze_samples
    samples = []
    for name, clock, fps in [('a', {}, '25'), ('b', {}, '30'), ('c', {}, ''),
                             ('d', dict(pts_us=[0,40000,95000],
                              experiment_time=dict(mode='original', evidence='acquisition clock')), '')]:
        folder = tmp_path / name
        folder.mkdir()
        path = sample(folder, clock)
        samples.append(dict(sample_id=name, annotation_file=path.relative_to(tmp_path), confirmed_fps=fps,
                            time_evidence='proof ' + name if fps else '', frame_origin='1',
                            fps_override_reason='verified' if name=='b' else ''))
    manifest = tmp_path / 'batch.csv'
    pd.DataFrame(samples).to_csv(manifest, index=False)
    assert analyze_samples.main(['--manifest', str(manifest), '--output', str(tmp_path), '--workers', '1']) == 0
    run = next(tmp_path.glob('run_*'))
    for sample_id, duration in zip('abcd', [.08, 2/30, None, .095]):
        report = json.loads((run / sample_id / 'sample_manifest.json').read_text())['extra']
        assert report['time_verified'] == (duration is not None)
        if sample_id in 'ab':
            assert report['time_evidence'] == 'proof ' + sample_id
        row = pd.read_csv(run / sample_id / 'individual_summary.csv').iloc[0]
        assert report['time_available']
        assert row.valid_time_s == pytest.approx(duration if duration is not None else .08)


def test_mapping_terminal_edge_and_cadence_confirmation(tmp_path):
    confirmation = dict(fps=25, source='reviewer', evidence='constant cadence only')
    rows = load_trajectory(sample(tmp_path, dict(cfr_confirmation=confirmation)))
    assert not rows.attrs['time_verified'] and rows.analysis_time_s.iloc[-1] == pytest.approx(.08)
    assert rows.playback_time_s.iloc[-1] == pytest.approx(.08)
    policy = dict(mode='mapped', evidence='record', knots=[[1, 0], [3, 80000]], experiment_end_us=80000)
    with pytest.raises(ValueError, match='terminal edge'):
        load_trajectory(sample(tmp_path, dict(experiment_time=policy)))
    policy.update(experiment_end_us=120000)
    assert load_trajectory(sample(tmp_path, dict(experiment_time=policy))).attrs['time_verified']
