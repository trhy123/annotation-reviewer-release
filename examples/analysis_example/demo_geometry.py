"""Verify the synthetic Scale, Camera, marker, domain and source-clock example."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from utils import assign_segments, calculate_kinematics
from utils.backend import backend_module, backend_provenance
from utils.readers import load_trajectory


def geometry_fixture():
    # These physical points and times specify the answer before any backend call.
    points_cm = [(0, 0), (3, 4), (6, 8), (13, 8), (7, 4), (8, 4), (8, 0), (7, 0)]
    pts_us = [0, 40000, 120000, 160000, 240000, 280000, 400000, 480000]
    end_us = 560000
    truth = dict(positions_cm=points_cm, pts_us=pts_us, end_us=end_us,
                 metric_status=['valid'] * 3 + ['extrapolated'] + ['valid'] * 4,
                 admitted_frames=[1, 2, 3, 5, 7, 8],
                 marker_cm=[2, 1], marker_direction_deg=0, distance_to_marker_cm=[5**.5, 10**.5, 65**.5],
                 origin_cm=[0, 0], distance_cm=11, interval_s=.20, mean_speed_cm_s=55,
                 first_frame_visible_cm2=384, first_frame_measured_cm2=168)

    def reference_px(x_cm, y_cm):
        # Inverse of the chosen pixel-to-plane affine map after translation to Origin.
        return np.array([40 + 10 * x_cm - 2.5 * y_cm, 35 + 5 * y_cm])

    # Forward image motion. Anchors and track observations share these poses.
    poses = [(1, 0, 0, 0), (1, 0, 4, 2), (1.1, 12, -4, 3), (1, 0, -5, 2),
             (1, 15, 2, -4), (1.1, -5, -3, 5), (1.05, 8, 1, 1), (1, 0, 0, 0)]
    truth['camera_scales'] = [pose[0] for pose in poses]

    def source_px(reference, frame):
        scale, degrees, dx, dy = poses[frame - 1]
        cos, sin = np.cos(np.deg2rad(degrees)), np.sin(np.deg2rad(degrees))
        return scale * np.asarray(reference) @ np.array([[cos, sin], [-sin, cos]]) + [dx, dy]

    frames = range(1, len(poses) + 1)
    anchors = [[30, 30], [120, 35], [40, 95], [115, 90]]
    camera_geometry = backend_module('core.camera_geometry')
    timeline = dict(pts_us=pts_us, end_us=end_us, decoded_picture_count=len(poses),
                    experiment_time=dict(mode='original', evidence='Synthetic acquisition timestamps.'))
    review = dict(policy=camera_geometry.CAMERA_REVIEW_POLICY, timeline=timeline,
                  roi_px=[[0, 0], [160, 0], [160, 120], [0, 120]],
                  observation_sigma_px=1., max_disagreement_px=2.)
    saved_camera = backend_module('core.camera_solution').freeze_camera_solution(
        dict(enabled=True, model='similarity', geometry_engine_version=camera_geometry.FLOAT_CAMERA,
             geometry_reference_frame=1, review=review, keyframes={str(frame): source_px(anchors, frame).tolist()
                                                   for frame in frames}),
        len(poses), frame_count_source='synthetic_decoded_picture_count')
    scale_engine = backend_module('core.scale_calibration')
    scale = scale_engine.calibration_to_json_value(dict(
        type='affine', geometry_engine_version=scale_engine.PLANAR_SCALE,
        matrix_px_to_cm=[[.1, .05, 0.], [0., .2, 0.], [0., 0., 1.]],
        scale_editor=dict(area='manual'),  # This exercise keeps a fixed, smaller measurement area.
        measurement_roi_px=[[20., 20.], [125., 20.], [125., 100.], [20., 100.]],
        lines=[dict(id=f'L{index}', points=[reference_px(*a).tolist(), reference_px(*b).tolist()],
                    segments_cm=[float(np.linalg.norm(np.subtract(a, b)))], reference_frame=1, placement_frame=1)
               for index, (a, b) in enumerate([((0, 0), (5, 0)), ((0, 0), (0, 5)),
                                                ((5, 0), (0, 5))], 1)]))

    def observed_marker(x_cm, y_cm, frame):
        x, y = source_px(reference_px(x_cm, y_cm), frame)
        return dict(x=float(x), y=float(y), frame=frame)

    marker = observed_marker(2, 1, 5)
    endpoint = observed_marker(3, 1, 5)
    marker['direction_px'] = [endpoint['x'], endpoint['y']]
    metadata = dict(info_video=dict(fps=50, width=160, height=120, total_frames=len(poses)),
                    geometry_timeline=timeline,
                    info_points=dict(markers=dict(origin=observed_marker(0, 0, 3), beacon=marker)),
                    scale_calibration=scale, camera_anchor_keyframes=saved_camera)
    source = np.array([source_px(reference_px(*point), frame) for frame, point in zip(frames, points_cm)])
    rows = pd.DataFrame(dict(frame=list(frames), track_id=1, x=source[:, 0], y=source[:, 1],
                             analysis_keep=[1, 1, 1, 1, 1, 0, 1, 1]))
    return rows, metadata, truth


def ruler_fixture():
    # Frame 3 reverses direction. Its nominal header FPS has no timing evidence.
    scale = backend_module('core.scale_calibration')
    line = dict(id='L1', points=[[0., 10.], [100., 10.]], segments_cm=[10.],
                reference_frame=1, placement_frame=1)
    fit = scale.ruler_line_calibration(line, positive_direction_px=[1., 0.])
    model = scale.calibration_to_json_value(dict(fit, dimension_intent='1d_only'))
    rows = pd.DataFrame(dict(frame=[1, 2, 3], track_id=1, x=[10., 30., 20.], y=10.))
    return rows, dict(info_video=dict(fps=50, width=120, height=90, total_frames=3), scale_calibration=model)


def verify_geometry(annotation, truth_path):
    truth = json.loads(Path(truth_path).read_text(encoding='utf-8'))
    rows = load_trajectory(annotation)
    meta = rows.attrs['metadata']
    contract = meta['metric_coordinate_contract']
    marker = contract['markers']['beacon']
    origin = contract['markers']['origin']

    np.testing.assert_allclose(rows[['registered_x_cm', 'registered_y_cm']], truth['positions_cm'], atol=1e-8)
    np.testing.assert_allclose(origin['position_cm'], truth['origin_cm'], atol=1e-8)
    np.testing.assert_allclose(marker['position_cm'], truth['marker_cm'], atol=1e-8)
    np.testing.assert_allclose(marker['direction_deg'], truth['marker_direction_deg'], atol=1e-8)
    relative = rows.loc[rows.frame.le(3), ['x', 'y']].to_numpy() - np.array(marker['position_cm'])
    marker_distances = np.linalg.norm(relative, axis=1)
    np.testing.assert_allclose(marker_distances, truth['distance_to_marker_cm'], atol=1e-8)
    assert rows.metric_status.tolist() == truth['metric_status']
    assert rows.loc[rows.point_valid, 'frame'].tolist() == truth['admitted_frames']
    assert rows.attrs['time_verified'] and rows.attrs['time_basis'] == 'pts'
    assert contract['timeline']['pts_us'] == truth['pts_us']
    assert contract['timeline']['end_us'] == truth['end_us']

    # Inverse Camera maps the source picture into the Scale reference frame.
    # Here Scale is defined on Camera's reference frame (frame 1).
    camera = backend_module('core.camera_solution').analysis_camera_motion(meta['camera_anchor_keyframes'])
    assert camera.solution_status == 'saved_camera_solution'
    assert contract['scale_reference_frame'] == camera.reference_frame == 1
    width, height = (meta['info_video'][key] for key in ('width', 'height'))
    corners = np.array([[0., 0.], [width, 0.], [width, height], [0., height]])
    footprints = backend_module('core.metric_footprint')
    view = camera.to_reference([1] * 4, corners)
    area = footprints.measurement_footprint(meta['scale_calibration'], view, origin['position_scale_px'])
    assert area.status == 'partial_measurement_domain'
    np.testing.assert_allclose(area.visible.area, truth['first_frame_visible_cm2'], atol=1e-8)
    np.testing.assert_allclose(area.measured.area, truth['first_frame_measured_cm2'], atol=1e-8)
    for frame, expected_scale in enumerate(truth['camera_scales'], 1):
        view = camera.to_reference([frame] * 4, corners)
        current = footprints.measurement_footprint(meta['scale_calibration'], view, origin['position_scale_px'])
        np.testing.assert_allclose(current.visible.area, truth['first_frame_visible_cm2'] / expected_scale**2,
                                   atol=1e-6)
    steps = calculate_kinematics(assign_segments(rows, max_gap_s=.15))
    distance, duration = steps.step_distance.sum(), steps.step_dt_s.sum()
    np.testing.assert_allclose([distance, duration, distance / duration],
                               [truth['distance_cm'], truth['interval_s'], truth['mean_speed_cm_s']], atol=1e-8)
    return dict(backend_version=backend_provenance()['version'], coordinate_contract_id=contract['id'],
                camera_solution_id=contract['camera_solution_sha256'], time_verified=rows.attrs['time_verified'],
                source_pts_us=contract['timeline']['pts_us'], source_end_us=contract['timeline']['end_us'],
                source_rows=len(rows), valid_points=int(rows.point_valid.sum()),
                timed_steps=int(steps.step_dt_s.notna().sum()), distance_cm=float(distance),
                valid_time_s=float(duration), mean_speed_cm_s=float(distance / duration),
                distance_to_marker_cm=marker_distances.tolist(), footprint_status=area.status,
                full_fov_cm2=area.visible.area, measured_fov_cm2=area.measured.area)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = Path(__file__).resolve().parent / 'inputs'
    parser.add_argument('--input', type=Path, default=inputs / 'demo_geometry.sqlite')
    parser.add_argument('--truth', type=Path, default=inputs / 'demo_geometry_truth.json')
    args = parser.parse_args()
    print(json.dumps(verify_geometry(args.input, args.truth), indent=2))
