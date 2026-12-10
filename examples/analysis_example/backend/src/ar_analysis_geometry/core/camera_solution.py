"""Persist final Camera poses; analysis reads these results without fitting anchors.

The annotation editor and an explicit migration may call ``freeze_camera_solution``.
Analysis must call ``analysis_camera_motion``. A stale/missing/corrupt active solution
is an unavailable registration, never an instruction to fit or substitute identity.
"""
from __future__ import annotations

import base64
from bisect import bisect_right
import copy
import hashlib
import json
import math
import zlib

import numpy as np

from ar_analysis_geometry.core.camera_geometry import (
    CAMERA_ENGINE_V1, TrailCameraMotion, camera_geometry_fingerprint, saved_camera_motion,
)

SOLUTION_SCHEMA = 'camera-solution-v1'
SOLUTION_ENCODING = 'zlib-f64le-3x3'
MAX_SOLUTION_FRAMES = 2_000_000
QUALITY_FIELDS = ('status', 'model', 'reason', 'assumption')


def _canonical_hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=True, sort_keys=True,
                                    separators=(',', ':'), allow_nan=False).encode('ascii')).hexdigest()


def _active(camera):
    if not camera:
        return False
    if 'enabled' in camera or 'keyframes' in camera:
        return bool(camera.get('enabled', True))
    return True


def normalize_camera_payload(camera):
    """Copy current Camera metadata or wrap a historical frame-to-anchors map."""
    if camera is not None and not isinstance(camera, dict):
        raise TypeError('Camera metadata must be a mapping.')
    result = copy.deepcopy(camera or {})
    if result and 'enabled' not in result and 'keyframes' not in result:
        result = dict(enabled=True, keyframes=result)
    return result


def _whole_frame(value):
    try:
        frame = float(value)
        return not isinstance(value, (bool, np.bool_)) and math.isfinite(frame) and frame >= 1 and frame.is_integer()
    except (TypeError, ValueError, OverflowError):
        return False


def _reference_frame(camera, solution=None):
    """Failure-state construction must not parse malformed observations twice."""
    reference = (solution or {}).get('reference_frame') or camera.get('geometry_reference_frame')
    if _whole_frame(reference):
        return int(float(reference))
    keyframes = camera.get('keyframes')
    if isinstance(keyframes, dict):
        observed = [int(float(frame)) for frame, points in keyframes.items()
                    if _whole_frame(frame) and isinstance(points, (list, tuple))
                    and any(point is not None for point in points)]
        if observed:
            return min(observed)
    return 1


def _frame_count(value):
    if isinstance(value, bool):
        raise ValueError('Camera solution needs a positive decoded-picture count.')
    count = int(value)
    if count != value or not 1 <= count <= MAX_SOLUTION_FRAMES:
        raise ValueError('Camera solution frame count is invalid or exceeds the supported snapshot size.')
    return count


def _quality_runs(motion, matrices):
    runs = []
    for frame, matrix in enumerate(matrices, 1):
        if getattr(motion, 'frame_policy', False):
            quality = motion.frame_quality(frame)
        else:
            quality = dict(status='legacy' if np.isfinite(matrix).all() else 'unregistered')
        quality = {key: str(value) for key, value in quality.items() if key in QUALITY_FIELDS and value is not None}
        quality.setdefault('status', 'unregistered')
        if np.isfinite(matrix).all():
            model = motion.model_for_frame(frame) if hasattr(motion, 'model_for_frame') else None
            if model is not None:
                quality['model'] = str(model)
        else:
            quality.pop('model', None)
        if runs and runs[-1]['quality'] == quality:
            runs[-1]['last'] = frame
        else:
            runs.append(dict(first=frame, last=frame, quality=quality))
    return runs


def freeze_camera_solution(camera, total_frames, *, frame_count_source='declared_frame_count'):
    """Explicitly solve/freeze an editor revision, returning a deep copied payload.

    The raw Anchor observations, selected model and historical review policy are
    retained. This does not upgrade the Camera policy. All decoded pictures are
    saved, including invalid poses as NaN and their explicit quality status.
    """
    result = normalize_camera_payload(camera)
    if not _active(result):
        return result
    count = _frame_count(total_frames)
    if any(int(frame) < 1 or int(frame) > count for frame in result.get('keyframes', {})):
        raise ValueError('Camera Anchor frame lies outside the decoded-picture domain; correct its source frame before saving.')
    existing = analysis_camera_motion(result)
    if existing.solution_status == 'saved_camera_solution' and existing.bounds == (1, count):
        if result['resolved_motion'].get('frame_count_source') != frame_count_source:
            result['resolved_motion']['frame_count_source'] = str(frame_count_source)
            result['resolved_motion']['id'] = _canonical_hash({key: value for key, value in result['resolved_motion'].items() if key != 'id'})
        return result
    evidence = copy.deepcopy(result)
    evidence.pop('resolved_motion', None)
    fitted = saved_camera_motion(evidence)
    matrices = np.asarray(fitted.matrices(range(1, count + 1)), dtype='<f8').reshape(count, 3, 3).copy()
    # Store one canonical invalid representation, never a partially usable matrix.
    matrices[~np.isfinite(matrices).all(axis=(1, 2))] = np.nan
    raw = matrices.tobytes(order='C')
    solution = dict(schema=SOLUTION_SCHEMA, encoding=SOLUTION_ENCODING, frame_start=1, frame_count=count,
                    frame_count_source=str(frame_count_source),
                    reference_frame=int(fitted.reference_frame),
                    geometry_engine_version=evidence.get('geometry_engine_version', CAMERA_ENGINE_V1),
                    review_policy=(evidence.get('review') or {}).get('policy'),
                    input_fingerprint=camera_geometry_fingerprint(evidence),
                    matrices_sha256=hashlib.sha256(raw).hexdigest(),
                    matrices_b64=base64.b64encode(zlib.compress(raw, level=6)).decode('ascii'),
                    quality_runs=_quality_runs(fitted, matrices))
    solution['id'] = _canonical_hash(solution)
    result['resolved_motion'] = solution
    # Validate our serialized result through the same read-only boundary.
    checked = analysis_camera_motion(result)
    if checked.solution_status != 'saved_camera_solution':
        raise ValueError('Failed to persist a valid final Camera solution: ' + checked.solution_status)
    return result


