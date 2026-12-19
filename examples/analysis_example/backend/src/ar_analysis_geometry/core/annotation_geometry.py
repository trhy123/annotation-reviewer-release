"""Map exported source box centres through the saved Camera and Scale reference."""

import hashlib
import json

import numpy as np
import pandas as pd

from ar_analysis_geometry.core.markers import reference_markers
from ar_analysis_geometry.core.scale_binding import fixed_source_scale_binding
from ar_analysis_geometry.media.analysis_clock import resolve_analysis_timeline

from ar_analysis_geometry.core.camera_geometry import camera_geometry_fingerprint, transform_points_homography
from ar_analysis_geometry.core.camera_solution import analysis_camera_motion
from ar_analysis_geometry.core.scale_calibration import (extend_measurement_domain, calibration_measurement_domain, calibration_metric_evidence,
                                    calibration_to_json_value, pixels_to_metric, planar_calibration_matrix,
                                    planar_metric_points, resolve_effective_scale_calibration, origin_axis_rotation,
                                    scale_definition_fingerprint)


REGISTERED_COLUMNS = ('registered_x_px', 'registered_y_px', 'registered_x_cm', 'registered_y_cm',
                      'registered_ruler_s_cm', 'metric_status', 'metric_contract_id', 'coordinate_dimension',
                      'coordinate_unit', 'metric_quality', 'camera_frame_status', 'transform_source',
                      'geometry_time_us', 'coordinate_space', 'scale_model', 'scale_version', 'camera_version',
                      'origin_relative_x_px', 'origin_relative_y_px')


def geometry_fingerprint(value):
    payload = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(payload.encode('ascii')).hexdigest()


def analysis_keep_mask(rows):
    """Use the same explicit exclusion flags in every analysis reader."""
    if 'analysis_keep' not in rows:
        return pd.Series(True, index=rows.index)
    numeric = pd.to_numeric(rows.analysis_keep, errors='coerce')
    text = rows.analysis_keep.astype(str).str.strip().str.lower()
    return numeric.ne(0).fillna(True) & ~text.isin(('false', 'no'))


