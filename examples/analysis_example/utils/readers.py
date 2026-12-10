from __future__ import annotations
import json
import hashlib
import math
import re
import sqlite3
from contextlib import closing
from pathlib import Path
import numpy as np
import pandas as pd

from .backend import backend_module
from .preprocessing import hard_break_mask, link_breaks

AR_APPLICATION_ID = 0x41524755
AR_SCHEMA_VERSION = 1
INTERNAL_COLUMNS = {"_review_uid", "_row_hash", "_row_order"}
COMPACT_FIELDS = {"info_video": dict, "info_points": dict, "info_events": list,
                  "scale_calibration": (dict, int, float), "camera_anchor_keyframes": dict}


def _json_load(value):
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return value


def _metadata_sqlite(path: Path, *, metadata_only=False):
    uri = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as con:
        con.execute("PRAGMA query_only=ON")
        con.execute("BEGIN")
        app_id = con.execute("PRAGMA application_id").fetchone()[0]
        version = con.execute("PRAGMA user_version").fetchone()[0]
        if app_id != AR_APPLICATION_ID:
            raise ValueError("SQLite file is not identified as an Annotation Reviewer result database.")
        if version != AR_SCHEMA_VERSION:
            raise ValueError(f"Unsupported Annotation Reviewer schema version: {version}")
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"metadata", "reviewed_detections"}.issubset(tables):
            raise ValueError("Missing metadata or reviewed_detections table.")
        meta = {k: _json_load(v) for k, v in con.execute("SELECT key,value FROM metadata")}
        if meta.get("has_reviewed") is False:
            raise ValueError("Raw inference cache has no saved working annotations.")
        columns = meta.get("columns")
        actual = {r[1] for r in con.execute("PRAGMA table_info(reviewed_detections)")}
        if not isinstance(columns, list) or not columns or any(c not in actual for c in columns):
            raise ValueError("Annotation Reviewer metadata.columns is absent or inconsistent with the table.")
        if metadata_only:
            return None, meta
        selected = [c for c in columns if c not in INTERNAL_COLUMNS]
        order = "frame," if "frame" in selected else ""
        q = lambda s: '"' + str(s).replace('"', '""') + '"'
        df = pd.read_sql_query("SELECT " + ",".join(q(c) for c in selected) +
                               " FROM reviewed_detections ORDER BY " + order + '"_row_order"', con)
        for col in meta.get("json_columns", []):
            if col in df:
                df[col] = df[col].map(_json_load)
    return df, meta


def _validate_scale_mode(mode):
    # Fitting belongs to an explicit Reviewer/upgrade action, never a Reader.
    if mode not in ('analysis_compatibility', 'saved'):
        raise ValueError('Analysis readers only load saved Scale results; use the upgrade planner to fit a candidate.')


def _scale_read_resolution(metadata, scale_mode):
    scale = backend_module('core.scale_calibration')
    video = metadata.get('info_video') or {}
    camera = metadata.get('camera_anchor_keyframes') or {}
    _, resolution = scale.resolve_effective_scale_calibration(metadata.get('scale_calibration'),
        metadata.get('scale_px_per_cm'), mode=scale_mode,
        image_size=video.get('size') or (video.get('width'), video.get('height')),
        camera_active=bool(camera.get('enabled', bool(camera.get('keyframes'))) and camera.get('keyframes')))
    return resolution


def _register(df, metadata, scale_mode, *, confirmed_cfr_fps=None):
    geometry = backend_module('core.annotation_geometry')
    metadata.pop('analysis_scale_resolution', None)
    columns, metadata['metric_coordinate_contract'] = geometry.registered_annotation_rows(df, metadata, scale_mode=scale_mode,
        confirmed_cfr_fps=confirmed_cfr_fps)
    return df.assign(**columns)