class SavedCameraSolution:
    """Camera protocol backed only by saved matrices or an explicit invalid state."""

    def __init__(self, camera, *, solution=None, matrices=None, status='missing_saved_camera_solution'):
        self.solution_status = status
        self.solution_sha256 = solution['id'] if solution is not None else None
        self.key = SOLUTION_SCHEMA + ':' + (self.solution_sha256 or status)
        self.engine_version = camera.get('geometry_engine_version', CAMERA_ENGINE_V1)
        self.active = _active(camera)
        self.samples = (((), ()),) if self.active else ()
        self.legacy_motion = {}
        self.floating = True
        self.frame_policy = True
        self.per_keyframe_models = False
        self.review = copy.deepcopy(camera.get('review'))
        self.mode = camera.get('model', 'auto')
        self.reference_frame = _reference_frame(camera, solution)
        self.bounds = (1, int(solution['frame_count'])) if solution is not None else None
        self._matrices = matrices
        self._runs = copy.deepcopy(solution['quality_runs']) if solution is not None else []
        self._run_starts = [run['first'] for run in self._runs]

    def matrices(self, frames):
        frames = np.asarray(list(frames), dtype=float).reshape(-1)
        if not self.active:
            return np.broadcast_to(np.eye(3), (len(frames), 3, 3)).copy()
        result = np.full((len(frames), 3, 3), np.nan)
        if self._matrices is not None:
            valid = np.isfinite(frames) & (frames == np.floor(frames)) & (frames >= 1) & (frames <= len(self._matrices))
            result[valid] = self._matrices[frames[valid].astype(int) - 1]
        return result

    def matrix(self, frame):
        return self.matrices([frame])[0]

    def frame_quality(self, frame):
        if not self.active:
            return dict(status='camera_disabled', transform_source='saved_identity')
        if self._matrices is None:
            return dict(status=self.solution_status, transform_source='unavailable')
        if not _whole_frame(frame) or not 1 <= int(float(frame)) <= len(self._matrices):
            return dict(status='outside_saved_camera_solution', transform_source='unavailable')
        index = bisect_right(self._run_starts, int(float(frame))) - 1
        return dict(self._runs[index]['quality'], transform_source='saved_camera_solution')

    def model_for_frame(self, frame):
        return self.frame_quality(frame).get('model')

    def reviewed_model(self):
        models = {run['quality'].get('model') for run in self._runs} - {None, 'none'}
        return 'mixed' if len(models) > 1 else next(iter(models), None)

    def project(self, frames, points, *, inverse):
        # Validate before the legacy matrix applicator converts frames to int64.
        # A fractional source-picture number is not an observation of its floor.
        if not len(points):
            return points
        frames = np.asarray(list(frames), dtype=float).reshape(-1)
        points = np.asarray(points, dtype=float)
        if points.shape != (len(frames), 2):
            raise ValueError('Camera projection needs one two-dimensional point per frame.')
        valid = np.isfinite(frames) & (frames == np.floor(frames)) & (frames >= 1)
        if self.bounds:
            valid &= frames <= self.bounds[1]
        result = np.full(points.shape, np.nan)
        if valid.any():
            # Applying the stored matrices performs no model fit or selection.
            result[valid] = TrailCameraMotion.project(self, frames[valid], points[valid], inverse=inverse)
        return result

    def to_reference(self, frames, points):
        return self.project(frames, points, inverse=True)

    def from_reference(self, frames, points):
        return self.project(frames, points, inverse=False)

    def reference_points(self, points):
        return TrailCameraMotion.reference_points(self, points)

    def reviewed_frame_matrix(self, frame):
        return self.matrix(frame), self.model_for_frame(frame)


