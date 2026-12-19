"""Recognise Scale definitions tied to one immutable source picture.

A change to Camera changes the path *to* that picture, not its pixel-to-cm
mapping. Evidence assembled from several pictures still needs re-registration.
This predicate does not validate a Camera pose or manufacture missing evidence.
"""
from __future__ import annotations

import numpy as np


def fixed_source_scale_binding(calibration):
    """Return a conservative source-plane binding, or None when it is unknown.

Historical reviewed rulers without per-point observations are accepted only
when every ruler explicitly declares the same placement and reference frame.
Raw observations, when supplied, must all come from that frame and agree with
the original clicks. No input, saved fingerprint or calibration is mutated.
"""
    if not isinstance(calibration, dict):
        return None
    if (not calibration.get('geometry_engine_version')
            or calibration.get('space', 'source') != 'source'
            or calibration.get('input_to_scale_px') is not None):
        return None
    lines = calibration.get('lines') or []
    if not lines:
        return None
    reference = None
    all_observed = True
    for line in lines:
        if isinstance(line.get('reference_frame'), bool) or isinstance(line.get('placement_frame'), bool):
            return None
        try:
            frame = float(line.get('reference_frame'))
            points = np.asarray(line.get('raw_click_points', line['points']), dtype=float)
        except (TypeError, ValueError, KeyError):
            return None
        if (not np.isfinite(frame) or frame < 1 or frame != int(frame)
                or points.ndim != 2 or points.shape[1:] != (2,)
                or len(points) < 2 or not np.isfinite(points).all()):
            return None
        frame = int(frame)
        if reference is not None and frame != reference:
            return None
        reference = frame
        raw = line.get('raw_observations')
        if raw:
            if len(raw) != len(points):
                return None
            for original, observation in zip(points, raw):
                if not isinstance(observation, dict) or isinstance(observation.get('frame'), bool):
                    return None
                # A reprojection into this picture is not a click in this picture.
                if observation.get('derived') == 'reprojection':
                    return None
                try:
                    observed_frame = float(observation.get('frame'))
                    source = np.asarray(observation.get('source_px'), dtype=float)
                except (TypeError, ValueError):
                    return None
                if (observed_frame != frame or source.shape != (2,)
                        or not np.isfinite(source).all()
                        or not np.allclose(original, source, rtol=0., atol=1e-5)):
                    return None
        else:
            all_observed = False
            # Missing placement is not evidence of a same-picture calibration.
            if line.get('placement_frame') != frame:
                return None
    return dict(policy='fixed-source-picture-v1', reference_frame=reference,
                evidence='raw_source_observations' if all_observed else 'declared_source_placement')