def read_sqlite(path, *, assume_cfr=False, fps=None, frame_origin=None, time_evidence=None, registered=True,
                include_extrapolated=False, scale_mode='analysis_compatibility'):
    """Read saved model parameters using a read-only connection; never fit Scale."""
    _validate_scale_mode(scale_mode)
    path = Path(path)
    df, meta = _metadata_sqlite(path)
    if registered and (meta.get('scale_calibration') is not None or meta.get('scale_px_per_cm') is not None
                       or meta.get('camera_anchor_keyframes') or meta.get('geometry_timeline')
                       or (meta.get('info_video') or {}).get('geometry_timeline')):
        df = _register(df, meta, scale_mode, confirmed_cfr_fps=fps if assume_cfr else None)
    return normalize_rows(df, meta, source_format="annotation_reviewer_sqlite", source_path=path,
                          assume_cfr=assume_cfr, fps=fps, frame_origin=frame_origin, time_evidence=time_evidence,
                          include_extrapolated=include_extrapolated)


def read_csv(path, metadata_path=None, *, assume_cfr=False, fps=None, frame_origin=None, time_evidence=None,
             include_extrapolated=False, scale_mode='analysis_compatibility'):
    """Read Reviewer CSV and optional sidecar without fitting Scale evidence."""
    _validate_scale_mode(scale_mode)
    path = Path(path)
    sidecar = Path(metadata_path) if metadata_path else path.with_suffix(".metadata.json")
    meta = {}
    if metadata_path is not None or sidecar.is_file():
        meta = json.loads(sidecar.read_text(encoding="utf-8-sig"))
        if not isinstance(meta, dict):
            raise ValueError("The CSV metadata sidecar must contain a JSON object.")
    with path.open('rb') as source:
        if 'csv_sha256' in meta:
            if hashlib.file_digest(source, 'sha256').hexdigest() != meta['csv_sha256']:
                raise ValueError('CSV and metadata JSON belong to different exports.')
            source.seek(0)
        df = pd.read_csv(source, encoding="utf-8-sig", low_memory=False, dtype={"track_id": "string"})
    # Reviewer writes its current compact fields into the first populated row.
    # Match the application's precedence when this CSV traveled without its sidecar.
    for key, kind in COMPACT_FIELDS.items():
        if key not in df:
            continue
        for value in df[key].dropna():
            payload = _json_load(value)
            if isinstance(payload, kind) and not isinstance(payload, bool):
                meta[key] = payload
                break
    video = meta.get('info_video')
    snapshot_id = video.get('csv_snapshot_id') if isinstance(video, dict) else None
    if snapshot_id and (metadata_path is not None or sidecar.is_file()) and snapshot_id != meta.get('csv_snapshot_id'):
        raise ValueError('CSV and metadata JSON belong to different exports.')
    if isinstance(video, dict) and 'metric_coordinate_contract' in video and 'metric_coordinate_contract' in meta:
        if video['metric_coordinate_contract'] != meta['metric_coordinate_contract']:
            raise ValueError('Embedded and sidecar coordinate contracts disagree.')
    if isinstance(meta.get("info_video"), dict) and isinstance(meta.get("info_points"), dict):
        meta.setdefault("frame_numbering", "decoded_order_1_based")
    basis = meta.get('metric_coordinate_contract') or (video.get('metric_coordinate_contract') if isinstance(video, dict) else None)
    bound = 'metric_contract_id' in df or isinstance(basis, dict) and basis.get('version') in (2, 3)
    saved = meta.get('scale_calibration')
    if bound:
        _registered_coordinates(df, basis, meta)
        media_clock = backend_module('media.analysis_clock')
        saved_clock = basis.get('timeline') or {}
        timeline = media_clock.resolve_analysis_timeline(
            meta, (meta.get('camera_anchor_keyframes') or {}).get('review'),
            confirmed_cfr_fps=fps if assume_cfr else None, registered_timeline=saved_clock,
        )
        meta['analysis_timeline'] = timeline
        clock_change = (timeline['timestamp_source'] in ('pts', 'user_confirmed_cfr')
                        and timeline != saved_clock)
        # A historical runtime-derived CSV does not contain a committed Scale
        # fit merely because it contains registered coordinates. Flag the
        # analysis admission without replacing its historical numeric rows.
        # Explicit saved replay keeps the already validated stored coordinates.
        meta.pop('analysis_scale_resolution', None)
        if scale_mode != 'saved':
            resolution = _scale_read_resolution(meta, scale_mode)
            if resolution.get('status') == 'needs_scale_upgrade':
                meta['analysis_scale_resolution'] = resolution
        if clock_change:
            frames = pd.to_numeric(df['frame'], errors='coerce').to_numpy(float)
            good = np.isfinite(frames) & (frames >= 1) & (frames == np.floor(frames))
            clock = np.full(len(df), np.nan)
            times = timeline.get('pts_us') or []
            if times:
                good &= frames <= len(times)
                clock[good] = np.asarray(times)[frames[good].astype(int) - 1]
            else:
                clock[good] = np.rint((frames[good] - 1) * 1e6 / timeline['fps'])
            revised = dict(basis, timeline=timeline)
            revised['id'] = _coordinate_fingerprint({key: value for key, value in revised.items() if key != 'id'})
            meta['metric_coordinate_contract'] = revised
            df = df.assign(geometry_time_us=clock, metric_contract_id=revised['id'])
    elif (saved is not None or meta.get('scale_px_per_cm') is not None or meta.get('camera_anchor_keyframes')
          or meta.get('geometry_timeline') or (video or {}).get('geometry_timeline')):
        df = _register(df, meta, scale_mode, confirmed_cfr_fps=fps if assume_cfr else None)
    return normalize_rows(df, meta, source_format="annotation_reviewer_csv", source_path=path,
                          assume_cfr=assume_cfr, fps=fps, frame_origin=frame_origin, time_evidence=time_evidence,
                          include_extrapolated=include_extrapolated)