def registered_annotation_rows(rows, metadata, *, scale_mode='analysis_compatibility', confirmed_cfr_fps=None,
                               time_evidence=None, fps_override_reason=None):
    """Map source centres once. Raw observations are authoritative in both file formats."""
    from ar_analysis_geometry.core.scale_calibration import ruler_axis_positions

    camera = metadata.get('camera_anchor_keyframes') or {}
    timeline = resolve_analysis_timeline(metadata, camera.get('review'), confirmed_cfr_fps=confirmed_cfr_fps,
                                        time_evidence=time_evidence, fps_override_reason=fps_override_reason)
    motion = analysis_camera_motion(camera)
    video = metadata.get('info_video') or {}
    original_scale = metadata.get('scale_calibration')
    calibration, scale_resolution = resolve_effective_scale_calibration(
        original_scale, metadata.get('scale_px_per_cm'), mode=scale_mode,
        image_size=video.get('size') or (video.get('width'), video.get('height')),
        camera_active=bool(motion.samples),
    )
    cal = calibration if isinstance(calibration, dict) else {}
    evidence = calibration_metric_evidence(calibration)
    camera_hash = camera_geometry_fingerprint(camera)
    expected = evidence['assumptions'].get('camera_geometry_fingerprint')
    scale_error = scale_resolution['status']
    if scale_error in ('saved_model', 'no_scale', 'derived_directional_scale'):
        scale_error = None
    if cal.get('space') == 'camera_canvas':
        scale_error = 'missing_source_scale_reference'
    elif expected and expected != camera_hash and fixed_source_scale_binding(cal) is None:
        scale_error = 'stale_scale_camera_binding'
    fps, times = timeline['fps'], timeline.get('pts_us') or []
    roi_frames = {line['reference_frame'] for line in cal.get('lines', ()) if 'reference_frame' in line}
    if motion.samples and len(roi_frames) > 1:
        scale_error = 'incompatible_scale_reference_frames'
    reference = next(iter(roi_frames), None) if not scale_error else None
    stable_to_scale = motion.matrix(reference) if reference is not None else np.eye(3)
    info = metadata.get('info_points') or {}
    markers = reference_markers(info, default_origin_frame=motion.reference_frame)
    frames = pd.to_numeric(rows['frame'], errors='coerce').to_numpy(float)
    frame_ok = np.isfinite(frames) & (frames >= 1) & (frames == np.floor(frames))
    picture_count = timeline.get('decoded_picture_count')
    if picture_count is not None:
        frame_ok &= frames <= picture_count
    offset_columns = ['camera_motion_dx', 'camera_motion_dy']
    displacement_space = metadata.get('legacy_displacement_space')
    offsets = None
    if not camera and (displacement_space is not None or any(key in rows for key in offset_columns)):
        offsets = rows.reindex(columns=offset_columns).apply(pd.to_numeric, errors='coerce')
    legacy = offsets is not None and (displacement_space is not None or offsets.fillna(0).ne(0).any().any())
    displacements = {}
    if legacy and displacement_space == 'reference_to_source_px':
        groups = offsets.loc[frame_ok].groupby(frames[frame_ok])
        lower, upper = groups.min(), groups.max()
        complete = groups.count().eq(groups.size(), axis=0).all(axis=1)
        good = complete & np.isfinite(lower).all(axis=1) & lower.eq(upper).all(axis=1)
        displacements = {str(int(fid)): point.tolist()
                         for fid, point in zip(lower.index[good], lower.loc[good].to_numpy())}

    def marker_native(point, xy):
        if not point:
            return np.full(2, np.nan)
        frame = point.get('source_observation_frame', point.get('frame'))
        if frame is not None:
            fid = pd.to_numeric(frame, errors='coerce')
            if (isinstance(frame, (bool, np.bool_)) or not np.isfinite(fid)
                    or fid < 1 or fid != np.floor(fid)
                    or picture_count is not None and fid > picture_count):
                return np.full(2, np.nan)
            frame = int(fid)
        if legacy:
            if point.get('basis') == 'image_origin':
                return np.asarray(xy, dtype=float)
            fid = pd.to_numeric(frame, errors='coerce')
            offset = displacements.get(str(int(fid))) if np.isfinite(fid) and fid == int(fid) else None
            return np.asarray(xy, dtype=float) - offset if offset is not None else np.full(2, np.nan)
        if motion.samples and not frame and point.get('basis') != 'image_origin':
            return np.full(2, np.nan)
        try:
            default_frame = motion.reference_frame if point.get('basis') == 'image_origin' else 1
            stable = motion.to_reference([int(frame or default_frame)], np.asarray([xy], dtype=float))
            return transform_points_homography(stable, stable_to_scale)[0]
        except (TypeError, ValueError, OverflowError):
            return np.full(2, np.nan)

    for marker in markers.values():
        point = marker['observation']
        marker['native'] = marker_native(point, [point['x'], point['y']] if point else None)
    origin = markers['origin']['native']
    xy = rows[['x', 'y']].apply(pd.to_numeric, errors='coerce').to_numpy(dtype=float)
    valid = np.isfinite(xy).all(axis=1) & frame_ok
    stable = np.full(xy.shape, np.nan)
    stable[valid] = motion.to_reference(frames[valid].astype(int), xy[valid])
    if legacy:
        stable[valid] = xy[valid] - np.asarray([displacements.get(str(int(fid)), (np.nan, np.nan))
                                               for fid in frames[valid]], dtype=float).reshape(-1, 2)
    native = transform_points_homography(stable, stable_to_scale)
    mapped = valid & np.isfinite(native).all(axis=1)
    status = np.full(len(rows), 'invalid_source_point', dtype=object)
    status[~frame_ok] = 'invalid_source_frame'
    status[valid] = 'camera_unregistered'
    status[mapped] = 'invalid_scale_projection'
    coordinates = np.full(xy.shape, np.nan)
    ruler = np.full(len(rows), np.nan)
    datum = None
    dimension, unit, space = '2d', 'cm', 'registered_origin'
    if scale_error or calibration is None or evidence['quality'] == 'observations_only':
        dimension, unit, space = 'pixel', 'px', 'registered_origin'
        status[mapped] = 'valid_pixel' if np.isfinite(origin).all() else 'unregistered_origin'
        if calibration is None:
            evidence['quality'] = 'pixel_only'
    elif evidence['quality'] == 'longitudinal_only':
        dimension, unit, space = '1d', 'cm_along_ruler', 'ruler_axis'
        fit = cal['ruler_fit']
        direction = np.asarray(fit['unit_px'])
        projected = fit['origin_px'] + direction * np.dot(origin - fit['origin_px'], direction)
        shift = ruler_axis_positions(calibration, [projected])[0]
        datum = dict(axis=direction.tolist(), first_tick_px=fit['origin_px'], sign=fit['axis_sign'],
                     length_cm=fit['length_cm'], origin_s_cm=float(shift) if np.isfinite(shift) else None,
                     basis='origin_projection' if np.isfinite(shift) else 'first_tick_outside_origin_support')
        ruler[mapped] = ruler_axis_positions(calibration, native[mapped]) - (shift if np.isfinite(shift) else 0.)
        status[mapped] = 'outside_ruler_support'
        status[np.isfinite(ruler)] = 'valid_1d'
    if dimension == '2d':
        positions = [m['native'] for m in markers.values()]
        for marker in markers.values():
            point = marker['observation'] or {}
            if point.get('direction_px') is not None:
                positions.append(marker_native(point.get('direction_observation') or point, point['direction_px']))
        grown = extend_measurement_domain(calibration, np.vstack((native, positions)))
        if grown is not calibration:
            calibration = cal = grown
            evidence = calibration_metric_evidence(cal)
    planar = planar_calibration_matrix(calibration) is not None

    axis = next((key for key in ('x_positive', 'y_positive') if
                 (markers.get(key, {}).get('observation') or {}).get('direction_px')), 'origin')
    direction = markers[axis]['observation'] or {}
    directed = dimension == '2d' and direction.get('direction_px') is not None
    rotation = None
    if directed:
        endpoint = marker_native(direction.get('direction_observation') or direction, direction['direction_px'])
        rotation = origin_axis_rotation(calibration, markers[axis]['native'], endpoint,
                                        y_axis=axis == 'y_positive', y_up=axis in ('x_positive', 'y_positive'))

    def project_metric(points):
        result = (planar_metric_points(calibration, points, origin) if planar
                  else pixels_to_metric(calibration, points, origin_px=tuple(origin)))
        if directed:
            return result @ rotation.T if rotation is not None else np.full_like(result, np.nan)
        return result

    if dimension == '2d':
        inside = calibration_measurement_domain(calibration, native)
        coordinates[mapped] = project_metric(native[mapped])
        if not np.isfinite(project_metric(origin[None])).all():
            status[mapped] = 'unregistered_origin'
        finite = np.isfinite(coordinates).all(axis=1)
        status[finite] = 'valid'
        status[finite & ~inside] = 'extrapolated'
    for marker in markers.values():
        position = marker.pop('native')
        marker['position_scale_px'] = position.tolist() if np.isfinite(position).all() else None
        marker['status'] = 'registered_pixel' if marker['position_scale_px'] is not None else 'unregistered'
        if dimension != '2d':
            continue
        metric = project_metric(position[None])[0]
        marker['position_cm'] = metric.tolist() if np.isfinite(metric).all() else None
        if marker['position_cm'] is not None:
            marker['status'] = 'valid' if calibration_measurement_domain(calibration, position[None])[0] else 'extrapolated'
        elif marker['position_scale_px'] is not None:
            marker['status'] = 'invalid_scale_projection'
        point = marker['observation'] or {}
        if point.get('direction_px') is not None:
            end = marker_native(point.get('direction_observation') or point, point['direction_px'])
            vector = project_metric(end[None])[0] - metric
            if np.isfinite(vector).all() and np.linalg.norm(vector) > 1e-12:
                marker['direction_deg'] = float(np.degrees(np.arctan2(vector[1], vector[0])))
                marker['direction_status'] = ('valid' if marker['status'] == 'valid' and
                    calibration_measurement_domain(calibration, end[None])[0] else 'extrapolated')
            else:
                marker['direction_status'] = 'unregistered'
    keys = np.unique(frames[valid]).astype(int)
    quality = {str(k): motion.frame_quality(k) for k in keys}
    if legacy:
        quality = {str(k): dict(status='legacy_displacement' if str(k) in displacements else 'unregistered')
                   for k in keys}
    camera_status = np.full(len(rows), 'unregistered', dtype=object)
    camera_status[valid] = [quality[str(int(k))]['status'] for k in frames[valid]]
    time_us = np.full(len(rows), np.nan)
    if times:
        supported = valid & (frames <= len(times))
        time_us[supported] = np.asarray(times)[frames[supported].astype(int) - 1]
    elif np.isfinite(fps) and fps > 0:
        time_us[valid] = np.rint((frames[valid] - 1) * 1e6 / fps)
    tags, counts = np.unique(status, return_counts=True)
    contract = dict(version=3, unit=unit, coordinate_unit=unit, coordinate_dimension=dimension, space=space,
                    pixel_columns_space='camera_stabilized_reference', analysis_pixel_space='origin_relative', markers=markers, ruler_datum=datum,
                    camera_engine=motion.key, camera_evidence_sha256=camera_hash, scale=evidence,
                    timeline=timeline, camera_solution_status=motion.solution_status,
                    frame_domain=dict(first=1, last=picture_count,
                                      basis='decoded_picture_count' if picture_count is not None else 'unbounded_legacy'),
                    camera_solution_sha256=motion.solution_sha256,
                    geometry_reference_frame=motion.reference_frame,
                    frame_quality=quality, camera_review=motion.review,
                    camera_model=motion.reviewed_model() if motion.review and motion.samples else camera.get('model'),
                    scale_evidence_sha256=scale_definition_fingerprint(original_scale),
                    effective_scale_sha256=geometry_fingerprint(calibration_to_json_value(calibration)),
                    original_scale_model=original_scale.get('type') if isinstance(original_scale, dict) else
                    'uniform' if isinstance(original_scale, (int, float)) else 'none',
                    scale_resolution=dict(scale_resolution, policy=scale_mode),
                    marker_evidence_sha256=geometry_fingerprint(info), scale_reference_frame=reference,
                    origin_px_in_scale=origin.tolist() if np.isfinite(origin).all() else None,
                    axes='declared_plane_axes' if cal.get('type') in ('homography', 'affine') else 'image_x_right_y_down',
                    angle_definition='atan2(delta_y, delta_x), degrees in exported axes',
                    scale_status=scale_error or 'available', extrapolation_policy='label_separately',
                    position='projected_source_box_center', smoothing='none',
                    source_save_revision=metadata.get('save_revision'), qc=dict(zip(tags.tolist(), counts.tolist())))
    if directed:
        contract['axes'] = 'origin_direction' if rotation is not None else 'unregistered_origin_direction'
        contract['origin_axis_rotation'] = rotation.tolist() if rotation is not None else None
    if expected and expected != camera_hash and not scale_error:
        contract['scale_camera_binding'] = dict(fixed_source_scale_binding(cal),
            saved_camera_sha256=expected, effective_camera_sha256=camera_hash)
    if legacy:
        contract['legacy_displacement_sha256'] = geometry_fingerprint([displacement_space, displacements])
    contract['id'] = geometry_fingerprint(contract)
    values = (*stable.T, *coordinates.T, ruler, status, contract['id'], dimension, unit, evidence['quality'],
              camera_status, camera_status, time_us, space, evidence['model'], evidence['version'], motion.engine_version, *(native - origin).T)
    return dict(zip(REGISTERED_COLUMNS, values, strict=True)), contract


def registered_export_coordinates(rows, metadata):
    """Compatibility API for callers requiring a complete two-coordinate result."""
    values, contract = registered_annotation_rows(rows, metadata)
    return np.column_stack([values['registered_x_cm'], values['registered_y_cm']]), contract