def _decode(camera, solution):
    if not isinstance(solution, dict) or solution.get('schema') != SOLUTION_SCHEMA or solution.get('encoding') != SOLUTION_ENCODING:
        raise ValueError('Unsupported final Camera solution.')
    count = _frame_count(solution['frame_count'])
    if (solution.get('frame_start') != 1 or not _whole_frame(solution['reference_frame'])
            or not 1 <= int(float(solution['reference_frame'])) <= count):
        raise ValueError('Invalid final Camera reference or frame domain.')
    identity = solution.get('id')
    if not isinstance(identity, str) or identity != _canonical_hash({key: value for key, value in solution.items() if key != 'id'}):
        raise ValueError('Final Camera solution checksum mismatch.')
    if solution.get('input_fingerprint') != camera_geometry_fingerprint(camera):
        return None, 'stale_saved_camera_solution'
    expected = count * 9 * 8
    encoded = solution['matrices_b64']
    if not isinstance(encoded, str) or len(encoded) > 4 * (expected + 1024):
        raise ValueError('Invalid compressed Camera solution size.')
    packed = base64.b64decode(encoded, validate=True)
    decoder = zlib.decompressobj()
    raw = decoder.decompress(packed, expected + 1)
    if (len(raw) != expected or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail
            or hashlib.sha256(raw).hexdigest() != solution.get('matrices_sha256')):
        raise ValueError('Final Camera matrix payload is truncated or corrupt.')
    matrices = np.frombuffer(raw, dtype='<f8').reshape(count, 3, 3).copy()
    valid = np.isfinite(matrices).all(axis=(1, 2))
    if np.any(~valid & ~np.isnan(matrices).all(axis=(1, 2))):
        raise ValueError('A saved Camera matrix must be wholly finite or explicitly invalid.')
    if valid.any() and np.any(np.abs(np.linalg.det(matrices[valid])) <= 1e-12):
        raise ValueError('A saved Camera matrix is singular.')
    last = 0
    for run in solution['quality_runs']:
        first, end = run['first'], run['last']
        quality = run['quality']
        if (isinstance(first, bool) or isinstance(end, bool) or not isinstance(first, int) or not isinstance(end, int)
                or first != last + 1 or not first <= end <= count or not isinstance(quality, dict)
                or not isinstance(quality.get('status'), str) or any(key not in QUALITY_FIELDS or not isinstance(value, str)
                                                                      for key, value in quality.items())):
            raise ValueError('Final Camera quality runs do not cover the saved pictures.')
        last = end
    if last != count:
        raise ValueError('Final Camera quality runs are incomplete.')
    return matrices, 'saved_camera_solution'


def analysis_camera_motion(camera):
    """Load final poses only. Invalid or absent active results remain unavailable."""
    try:
        camera = normalize_camera_payload(camera)
    except (ValueError, TypeError):
        return SavedCameraSolution(dict(enabled=True), status='invalid_saved_camera_solution')
    if not _active(camera):
        return SavedCameraSolution(camera, status='camera_disabled')
    solution = camera.get('resolved_motion')
    if solution is None:
        return SavedCameraSolution(camera, status='missing_saved_camera_solution')
    try:
        matrices, status = _decode(camera, solution)
        if status == 'saved_camera_solution':
            return SavedCameraSolution(camera, solution=solution, matrices=matrices, status=status)
        return SavedCameraSolution(camera, status=status)
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, zlib.error):
        return SavedCameraSolution(camera, status='invalid_saved_camera_solution')


def editor_camera_frame_domain(camera, total_frames, metadata=None, *, source_count_verified=False, frame_values=()):
    """Choose the save domain without promoting a bad Anchor ID into a video count."""
    camera = normalize_camera_payload(camera)
    metadata = metadata or {}
    video = metadata.get('info_video') or {}
    timelines = [metadata.get('geometry_timeline'), video.get('geometry_timeline'),
                 (camera.get('review') or {}).get('timeline')]
    pts_counts = {len(timeline['pts_us']) for timeline in timelines
                  if isinstance(timeline, dict) and timeline.get('pts_us')}
    if len(pts_counts) > 1:
        raise ValueError('Conflicting decoded-picture timeline lengths; verify the source before saving Camera.')
    if source_count_verified:
        count, source = _frame_count(total_frames), 'verified_decoded_count'
        if pts_counts and count not in pts_counts:
            raise ValueError('Verified picture count and Camera timestamps disagree.')
    elif pts_counts:
        count, source = next(iter(pts_counts)), 'pts_count'
    elif video.get('total_frames') or video.get('frames') or total_frames and int(total_frames) > 1:
        count = _frame_count(total_frames if total_frames and int(total_frames) > 1 else video.get('total_frames', video.get('frames')))
        source = 'declared_frame_count'
    else:
        evidence = [int(frame) for frame in camera.get('keyframes', {})]
        evidence.extend(int(frame) for frame in frame_values
                        if frame is not None and np.isfinite(float(frame)) and float(frame) == int(frame) and int(frame) >= 1)
        count, source = max(evidence, default=1), 'annotation_extent'
    return _frame_count(count), source