def _coordinate_fingerprint(data, *, allow_nan=False):
    payload = json.dumps(data, sort_keys=True, ensure_ascii=True, separators=(',', ':'), allow_nan=allow_nan)
    return hashlib.sha256(payload.encode('ascii')).hexdigest()


def _registered_coordinates(rows, basis, metadata):
    columns = {'metric_contract_id', 'metric_status', 'registered_x_cm', 'registered_y_cm', 'registered_ruler_s_cm'}
    if not isinstance(basis, dict) or basis.get('version') not in (2, 3) or not columns <= set(rows.columns):
        raise ValueError('Registered rows require a complete version 2 or 3 coordinate contract.')
    evidence = basis.get('scale')
    if (basis.get('unit') not in {'cm', 'cm_along_ruler', 'pixel_only', 'px'}
            or basis.get('space') not in {'registered_hive', 'registered_origin', 'stable_image_origin', 'ruler_axis'}
            or basis.get('position') != 'projected_source_box_center' or basis.get('smoothing') != 'none'
            or not isinstance(evidence, dict) or not evidence.get('quality') or not basis.get('axes')):
        raise ValueError('Unsupported registered coordinate definition.')
    contract_id = _coordinate_fingerprint({key: value for key, value in basis.items() if key != 'id'})
    if contract_id != basis.get('id') or not rows['metric_contract_id'].fillna('').eq(contract_id).all():
        raise ValueError('Registered rows do not match the coordinate contract.')
    camera = metadata.get('camera_anchor_keyframes') or {}
    camera_evidence = {key: camera[key] for key in ('enabled', 'keyframes', 'model', 'threshold', 'anchor_count',
                       'geometry_engine_version', 'review') if key in camera}
    # Old contracts and the v1/v2 review policies used the earlier fingerprint.
    camera_geometry = backend_module('core.camera_geometry')
    if ('extrapolation_policy' in basis
            and (camera.get('review') or {}).get('policy') in camera_geometry.KEYFRAME_REVIEW_POLICIES):
        camera_evidence['geometry_reference_frame'] = camera.get('geometry_reference_frame') or min(
            (int(k) for k, points in camera.get('keyframes', {}).items() if any(p is not None for p in points)),
            default=1)
    enabled = camera_evidence.pop('enabled', bool(camera_evidence.get('keyframes')))
    if (basis['scale_evidence_sha256'] != _coordinate_fingerprint(metadata.get('scale_calibration'), allow_nan=True)
            or basis['camera_evidence_sha256'] != _coordinate_fingerprint(
                camera_evidence if enabled and camera_evidence.get('keyframes') else {})):
        raise ValueError('The Camera or Scale evidence has changed since registration.')
    if basis.get('camera_solution_sha256') is not None:
        motion = backend_module('core.camera_solution').analysis_camera_motion(camera)
        if motion.solution_sha256 != basis['camera_solution_sha256']:
            raise ValueError('The saved Camera solution has changed since registration.')
    if basis['version'] == 3:
        if basis['marker_evidence_sha256'] != _coordinate_fingerprint(metadata.get('info_points') or {}):
            raise ValueError('The marker evidence has changed since registration.')
        for column, expected in [('metric_quality', evidence['quality']), ('coordinate_unit', basis['unit']),
                                 ('coordinate_dimension', basis['coordinate_dimension'])]:
            if column not in rows or not rows[column].eq(expected).all():
                raise ValueError('Row quality does not match the coordinate contract.')
    return basis['unit'] == 'cm'


