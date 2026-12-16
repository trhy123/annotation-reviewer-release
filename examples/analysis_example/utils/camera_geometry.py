from __future__ import annotations

import hashlib
import json
import math
from typing import Any

import cv2
import numpy as np


CAMERA_MODE_MIN_POINTS = {"translation": 1, "similarity": 2, "affine": 3, "perspective": 4}
INTEGER_CAMERA = 'reviewer-integer-v1'
FLOAT_CAMERA = 'reviewer-float-v2'
# Preserve imports used by external clients.
CAMERA_ENGINE_V1 = INTEGER_CAMERA
CAMERA_ENGINE_V2 = FLOAT_CAMERA
CANVAS_PADDING_PX = 4
LEGACY_REVIEW_POLICY = 'roi-reviewed-auto-v1'
PREVIOUS_FRAME_REVIEW_POLICY = 'roi-reviewed-auto-v2'
PREVIOUS_KEYFRAME_REVIEW_POLICY = 'roi-reviewed-auto-v3'
CAMERA_REVIEW_POLICY = 'roi-reviewed-auto-v4'
KEYFRAME_REVIEW_POLICIES = (PREVIOUS_KEYFRAME_REVIEW_POLICY, CAMERA_REVIEW_POLICY)
FRAME_REVIEW_POLICIES = (PREVIOUS_FRAME_REVIEW_POLICY, *KEYFRAME_REVIEW_POLICIES)
MAX_RECOVERY_FRAMES = 2
MAX_RECOVERY_US = 150_000
MAX_HOLD_FRAMES = 1


