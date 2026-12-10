"""Shared raw SQLite evidence for geometry migration and read-only validation."""
import hashlib

import numpy as np
import pandas as pd

from ar_analysis_geometry.core.annotation_geometry import geometry_fingerprint


def _json_safe(value):
    """JSON has no NaN: report unavailable numeric values explicitly as null."""
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, np.ndarray)):
        return [_json_safe(v) for v in value]
    if isinstance(value, np.generic):
        return _json_safe(value.item())
    if isinstance(value, float) and not np.isfinite(value):
        return None
    return value


def source_rows(db, *, include_uid=False):
    cols = {row[1] for row in db.execute('PRAGMA table_info(reviewed_detections)')}
    names = [k for k in ('frame','x','y','class','track_id','camera_motion_dx','camera_motion_dy') if k in cols]
    if include_uid:
        names.append('_review_uid')
    return pd.read_sql_query('SELECT '+','.join(f'"{k}"' for k in names)+' FROM reviewed_detections ORDER BY rowid',db)


def row_content_digest(db):
    cursor = db.execute('SELECT * FROM reviewed_detections ORDER BY rowid')
    digest = hashlib.sha256(repr(cursor.description).encode())
    for group in iter(lambda: cursor.fetchmany(4096), []):
        digest.update(repr(group).encode('utf-8'))
    return digest.hexdigest()


def source_scope(rows, project, count):
    """Keep every row, but bind acceptance to an explicit, reviewable source window."""
    frames=pd.to_numeric(rows.frame,errors='coerce').to_numpy(float)
    invalid=~np.isfinite(frames)|(frames<1)|(frames!=np.floor(frames))
    declared=project.get('analysis_range')
    if declared is None and invalid.any():
        raise ValueError('Malformed decoded picture IDs require an explicit analysis_range and exclusion record.')
    bounds=declared if declared is not None else (frames.min(),frames.max())
    if not isinstance(bounds,(list,tuple)) or len(bounds)!=2:
        raise ValueError('analysis_range must contain two positive integer source picture IDs.')
    numeric=np.asarray(bounds,dtype=float)
    if not np.isfinite(numeric).all() or np.any(numeric!=np.floor(numeric)):
        raise ValueError('analysis_range boundaries must be integer source picture IDs.')
    first,last=map(int,numeric)
    if first<1 or first>last or last>count:
        raise ValueError(f'Analysis requires pictures {first}–{last}, but the decoded source has {count}.')
    inside=np.isfinite(frames)&(frames>=first)&(frames<=last)
    if np.any(invalid&inside):
        raise ValueError('Malformed decoded picture IDs inside the analysis range must be repaired from source evidence.')
    exclusions=None
    if invalid.any():
        # A NaN/unknown ID cannot be placed outside a window; do not infer its time.
        outside=np.isfinite(frames)&((frames<first)|(frames>last))
        if np.any(invalid&~outside):
            raise ValueError('Rows with unknown source picture IDs cannot be assigned outside the analysis range.')
        reason=project.get('invalid_rows_reason')
        if project.get('invalid_rows_policy')!='preserve_exclude_outside_analysis' or not isinstance(reason,str) or not reason.strip():
            raise ValueError('Malformed picture IDs outside the window need invalid_rows_policy=preserve_exclude_outside_analysis and invalid_rows_reason.')
        selected=rows.loc[invalid,['frame','x','y']]
        exclusions=dict(policy='preserve_exclude_outside_analysis',reason=reason.strip(),
            count=int(invalid.sum()),source_row_positions_0_based=np.flatnonzero(invalid).tolist(),
            source_frames=selected.frame.tolist(),raw_evidence_sha256=geometry_fingerprint(_json_safe(selected.to_dict('records'))))
    return first,last,~invalid&(frames<=count),inside&~invalid,exclusions



def verified_exclusion_uids(db, metadata):
    """Validate a published receipt in the same read transaction as the source rows."""
    from ar_analysis_geometry.core.scale_calibration import scale_definition_fingerprint

    revision = metadata.get('geometry_revision') or {}
    if revision.get('policy') != 'saved-geometry-revision-v2':
        return ()
    scope = revision.get('validation_scope') or {}
    if scope.get('publication_scope') != 'analysis_ready' or not all(
            scope.get(flag) is True for flag in ('analysis_ready', 'geometry_ready', 'metric_time_ready')):
        raise ValueError('Revision is not admitted for analysis.')
    exclusions = scope.get('row_exclusions')
    if exclusions is None:
        return ()
    if not isinstance(exclusions, dict) or row_content_digest(db) != revision.get('reviewed_rows_sha256'):
        raise ValueError('Exclusion receipt does not match the original SQLite rows.')
    rows = source_rows(db, include_uid=True)
    timeline = metadata.get('geometry_timeline') or {}
    count = timeline.get('decoded_picture_count') or (metadata.get('info_video') or {}).get('total_frames', 0)
    bounds = scope.get('analysis_range')
    project = dict(analysis_range=bounds, invalid_rows_policy=exclusions.get('policy'),
                   invalid_rows_reason=exclusions.get('reason'))
    try:
        _, _, _, _, observed = source_scope(rows, project, count)
    except (TypeError, ValueError) as error:
        raise ValueError(f'Exclusion receipt is invalid: {error}') from error
    if observed != exclusions or not observed:
        raise ValueError('Exclusion evidence or original row positions differ from the receipt.')
    scale = metadata.get('scale_calibration')
    binding = dict(policy=revision['policy'], source=revision.get('source_identity'),
        scale=scale_definition_fingerprint(scale),
        camera=((metadata.get('camera_anchor_keyframes') or {}).get('resolved_motion') or {}).get('id'),
        clock=geometry_fingerprint(metadata.get('geometry_timeline')),
        contract=(revision.get('coordinate_contract') or {}).get('id'), analysis_range=bounds,
        publication_scope=scope['publication_scope'], row_exclusions=observed,
        click_uncertainty=revision.get('click_uncertainty'))
    model = scale.get('type') if isinstance(scale, dict) else None
    if not any(geometry_fingerprint(dict(binding, target=target)) == revision.get('id')
               for target in (None, model)):
        raise ValueError('Exclusion receipt differs from the original revision identity.')
    uids = rows.iloc[observed['source_row_positions_0_based']]['_review_uid']
    if uids.isna().any() or uids.duplicated().any():
        raise ValueError('Exclusion source rows need unique identities.')
    return tuple(uids)