def normalize_rows(df, metadata, source_format, source_path, *, assume_cfr=False, fps=None, frame_origin=None,
                   time_evidence=None,
                   include_extrapolated=False):
    """Return a canonical point table; retain original columns and metadata."""
    out = df.copy()
    required = {"frame", "track_id"}
    missing = required - set(out.columns)
    if missing:
        raise ValueError(f"Missing required trajectory columns: {sorted(missing)}")
    # Reviewer CSV declares xywh_center_pixels; x/y are the box-centre coordinates.
    if not {"x", "y"}.issubset(out.columns):
        raise ValueError("No x/y point coordinates found; bbox edge columns are not silently substituted.")
    out["frame"] = pd.to_numeric(out["frame"], errors="coerce")
    def track_key(value):
        text = str(value).strip()
        number = re.fullmatch(r"([+-]?[0-9]+)(?:\.0+)?", text)
        return str(int(number[1])) if number else text or pd.NA

    out["track_id"] = out["track_id"].map(track_key, na_action="ignore").astype("string")
    out["x_raw"] = pd.to_numeric(out["x"], errors="coerce")
    out["y_raw"] = pd.to_numeric(out["y"], errors="coerce")
    video = metadata.get("info_video") or metadata.get("video_info") or {}
    basis = metadata.get('metric_coordinate_contract') or (video.get('metric_coordinate_contract') if isinstance(video, dict) else None)
    registered = 'metric_contract_id' in out or isinstance(basis, dict) and basis.get('version') in (2, 3)
    if not registered and len({"x_cm", "y_cm"} & set(out.columns)) == 1:
        raise ValueError("Physical coordinates must provide both x_cm and y_cm.")
    physical = _registered_coordinates(out, basis, metadata) if registered else False
    needs_scale_upgrade = registered and (basis.get('scale_status') == 'needs_scale_upgrade' or
        (metadata.get('analysis_scale_resolution') or {}).get('status') == 'needs_scale_upgrade')
    if physical:
        statuses = ['valid', 'extrapolated'] if include_extrapolated else ['valid']
        usable = out.metric_status.isin(statuses)
    for axis in ('x', 'y'):
        out[axis] = (pd.to_numeric(out[f'registered_{axis}_cm'], errors='coerce').where(usable)
                     if physical else out[f'{axis}_raw'])
    along = registered and basis['unit'] == 'cm_along_ruler'
    if along:
        out['ruler_s_cm'] = pd.to_numeric(out['registered_ruler_s_cm'], errors='coerce').where(out.metric_status.eq('valid_1d'))
        out[['x', 'y']] = np.nan
    elif registered and not physical:
        pixel_columns = (['origin_relative_x_px', 'origin_relative_y_px']
                         if basis.get('analysis_pixel_space') == 'origin_relative' else ['registered_x_px', 'registered_y_px'])
        out[['x', 'y']] = out[pixel_columns].to_numpy()
    if fps is None:
        fps = metadata.get("fps") or (video.get("fps") if isinstance(video, dict) else None)
    if frame_origin is None:
        frame_origin = metadata.get("frame_origin")
    if frame_origin is None and metadata.get("frame_numbering") == "decoded_order_1_based":
        frame_origin = 1
    rate = pd.to_numeric(fps, errors="coerce") if fps is not None else np.nan
    origin = pd.to_numeric(frame_origin, errors="coerce") if frame_origin is not None else np.nan
    declared_evidence = time_evidence or metadata.get("time_evidence")
    evidence = declared_evidence.strip() if isinstance(declared_evidence, str) else ""
    time_verified = False
    if registered and 'geometry_time_us' in out and out.geometry_time_us.notna().any():
        out['time_s'] = out.geometry_time_us / 1e6
        timeline = metadata.get('analysis_timeline', basis['timeline'])
        time_basis = timeline['timestamp_source']
        time_verified = (timeline.get('rate_verified') is True
                         and time_basis in ('pts', 'user_confirmed_cfr'))
        evidence = (timeline.get('cfr_confirmation') or {}).get('evidence') or (
            'Saved decoded-picture PTS' if time_basis == 'pts' else
            'Caller-confirmed decoded-picture cadence' if time_verified else '')
    elif "time_s" in out:
        out["time_s"] = pd.to_numeric(out["time_s"], errors="coerce")
        time_basis = "time_s_column"
        time_verified = bool(evidence)
    elif "timestamp_s" in out:
        out["time_s"] = pd.to_numeric(out["timestamp_s"], errors="coerce")
        time_basis = "timestamp_s_column"
        time_verified = bool(evidence)
    elif (assume_cfr or metadata.get("constant_frame_rate") is True) and math.isfinite(rate) and rate > 0 and math.isfinite(origin):
        out["time_s"] = (out["frame"] - origin) / rate
        time_basis = f"frame/fps ({rate} fps; frame_origin={origin})"
        time_verified = bool(assume_cfr)
        evidence = (evidence or 'Caller-confirmed decoded-picture cadence') if time_verified else ''
    else:
        out["time_s"] = np.nan
        time_basis = "unconfirmed_frame_rate_or_origin"
    out['analysis_time_s'] = out['time_s'] if time_verified else np.nan
    out["sample_id"] = str(metadata.get("sample_id", source_path.stem))
    out["source_format"] = source_format
    out["source_file"] = str(source_path)
    frame = out["frame"].to_numpy(float, na_value=np.nan)
    xy = out[["x", "y"]].to_numpy(float, na_value=np.nan)
    out["point_valid"] = (np.isfinite(frame) & (frame >= 1) & (frame == np.floor(frame))
                          & np.isfinite(xy).all(axis=1) & out["track_id"].notna())
    out['coordinate_unit'] = ('pixel' if basis['unit'] in ('px', 'pixel_only') else basis['unit']) if registered else 'pixel'
    out['coordinate_dimension'] = (basis.get('coordinate_dimension', '1d' if along else '2d')
                                   if registered else 'pixel')
    if registered:
        out['metric_quality'] = basis['scale']['quality']
    keep = backend_module('core.annotation_geometry').analysis_keep_mask(out)
    hard = hard_break_mask(out)
    out['point_valid'] &= ~hard
    if along:
        group = [name for name in ('class', 'track_id') if name in out]
        out = out.sort_values([*group, 'frame'], kind='stable')
        valid = np.isfinite(out.ruler_s_cm) & out.track_id.notna() & ~out.duplicated([*group, 'frame'], keep=False)
        if needs_scale_upgrade:
            valid &= False
        valid &= ~hard.reindex(out.index)
        out['point_valid'] = valid
        tracks = out.groupby(group, dropna=False)
        link = tracks.frame.diff().eq(1) & valid & tracks.point_valid.shift(fill_value=False)
        link &= ~link_breaks(out)
        step = tracks.ruler_s_cm.diff().where(link)
        dt = tracks.analysis_time_s.diff()
        out['ruler_displacement_cm'] = step
        out['ruler_distance_cm'] = step.abs()
        out['ruler_velocity_cm_s'] = step / dt.where(dt > 0)
        out['ruler_speed_cm_s'] = out.ruler_velocity_cm_s.abs()
        out['ruler_direction'] = np.sign(step)
        previous_direction = tracks.ruler_direction.shift()
        comparable = out.ruler_direction.notna() & previous_direction.notna()
        out['ruler_reversal'] = (out.ruler_direction * previous_direction).lt(0).astype('boolean').where(comparable)

    if needs_scale_upgrade:
        # Raw pixels remain available for inspection, but cannot enter a
        # physical-coordinate pipeline as if an uncommitted fit were saved.
        out['point_valid'] = False
        out.attrs['scale_upgrade_required'] = True
    out.attrs["metadata"] = metadata
    out.attrs["time_basis"] = time_basis
    out.attrs['time_verified'] = time_verified
    out.attrs['time_evidence'] = evidence if time_verified else None
    out.attrs["calibration"] = metadata.get("scale_calibration", video.get("scale_calibration") if isinstance(video, dict) else None)
    out.attrs["camera_motion_applied"] = bool(metadata.get("camera_motion_applied") is True or registered)
    if registered:
        out.attrs['metric_quality'] = basis['scale']['quality']
        out['analysis_admission'] = np.where(out.point_valid, 'included', 'excluded')
        extrapolated = out.metric_status.eq('extrapolated')
        out.loc[extrapolated & out.point_valid, 'analysis_admission'] = 'included_extrapolated'
        out.loc[extrapolated & ~out.point_valid, 'analysis_admission'] = 'excluded_extrapolated'
        out.loc[~keep.reindex(out.index), 'analysis_admission'] = 'excluded_analysis_keep'
        if needs_scale_upgrade:
            out['analysis_admission'] = 'excluded_needs_scale_upgrade'
        out.attrs['analysis_geometry_qc'] = dict(
            include_extrapolated=bool(include_extrapolated),
            included=int(out.point_valid.sum()), excluded=int((~out.point_valid).sum()),
            included_extrapolated=int((extrapolated & out.point_valid).sum()),
            excluded_extrapolated=int((extrapolated & ~out.point_valid).sum()),
            excluded_analysis_keep=int((~keep).sum()))
    return out.sort_values(["track_id", "frame"], kind="stable").reset_index(drop=True)


def load_trajectory(path, metadata_path=None, *, assume_cfr=False, fps=None, frame_origin=None, time_evidence=None,
                    include_extrapolated=False, scale_mode='analysis_compatibility'):
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in {".sqlite", ".sqlite3", ".db"}:
        return read_sqlite(path, assume_cfr=assume_cfr, fps=fps, frame_origin=frame_origin, time_evidence=time_evidence,
                           include_extrapolated=include_extrapolated, scale_mode=scale_mode)
    if suffix == ".csv":
        return read_csv(path, metadata_path, assume_cfr=assume_cfr, fps=fps, frame_origin=frame_origin,
                        time_evidence=time_evidence,
                        include_extrapolated=include_extrapolated, scale_mode=scale_mode)
    raise ValueError(f"Unsupported trajectory format: {suffix}")