def camera_geometry_fingerprint(payload):
    evidence = {key: payload[key] for key in ('keyframes', 'model', 'threshold', 'anchor_count',
                 'geometry_engine_version', 'review') if key in payload}
    if (payload.get('review') or {}).get('policy') in KEYFRAME_REVIEW_POLICIES:
        evidence['geometry_reference_frame'] = payload.get('geometry_reference_frame') or min(
            (int(k) for k, points in payload.get('keyframes', {}).items()
             if any(point is not None for point in points)), default=1)
    enabled = payload.get('enabled', bool(evidence.get('keyframes')))
    content = json.dumps(evidence if enabled and evidence.get('keyframes') else {},
                         ensure_ascii=True, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(content.encode('ascii')).hexdigest()


def normalize_camera_review(value):
    if value is None:
        return None
    if not isinstance(value, dict) or value.get('policy') not in (LEGACY_REVIEW_POLICY, *FRAME_REVIEW_POLICIES):
        raise ValueError('Unsupported saved Camera review policy')
    roi = np.asarray(value.get('roi_px'), dtype=float).reshape(-1, 2)
    tolerances = np.asarray([value.get('observation_sigma_px'), value.get('max_disagreement_px')], dtype=float)
    if (len(roi) < 3 or not np.isfinite(roi).all() or np.any(np.ptp(roi, axis=0) <= 0)
            or not (np.isfinite(tolerances) & (tolerances > 0)).all()):
        raise ValueError('Invalid Camera review ROI or tolerances')
    extra = {}
    if value['policy'] in FRAME_REVIEW_POLICIES:
        timeline = value.get('timeline', {})
        times = list(map(int, timeline.get('pts_us', [])))
        if any(a >= b for a, b in zip(times, times[1:])):
            raise ValueError('Camera timestamps must increase strictly')
        fps = float(timeline.get('fps') or 0.)
        if not math.isfinite(fps) or fps < 0:
            raise ValueError('Invalid Camera frame rate')
        extra['timeline'] = dict(timeline, pts_us=times, fps=fps)
        extra['empty_frames'] = sorted(set(map(int, value.get('empty_frames', []))))
    return dict(policy=value['policy'], **extra, roi_px=roi.tolist(), observation_sigma_px=float(tolerances[0]),
                max_disagreement_px=float(tolerances[1]))


def interpolate_available_camera_points(frames, keys, points, *, floating=False):
    """Interpolate only within this anchor's observed range."""
    frames = np.asarray(frames, dtype=np.int64)
    positions = interpolate_camera_points(frames, keys, points, floating=floating)
    positions[(frames < keys[0]) | (frames > keys[-1])] = np.nan
    return positions


def interpolate_camera_points(frames, sample_frames, sample_points, *, floating=False):
    """Interpolate image positions and hold each endpoint outside the sampled range."""
    frames = np.asarray(frames, dtype=np.int64)
    keys = np.asarray(sample_frames, dtype=np.int64)
    points = np.asarray(sample_points, dtype=float)
    right = np.searchsorted(keys, frames, side='right')
    left = np.maximum(right - 1, 0)
    right = np.minimum(right, len(keys) - 1)
    ratio = (np.clip(frames, keys[0], keys[-1]) - keys[left]) / np.maximum(keys[right] - keys[left], 1)
    positions = points[left] + (points[right] - points[left]) * ratio[:, None]
    return positions if floating else np.rint(positions)


def translation_matrices(offsets):
    matrices = np.broadcast_to(np.eye(3, dtype=float), (len(offsets), 3, 3)).copy()
    matrices[:, :2, 2] = offsets
    return matrices


def inverse_camera_matrices(matrices, *, strict=False):
    """Invert camera transforms. Strict consumers get NaNs for singular frames."""
    matrices = np.asarray(matrices, dtype=float).reshape(-1, 3, 3)
    if np.all(matrices[:, :, :2] == np.eye(3)[:, :2]) and np.all(matrices[:, 2, 2] == 1):
        return translation_matrices(-matrices[:, :2, 2])
    try:
        return np.linalg.inv(matrices)
    except np.linalg.LinAlgError:
        inverses = np.empty_like(matrices)
        for index, matrix in enumerate(matrices):
            try:
                inverses[index] = np.linalg.inv(matrix)
            except np.linalg.LinAlgError:
                inverses[index] = np.nan if strict else np.eye(3, dtype=float)
        return inverses


def transform_points_homography(points, matrix):
    """Apply one projective transform, marking invalid projections with NaN."""
    values = np.asarray(points, dtype=float).reshape(-1, 2)
    homogeneous = np.column_stack([values, np.ones(len(values), dtype=float)])
    projected = (np.asarray(matrix, dtype=float).reshape(3, 3) @ homogeneous.T).T
    denominator = projected[:, 2]
    valid = np.isfinite(projected).all(axis=1) & (np.abs(denominator) > 1e-9)
    result = np.full_like(values, np.nan)
    result[valid] = projected[valid, :2] / denominator[valid, None]
    return result


def transform_trail_polylines(trails, matrix):
    if not trails or matrix is None or np.array_equal(matrix, np.eye(3)):
        return trails
    ends = np.cumsum([len(trail['points']) for trail in trails])
    points = transform_points_homography([point for trail in trails for point in trail['points']], matrix)
    result = []
    for trail, part in zip(trails, np.split(points, ends[:-1])):
        if not np.isfinite(part).all():
            continue
        original = np.asarray(trail['points'], dtype=float)
        phase_lengths = np.asarray(trail.get('phase_lengths',
            np.linalg.norm(np.diff(original, axis=0), axis=1)), dtype=float)
        result.append(dict(trail, points=part.tolist(),
            offset=float(trail.get('offset', 0.)), phase_lengths=phase_lengths.tolist()))
    return result


def fit_camera_motion(ref, cur, mode, threshold, *, floating=False, review_fit=False):
    """Fit the requested model or the next supported, non-degenerate one."""
    modes = list(CAMERA_MODE_MIN_POINTS)
    maximum = modes.index(mode) if mode in modes else len(modes) - 1
    count = len(ref)
    deltas = cur - ref
    translation_only = (np.allclose(deltas, deltas[0], atol=1e-9, rtol=0.) if floating else np.all(deltas == deltas[0]))
    if translation_only and not review_fit:
        maximum = 0
    for model in reversed(modes[:maximum + 1]):
        if count < CAMERA_MODE_MIN_POINTS[model]:
            continue
        if floating and model in {'perspective', 'affine'}:
            # Relative spread prevents a nearly collinear layout from supporting a plane fit.
            spreads = [np.linalg.svd(points - points.mean(axis=0), compute_uv=False) for points in (ref, cur)]
            if any(s[1] <= 1e-4 * s[0] for s in spreads):
                continue
        matrix = np.eye(3, dtype=float)
        inliers = count
        if model == "perspective":
            found, mask = cv2.findHomography(ref, cur, cv2.RANSAC if count > 4 and not review_fit else 0,
                                             max(1.0, threshold))
            if found is None or abs(found[2, 2]) <= 1e-9:
                continue
            matrix = found / found[2, 2]
            if mask is not None:
                inliers = int(mask.sum())
        elif model == "affine":
            design = np.column_stack((ref, np.ones(count)))
            coefficients, _, rank, _ = np.linalg.lstsq(design, cur, rcond=None)
            if rank < 3:
                continue
            matrix[:2] = coefficients.T
        elif model == "similarity":
            ref_center, cur_center = ref.mean(axis=0), cur.mean(axis=0)
            relative_ref, relative_cur = ref - ref_center, cur - cur_center
            norm_sq = np.square(relative_ref).sum()
            if norm_sq <= 1e-12:
                continue
            a = (relative_ref * relative_cur).sum() / norm_sq
            b = (relative_ref[:, 0] @ relative_cur[:, 1] - relative_ref[:, 1] @ relative_cur[:, 0]) / norm_sq
            matrix[:2, :2] = [[a, -b], [b, a]]
            matrix[:2, 2] = cur_center - matrix[:2, :2] @ ref_center
        else:
            delta = (cur - ref).mean(axis=0)
            matrix[:2, 2] = delta if floating else np.rint(delta)
            return matrix, model, inliers
        if np.isfinite(matrix).all() and abs(np.linalg.det(matrix)) > 1e-9:
            return matrix, model, inliers


def review_camera_models(reference, current, *, roi, mode='auto', observation_sigma_px, max_disagreement_px,
                         selected_model=None, consensus_refit=True):
    """Review training evidence and extrapolation separately under the saved model cap."""
    ref, cur, region = (np.asarray(points, dtype=float).reshape(-1, 2) for points in (reference, current, roi))
    if not len(ref) or len(ref) != len(cur) or len(region) < 3 or mode not in (*CAMERA_MODE_MIN_POINTS, 'auto'):
        raise ValueError('Camera model review needs paired anchors, an ROI and a recognized model cap')
    if not (np.isfinite(np.vstack((ref, cur, region))).all() and math.isfinite(observation_sigma_px)
            and math.isfinite(max_disagreement_px) and observation_sigma_px > 0 and max_disagreement_px > 0):
        raise ValueError('Invalid Camera review points or tolerances')
    models = list(CAMERA_MODE_MIN_POINTS)
    models = models if mode == 'auto' else models[:models.index(mode) + 1]
    if selected_model is not None:
        models = [selected_model]
    candidates, projections = {}, {}
    probe = np.vstack((region, region.mean(axis=0)))
    limit = 3 * observation_sigma_px
    for requested in models:
        minimum = CAMERA_MODE_MIN_POINTS[requested]
        if len(ref) < minimum:
            candidates[requested] = dict(status='unsupported_or_degenerate')
            continue
        # Permit one rejected anchor only when the proposed model has independent evidence left.
        indices = np.arange(len(ref))
        subsets = [indices]
        if len(ref) >= minimum + 2:
            subsets.extend(indices[indices != i] for i in indices)
        best = None
        for subset in subsets:
            matrix, fitted, _ = fit_camera_motion(ref[subset], cur[subset], requested, observation_sigma_px,
                                                   floating=True, review_fit=True)
            if fitted != requested:
                continue
            error = np.linalg.norm(transform_points_homography(ref, matrix) - cur, axis=1)
            valid = np.isfinite(error) & (error <= limit)
            loss = (np.sqrt(np.mean(np.square(error[valid]))) if consensus_refit else np.median(error[valid])) if valid.any() else math.inf
            score = (int(valid.sum()), -float(loss))
            if best is None or score > best[0]:
                best = score, matrix, error, valid
        if best is None:
            candidates[requested] = dict(status='unsupported_or_degenerate')
            continue
        _, matrix, error, valid = best
        if consensus_refit and int(valid.sum()) >= minimum:
            # A rejected-anchor trial proposes a consensus; it must not choose
            # the final fit by making only a subset's median residual small.
            # Refit every member of the consensus, retaining the robust result
            # if the least-squares refit would lose previously supported data.
            trial, fitted, _ = fit_camera_motion(ref[valid], cur[valid], requested, observation_sigma_px,
                                                  floating=True, review_fit=True)
            if fitted == requested:
                trial_error = np.linalg.norm(transform_points_homography(ref, trial) - cur, axis=1)
                trial_valid = np.isfinite(trial_error) & (trial_error <= limit)
                if int(trial_valid.sum()) >= int(valid.sum()):
                    matrix, error, valid = trial, trial_error, trial_valid
        inliers = int(valid.sum())
        supported = inliers >= max(minimum, len(ref) - int(len(subsets) > 1))
        backward = inverse_camera_matrices([matrix], strict=True)
        domain = bool(projection_domain_mask([matrix], np.vstack((region, ref)))[0]
                      and projection_domain_mask(backward, region)[0])
        compatible = bool(domain and supported)
        anchor_center = ref[valid].mean(axis=0) if inliers else np.zeros(2)
        _, spread, axes = np.linalg.svd(ref[valid] - anchor_center, full_matrices=False)
        required_axes = 0 if requested == 'translation' else 1 if requested == 'similarity' else 2
        wide = len(spread) >= required_axes and all(s >= 4 * observation_sigma_px for s in spread[:required_axes])
        roi_noise = 0.
        if required_axes and wide:
            delta = probe - anchor_center
            leverage = (np.linalg.norm(delta, axis=1) / np.linalg.norm(spread) if required_axes == 1 else
                        np.linalg.norm((delta @ axes.T) / spread, axis=1))
            roi_noise = float(leverage.max() * observation_sigma_px)
            wide = roi_noise <= max_disagreement_px
        redundant = inliers > minimum
        loo_error, loo_spread = 0., 0.
        loo_errors, loo_spreads = [None] * len(ref), [None] * len(ref)
        if compatible and wide and redundant and selected_model is None:
            for i in indices[valid]:
                keep = valid & (indices != i)
                trial, fitted, _ = fit_camera_motion(ref[keep], cur[keep], requested, observation_sigma_px,
                                                      floating=True, review_fit=True)
                if fitted != requested or not projection_domain_mask([trial], probe)[0]:
                    loo_errors[int(i)] = loo_error = math.inf
                    break
                loo_errors[int(i)] = float(np.linalg.norm(transform_points_homography(ref[i:i+1], trial)[0] - cur[i]))
                loo_spreads[int(i)] = float(np.max(np.linalg.norm(transform_points_homography(probe, trial)
                                                                - transform_points_homography(probe, matrix), axis=1)))
                loo_error = max(loo_error, loo_errors[int(i)])
                loo_spread = max(loo_spread, loo_spreads[int(i)])
        admissible = compatible and wide and (not redundant or loo_error <= limit and loo_spread <= max_disagreement_px)
        reasons = []
        if not domain:
            reasons.append('invalid_projection_domain')
        if not supported:
            reasons.append('anchor_residual_exceeds_limit')
        if not wide:
            reasons.append('insufficient_spatial_support')
        if loo_error > limit:
            reasons.append('holdout_residual_exceeds_limit')
        if loo_spread > max_disagreement_px:
            reasons.append('holdout_roi_disagreement_exceeds_limit')
        candidates[requested] = dict(status='compatible' if compatible else 'invalid_domain' if not domain else 'residual_exceeds_noise',
                                     residuals_px=error.tolist(), inlier_count=inliers, inliers=valid.tolist(),
                                     has_redundant_anchors=redundant, has_spatial_support=wide, admissible=admissible,
                                     holdout_max_px=loo_error, holdout_roi_spread_px=loo_spread,
                                     roi_anchor_noise_px=roi_noise, matrix=matrix,
                                     fit_strategy='consensus_least_squares' if consensus_refit else 'historical_median_consensus',
                                     rejection_reasons=reasons, residual_limit_px=limit,
                                     roi_disagreement_limit_px=max_disagreement_px,
                                     holdout_residuals_px=loo_errors, holdout_roi_spreads_px=loo_spreads,
                                     used_anchor_indices=indices[valid].tolist(), excluded_anchor_indices=indices[~valid].tolist())
        if compatible:
            projections[requested] = transform_points_homography(probe, matrix)
    def difference(names):
        values = [projections[name] for name in names]
        return max((float(np.max(np.linalg.norm(a - b, axis=1)))
                    for i, a in enumerate(values) for b in values[:i]), default=0.)
    disagreement = difference(projections)
    eligible = [name for name, data in candidates.items() if data.get('admissible')
                and (name == 'translation' or data['has_redundant_anchors'] or mode != 'auto')]
    if eligible:
        coverage = max(candidates[name]['inlier_count'] for name in eligible)
        eligible = [name for name in eligible if candidates[name]['inlier_count'] == coverage]
    admissible_disagreement = difference(eligible)
    if mode == 'auto' and admissible_disagreement > max_disagreement_px:
        eligible = []
    # A high-order fit rejected for extrapolation/holdout evidence must not
    # describe an accepted simple model as ambiguous. Keep both measurements.
    status = ('compatible_with_declared_noise' if eligible else
              'model_ambiguous' if admissible_disagreement > max_disagreement_px else
              'independent_validation_required' if projections else 'no_compatible_model')
    if not consensus_refit:
        status = ('model_ambiguous' if disagreement > max_disagreement_px else
                  'compatible_with_declared_noise' if projections else 'no_compatible_model')
    return dict(candidates=candidates, max_roi_disagreement_px=disagreement,
                eligible_roi_disagreement_px=admissible_disagreement, eligible=eligible, status=status)


def _camera_review(ref, cur, mode, review, *, selected_model=None):
    return review_camera_models(ref, cur, roi=review['roi_px'], mode=mode,
        observation_sigma_px=review['observation_sigma_px'], max_disagreement_px=review['max_disagreement_px'],
        selected_model=selected_model, consensus_refit=review['policy'] == CAMERA_REVIEW_POLICY)


def camera_motion_from_anchors(
    current_points: list[tuple[int, int]],
    reference_points: list[tuple[int, int]],
    activity_points: list[tuple[int, int]] | None = None,
    *, threshold: float = 1.0, mode: str = "auto", floating=False,
) -> dict[str, Any]:
    if not current_points or not reference_points:
        return {"active": False, "dx": 0, "dy": 0, "model": "none", "homography": np.eye(3, dtype=float).tolist()}
    count = min(len(current_points), len(reference_points))
    cur = np.array(current_points[:count], dtype=np.float64)
    ref = np.array(reference_points[:count], dtype=np.float64)
    absolute_deltas = cur - ref
    activity_base = ref
    if activity_points:
        activity_count = min(count, len(activity_points))
        if activity_count > 0:
            activity_base = np.array(activity_points[:activity_count], dtype=np.float64)
            cur_for_activity = cur[:activity_count]
        else:
            cur_for_activity = cur
    else:
        cur_for_activity = cur
    movement_deltas = cur_for_activity - activity_base
    movement = float(np.max(np.linalg.norm(movement_deltas, axis=1))) if len(movement_deltas) else 0.0
    absolute_movement = float(np.max(np.linalg.norm(absolute_deltas, axis=1))) if len(absolute_deltas) else 0.0
    active = bool(movement > 0.0 and movement >= threshold)
    centroid_delta = np.mean(movement_deltas, axis=0) if len(movement_deltas) else np.array([0.0, 0.0])
    dx, dy = (centroid_delta.tolist() if floating else np.rint(centroid_delta).astype(int).tolist()) if active else (0, 0)
    matrix, model, inliers = fit_camera_motion(ref, cur, mode, threshold, floating=floating)
    if absolute_movement == 0.0:
        model = "none"
    return {
        "active": active,
        "dx": dx,
        "dy": dy,
        "source": "keyframe",
        "model": model,
        "anchor_count": int(count),
        "inlier_count": int(inliers),
        "homography": matrix.tolist(),
    }

def camera_anchor_references(samples, mode="auto", threshold=1.0, *, floating=False, connected_only=False, review=None):
    """Bring late-starting anchors into the established reference space when they overlap."""
    references = [None] * len(samples)
    for epoch, start in enumerate(sorted({keys[0] for keys, _ in samples if keys})):
        known, observed = [], []
        for ref, (keys, points) in zip(references, samples):
            if ref is not None and keys[0] <= start <= keys[-1]:
                known.append(ref)
                observed.append(interpolate_camera_points([start], keys, points, floating=floating)[0])
        entering = [slot for slot, (keys, _) in enumerate(samples) if keys and keys[0] == start]
        positions = [samples[slot][1][0] for slot in entering]
        if known and review and review['policy'] in FRAME_REVIEW_POLICIES:
            # Connect groups through actual shared observations only.
            pairs = [(ref, values[keys.index(start)]) for ref, (keys, values) in zip(references, samples)
                     if ref is not None and start in keys]
            if not pairs or len(pairs) == 1 and mode != 'translation':
                continue
            known, observed = zip(*pairs)
        if known:
            if review is not None:
                decision = _camera_review(known, observed, mode, review)
                if not decision['eligible']:
                    continue
                model = decision['eligible'][0 if mode == 'auto' or review['policy'] in FRAME_REVIEW_POLICIES else -1]
                transform = decision['candidates'][model]['matrix']
            else:
                transform = camera_motion_from_anchors(observed, known, threshold=threshold, mode=mode,
                                                       floating=floating)["homography"]
            projected = transform_points_homography(positions, np.linalg.inv(transform))
            positions = [tuple(value) if np.isfinite(value).all() else None if connected_only else point
                         for value, point in zip(projected, positions)]
        elif epoch and connected_only:
            continue
        for slot, point in zip(entering, positions):
            references[slot] = point
    return references


def _fixed_camera_anchor_references(samples, frame, mode, review):
    """Seed the selected keyframe exactly. Connect other anchors through shared observations."""
    observations = {key: {} for keys, _ in samples for key in keys}
    for slot, (keys, points) in enumerate(samples):
        for key, point in zip(keys, points):
            observations[key][slot] = point
    references = dict(observations.get(frame, {}))
    if not references:
        return [None] * len(samples)
    ordered = sorted(observations, key=lambda key: (abs(frame - key), key))
    previous_count = -1
    while len(references) > previous_count and len(references) < len(samples):
        previous_count = len(references)
        for key in ordered:
            points = observations[key]
            shared = points.keys() & references.keys()
            entering = points.keys() - references.keys()
            minimum = 1 if mode == 'translation' or len(samples) == 1 else 2
            if not entering or len(shared) < minimum:
                continue
            slots = sorted(shared)
            fit = _camera_review([references[i] for i in slots], [points[i] for i in slots], mode, review)
            if fit['eligible']:
                matrix = fit['candidates'][fit['eligible'][0]]['matrix']
                for slot, point in zip(sorted(entering), transform_points_homography(
                        [points[i] for i in sorted(entering)], np.linalg.inv(matrix))):
                    if np.isfinite(point).all():
                        references[slot] = tuple(point)
    return [references.get(slot) for slot in range(len(samples))]


def projection_domain_mask(matrices, polygon):
    """Check the denominator on a convex region, including its interior."""
    matrices = np.asarray(matrices, dtype=float).reshape(-1, 3, 3)
    points = np.asarray(polygon, dtype=float).reshape(-1, 2)
    with np.errstate(invalid='ignore', over='ignore'):
        projected = matrices @ np.column_stack((points, np.ones(len(points)))).T
        denominator = projected[:, 2]
        sign = np.sign(denominator[:, :1])
        scale = np.max(np.abs(denominator), axis=1, keepdims=True)
        return (np.isfinite(projected).all(axis=(1, 2)) & (scale[:, 0] > 0)
                & (denominator * sign > 1e-6 * scale).all(axis=1))


def expanded_motion_bounds(inverses, width, height, *, include_reference=True, whole_polygons=False, pad=CANVAS_PADDING_PX,
                           max_pixels=None):
    """Return padded integer bounds around the inverse-warped video corners."""
    corners = np.array([[0, 0, 1], [width, 0, 1], [width, height, 1], [0, height, 1]], dtype=float)
    inverses = np.asarray(inverses, dtype=float).reshape(-1, 3, 3)
    if max_pixels is not None and not projection_domain_mask(inverses, corners[:, :2]).all():
        raise ValueError('Camera warp crosses a projective horizon or has an invalid frame')
    projected = (inverses @ corners.T).transpose(0, 2, 1)
    denominator = projected[:, :, 2]
    valid = np.isfinite(projected).all(axis=2) & (np.abs(denominator) > 1e-9)
    if whole_polygons:
        valid &= valid.all(axis=1, keepdims=True)
    points = projected[:, :, :2][valid] / denominator[valid, None]
    if include_reference or not len(points):
        points = np.concatenate((points, corners[:, :2]))
    min_x, min_y = points.min(axis=0)
    max_x, max_y = points.max(axis=0)
    left, top = math.floor(min_x) - pad, math.floor(min_y) - pad
    right, bottom = math.ceil(max_x) + pad, math.ceil(max_y) + pad
    if max_pixels is not None and ((right - left) * (bottom - top) > max_pixels
                                   or max(right - left, bottom - top) > max(32768, width, height)):
        raise ValueError('Expanded Camera canvas exceeds the pixel budget')
    return left, top, right, bottom


def interpolate_camera_pose(left, right, weight, roi):
    """Interpolate translation, polar rotation, log stretch and projective depth."""
    def decompose(matrix):
        matrix = matrix / matrix[2, 2]
        t, p = matrix[:2, 2], matrix[2, :2]
        jac = matrix[:2, :2] - np.outer(t, p)
        u, scale, vt = np.linalg.svd(jac)
        rot = u @ vt
        if np.linalg.det(rot) <= 0 or scale.min() <= 1e-9:
            raise ValueError('Camera orientation is degenerate')
        return t, p, math.atan2(rot[1, 0], rot[0, 0]), (vt.T * np.log(scale)) @ vt

    ta, pa, a, sa = decompose(left)
    tb, pb, b, sb = decompose(right)
    angle = a + weight * math.remainder(b - a, math.tau)
    c, s = math.cos(angle), math.sin(angle)
    values, axes = np.linalg.eigh(sa + weight * (sb - sa))
    stretch = (axes * np.exp(values)) @ axes.T
    t, p = ta + weight * (tb - ta), pa + weight * (pb - pa)
    matrix = np.eye(3)
    matrix[:2, 2], matrix[2, :2] = t, p
    matrix[:2, :2] = np.array([[c, -s], [s, c]]) @ stretch + np.outer(t, p)
    if not projection_domain_mask([matrix, np.linalg.inv(matrix)], roi).all():
        raise ValueError('Unstable Camera projection')
    return matrix


class TrailCameraMotion:
    """Camera transforms shared by trail compilation, picking and rendering."""

    def __init__(self, key, samples, legacy_motion, threshold, mode="auto", bounds=None, *,
                 floating=False, review=None, reference_frame=None):
        self.key = key
        samples = tuple(samples)
        self.anchor_slot_ids = tuple(index for index, (frames, _) in enumerate(samples) if frames)
        self.samples = tuple((tuple(frames), tuple(points)) for frames, points in samples if frames)
        self.legacy_motion = legacy_motion
        self.threshold = threshold
        self.mode = mode
        self.floating = floating
        self.review = normalize_camera_review(review)
        self.frame_policy = self.review is not None and self.review['policy'] in FRAME_REVIEW_POLICIES
        self.per_keyframe_models = self.review is not None and self.review['policy'] in KEYFRAME_REVIEW_POLICIES
        self._quality = {}
        self._reviews = {}
        self._review_matrices = {}
        self.bounds = bounds or ((
            min(keys[0] for keys, _ in self.samples), max(keys[-1] for keys, _ in self.samples)
        ) if self.samples else None)
        self.reference_frame = int(reference_frame or (self.bounds[0] if self.bounds else 1)) if self.per_keyframe_models else (
            self.bounds[0] if self.bounds else 1)
        if self.per_keyframe_models and self.samples:
            references = _fixed_camera_anchor_references(self.samples, self.reference_frame, mode, self.review)
        else:
            references = camera_anchor_references(self.samples, mode, threshold, floating=floating,
                                                   connected_only=floating, review=self.review)
        self.reference = np.asarray([point if point is not None else (np.nan, np.nan) for point in references])

    def _connected_observations(self, frame):
        points = np.array([values[keys.index(frame)] if frame in keys else (np.nan, np.nan)
                           for keys, values in self.samples])
        valid = np.isfinite(points).all(axis=1) & np.isfinite(self.reference).all(axis=1)
        return self.reference[valid], points[valid]

    def _review_frame(self, frame, *, selected_model=None):
        if self.frame_policy:
            reference, points = self._connected_observations(frame)
            if not len(points):
                return dict(status='missing_connected_reference', candidates={}, eligible=[])
            decision = _camera_review(reference, points, self.mode, self.review)
            decision['anchor_slots'] = [self.anchor_slot_ids[slot] for slot, (keys, _) in enumerate(self.samples)
                                        if frame in keys and np.isfinite(self.reference[slot]).all()]
            decision['frame'] = int(frame)
            decision['eligible'] = [name for name in decision['eligible']
                                    if name == 'translation' or decision['candidates'][name]['has_redundant_anchors']]
            if self.review['policy'] == CAMERA_REVIEW_POLICY and not decision['eligible'] and decision['status'] == 'compatible_with_declared_noise':
                decision['status'] = 'independent_validation_required'
            return decision
        points = np.array([interpolate_available_camera_points([frame], keys, values, floating=True)[0]
                           for keys, values in self.samples])
        valid = np.isfinite(points).all(axis=1) & np.isfinite(self.reference).all(axis=1)
        return (_camera_review(self.reference[valid], points[valid], self.mode, self.review, selected_model=selected_model)
                if valid.any() else dict(status='missing_connected_reference', candidates={}, eligible=[]))

    def review_for_frame(self, frame):
        frame = int(frame) if self.frame_policy else int(np.clip(frame, *self.bounds))
        if frame not in self._reviews:
            self._reviews[frame] = self._review_frame(frame)
        return self._reviews[frame]

    def reviewed_model(self):
        if not hasattr(self, '_reviewed_model'):
            keyframes = sorted({frame for frames, _ in self.samples for frame in frames})
            if self.frame_policy:
                models = list(CAMERA_MODE_MIN_POINTS)
                self._keys = sorted(set(keyframes) | set(self.review['empty_frames']))
                if self.per_keyframe_models:
                    self._selected_models = {}
                    for frame in keyframes:
                        eligible = self.review_for_frame(frame)['eligible']
                        if eligible:
                            self._selected_models[frame] = eligible[0]
                    self._supports = list(self._selected_models)
                    selected = set(self._selected_models.values())
                    self._reviewed_model = ('mixed' if len(selected) > 1 else next(iter(selected), None))
                    return self._reviewed_model
                votes = {name: [] for name in models}
                for frame in keyframes:
                    decision = self.review_for_frame(frame)
                    for name in decision['eligible']:
                        votes[name].append(frame)
                # Retain the 0.75.5 majority vote for explicitly saved v2 reviews.
                chosen = max(models, key=lambda name: len(votes[name]))
                self._reviewed_model = chosen if votes[chosen] else None
                self._supports = votes[chosen]
                return self._reviewed_model
            check_frames = sorted(set(keyframes) | {(a + b) // 2 for a, b in zip(keyframes, keyframes[1:])})
            common = set(CAMERA_MODE_MIN_POINTS)
            has_eligible_frame = False
            for frame in check_frames:
                eligible = self.review_for_frame(frame)['eligible']
                if eligible:
                    has_eligible_frame = True
                    common.intersection_update(eligible)
                if not common:
                    break
            ordered = [model for model in CAMERA_MODE_MIN_POINTS if has_eligible_frame and model in common]
            self._reviewed_model = ordered[0 if self.mode == 'auto' else -1] if ordered else None
        return self._reviewed_model

    def time_us(self, frame):
        timeline = self.review['timeline']
        times = timeline['pts_us']
        if times:
            return times[frame - 1] if 1 <= frame <= len(times) else None
        return round((frame - 1) * 1e6 / timeline['fps']) if timeline['fps'] else None

    def frame_quality(self, frame):
        frame = int(frame)
        if self.frame_policy:
            self.reviewed_frame_matrix(frame)
            return dict(self._quality[frame])
        if not self.samples and not self.legacy_motion:
            return dict(status='camera_disabled')
        return dict(status='legacy' if np.isfinite(self.matrix(frame)).all() else 'unregistered')

    def _resolve_pose(self, frame, model):
        from bisect import bisect_left, bisect_right

        failed = np.full((3, 3), np.nan), None
        qc = self._quality[frame] = dict(status='source_fallback')
        if not model:
            qc['reason'] = 'no_supported_model'
            return failed
        def candidate(index):
            family = self._selected_models[index] if self.per_keyframe_models else model
            return self.review_for_frame(index)['candidates'][family], family

        i = bisect_left(self._supports, frame)
        if i < len(self._supports) and self._supports[i] == frame:
            fit, family = candidate(frame)
            qc.update(status='observed' if all(fit['inliers']) else 'reestimated', inliers=fit['inliers'])
            if self.per_keyframe_models:
                qc['model'] = family
                if len(fit['inliers']) == 1:
                    qc['assumption'] = 'translation_only_one_anchor'
            return fit['matrix'], family
        roi = np.asarray(self.review['roi_px'])
        if i == 0 or i == len(self._supports):
            if len(self._supports) < 2 or self.bounds[0] <= frame <= self.bounds[1]:
                qc['reason'] = 'outside_supported_keyframes'
                return failed
            edge, near = self._supports[:2] if not i else self._supports[-2:][::-1]
            if abs(edge - frame) > MAX_HOLD_FRAMES:
                return failed
            t0, t1 = self.time_us(edge), self.time_us(frame)
            if t0 is None or t1 is None or abs(t1 - t0) > MAX_RECOVERY_US:
                return failed
            fit, family = candidate(edge)
            matrix = fit['matrix']
            delta = transform_points_homography(roi, matrix) - transform_points_homography(roi, candidate(near)[0]['matrix'])
            if np.linalg.norm(delta, axis=1).max() > self.review['observation_sigma_px']:
                return failed
            qc.update(status='bounded_hold', support=[edge, near], span_us=abs(t1 - t0))
            return matrix, family
        left, right = self._supports[i-1:i+1]
        missing = bisect_right(self._keys, left) < bisect_left(self._keys, right)
        start, end, now = map(self.time_us, (left, right, frame))
        span = None if start is None or end is None else end - start
        if missing and (right - left - 1 > MAX_RECOVERY_FRAMES or span is None or span > MAX_RECOVERY_US):
            qc.update(reason='rejected_keyframe_gap', support=[left, right], span_us=span)
            return failed
        if self.review['timeline']['pts_us'] and (span is None or now is None):
            return failed
        fit_a, family_a = candidate(left)
        fit_b, family_b = candidate(right)
        a, b = fit_a['matrix'], fit_b['matrix']
        delta = transform_points_homography(roi, a) - transform_points_homography(roi, b)
        if np.linalg.norm(delta, axis=1).max() > np.linalg.norm(np.ptp(roi, axis=0)):
            return failed
        weight = ((now - start) / span if self.review['timeline']['pts_us']
                  else (frame - left) / (right - left))
        try:
            matrix = interpolate_camera_pose(a, b, weight, roi)
        except (ValueError, np.linalg.LinAlgError):
            return failed
        family = family_a if family_a == family_b else 'mixed'
        if self.per_keyframe_models:
            reference, observed = self._connected_observations(frame)
            if len(observed):
                residual = np.linalg.norm(transform_points_homography(reference, matrix) - observed, axis=1)
                if not (np.isfinite(residual) & (residual <= 3 * self.review['observation_sigma_px'])).all():
                    qc.update(reason='conflicting_observations', support=[left, right], span_us=span)
                    return failed
            qc['model'] = family
        qc.update(status='interpolated_short_gap' if missing else 'interpolated',
                  support=[left, right], span_us=span, weight=weight)
        return matrix, family

    def reviewed_frame_matrix(self, frame):
        model = self.reviewed_model()
        if self.frame_policy:
            frame = int(frame)
            if frame not in self._review_matrices:
                self._review_matrices[frame] = self._resolve_pose(frame, model)
            return self._review_matrices[frame]
        if model is None:
            return np.full((3, 3), np.nan), None
        frame = int(np.clip(frame, *self.bounds))
        if frame not in self._review_matrices:
            decision = self._reviews.get(frame) or self._review_frame(frame, selected_model=model)
            self._review_matrices[frame] = ((decision['candidates'][model]['matrix'], model) if model in decision['eligible']
                                            else (np.full((3, 3), np.nan), None))
        return self._review_matrices[frame]

    def matrices(self, frames):
        if self.samples:
            if self.review is not None and (self.frame_policy or len(self.samples) > 1):
                return np.asarray([self.reviewed_frame_matrix(frame)[0] for frame in frames], dtype=float).reshape(-1, 3, 3)
            if self.bounds is not None:
                frames = np.clip(frames, *self.bounds)
            points = np.stack([interpolate_available_camera_points(frames, keys, values, floating=self.floating)
                               for keys, values in self.samples], axis=1)
            reference = self.reference
            valid = np.isfinite(points).all(axis=2) & np.isfinite(reference).all(axis=1)
            if len(self.samples) == 1 or self.mode == "translation":
                offsets = np.nansum(points - reference, axis=1) / np.maximum(valid.sum(axis=1)[:, None], 1)
                matrices = translation_matrices(offsets if self.floating else np.rint(offsets))
            else:
                matrices = np.asarray([camera_motion_from_anchors(list(current[mask]), list(reference[mask]),
                                       threshold=self.threshold, mode=self.mode, floating=self.floating)['homography']
                                       for current, mask in zip(points, valid)], dtype=float).reshape(-1, 3, 3)
            if self.floating:
                matrices[~valid.any(axis=1)] = np.nan
            return matrices
        result = []
        for frame in frames:
            motion = self.legacy_motion.get(int(frame), {})
            matrix = np.eye(3)
            raw = motion.get('homography')
            if raw is not None:
                shape = np.asarray(raw, dtype=float).reshape(3, 3)
                if np.isfinite(shape).all() and abs(shape[2, 2]) > 1e-9:
                    result.append(shape / shape[2, 2])
                    continue
            dx, dy = float(motion.get('dx', 0)), float(motion.get('dy', 0))
            if motion.get('active') and math.hypot(dx, dy) >= self.threshold:
                matrix[:2, 2] = (round(dx), round(dy))
            result.append(matrix)
        return np.asarray(result, dtype=float).reshape(-1, 3, 3)

    def matrix(self, frame):
        return self.matrices([int(frame)])[0]

    def model_for_frame(self, frame):
        """Resolved model for display; an unavailable transform is never 'no motion'."""
        if not self.samples:
            return self.legacy_motion.get(int(frame), {}).get('model')
        if self.review is not None and (self.frame_policy or len(self.samples) > 1):
            return self.reviewed_frame_matrix(frame)[1]
        index = int(np.clip(frame, *self.bounds)) if self.bounds else int(frame)
        points = np.array([interpolate_available_camera_points([index], keys, values, floating=self.floating)[0]
                           for keys, values in self.samples])
        valid = np.isfinite(points).all(axis=1) & np.isfinite(self.reference).all(axis=1)
        if not valid.any():
            return None
        return camera_motion_from_anchors(points[valid].tolist(), self.reference[valid].tolist(),
                                          threshold=self.threshold, mode=self.mode, floating=self.floating)['model']

    def reference_points(self, points):
        if not len(points):
            return points
        values = np.asarray(points, dtype=float)
        xy = self.to_reference(values[:, 0], values[:, 1:3])
        return [(int(frame), float(x), float(y)) for frame, (x, y) in zip(values[:, 0], xy)
                if math.isfinite(x) and math.isfinite(y)]

    def to_reference(self, frames, points):
        return self.project(frames, points, inverse=True)

    def from_reference(self, frames, points):
        return self.project(frames, points, inverse=False)

    def project(self, frames, points, *, inverse):
        if not len(points):
            return points
        points = np.asarray(points, dtype=float)
        unique, indexes = np.unique(np.asarray(frames, dtype=np.int64), return_inverse=True)
        matrices = self.matrices(unique)
        if inverse:
            matrices = inverse_camera_matrices(matrices, strict=self.floating)
        if np.all(matrices[:, :, :2] == np.eye(3)[:, :2]) and np.all(matrices[:, 2, 2] == 1):
            return points + matrices[indexes, :2, 2]
        result = np.empty((len(points), 2), dtype=float)
        for start in range(0, len(points), 65536):
            end = min(start + 65536, len(points))
            selected = matrices[indexes[start:end]]
            projected = np.einsum('nij,nj->ni', selected[:, :, :2], points[start:end]) + selected[:, :, 2]
            scale = projected[:, 2]
            valid = np.abs(scale) > 1e-9
            if self.review is not None:
                center = np.mean(self.review['roi_px'], axis=0)
                signs = np.sign(selected[:, 2, :2] @ center + selected[:, 2, 2])
                valid &= scale * signs > 1e-9
            result[start:end] = projected[:, :2] / np.where(valid, scale, np.nan)[:, None]
        return result


def saved_camera_motion(payload, *, engine_version=None):
    """Decode compact Reviewer anchor slots into the shared Camera interpolator.

    Inputs are source pixels and one-based decoded frame numbers. Matrices map
    the established reference pixels to source pixels at the requested frames.
    """
    if engine_version not in (None, INTEGER_CAMERA, FLOAT_CAMERA):
        raise ValueError(f'Unsupported Camera engine {engine_version!r}')
    stored = payload.get('geometry_engine_version', INTEGER_CAMERA)
    if stored not in (INTEGER_CAMERA, FLOAT_CAMERA):
        raise ValueError(f'Unsupported saved Camera engine {stored!r}')
    version = engine_version or stored
    wrapped = 'keyframes' in payload or 'enabled' in payload
    if wrapped and not payload.get('enabled', True):
        return TrailCameraMotion(version, [], {}, 1., floating=version == FLOAT_CAMERA)
    keyframes = payload.get('keyframes', {}) if wrapped else payload
    mode = payload.get('model', 'auto') if wrapped else 'auto'
    threshold = float(payload.get('threshold', 1.)) if wrapped else 1.
    if mode not in (*CAMERA_MODE_MIN_POINTS, 'auto') or not math.isfinite(threshold) or threshold < 0:
        raise ValueError('Invalid saved Camera model or threshold')
    observations = sorted((int(frame), slots) for frame, slots in keyframes.items())
    count = int(payload.get('anchor_count', max((len(slots) for _, slots in observations), default=1)))
    if not 1 <= count <= 8 or any(frame < 1 for frame, _ in observations):
        raise ValueError('Invalid saved Camera frame or anchor count')
    samples = [([], []) for _ in range(count)]
    for frame, slots in observations:
        for (frames, points), point in zip(samples, slots):
            if point is None:
                continue
            xy = np.asarray(point, dtype=float).reshape(2)
            if not np.isfinite(xy).all():
                raise ValueError(f'Invalid Camera anchor at frame {frame}')
            frames.append(frame)
            points.append(tuple(xy if version == FLOAT_CAMERA else np.rint(xy)))
    if not any(frames for frames, _ in samples) and payload:
        raise ValueError('Camera compensation is enabled without anchor evidence')
    review = normalize_camera_review(payload.get('review'))
    if review and review['policy'] in FRAME_REVIEW_POLICIES:
        review['empty_frames'] = [frame for frame, slots in observations if not any(p is not None for p in slots[:count])]
    if review is not None and version != FLOAT_CAMERA:
        raise ValueError('Camera review requires subpixel geometry')
    return TrailCameraMotion(version, samples, {}, threshold, mode, floating=version == FLOAT_CAMERA,
                             review=review, reference_frame=payload.get('geometry_reference_frame'))
