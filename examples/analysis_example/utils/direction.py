from __future__ import annotations
import numpy as np
from .preprocessing import assign_segments, point_values, segment_groups


def _step_sequences(df, columns):
    if "segment_id" not in df:
        df = assign_segments(df)
    for _, g in segment_groups(df):
        g = g.sort_values("frame", kind="stable")
        xy, t, valid = point_values(g, columns)
        connected = valid[:-1] & valid[1:] & (np.diff(t) > 0) & (np.diff(g["frame"].to_numpy(float)) == 1)
        edges = np.diff(np.r_[False, connected, False].astype(int))
        for start, end in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
            steps = np.diff(xy[start:end+1], axis=0)
            length = np.linalg.norm(steps, axis=1)
            moving = length > 1e-12
            yield steps[moving], length[moving]


def direction_persistence(df, *, lag_distance, columns=("x", "y")):
    """Compare tangent directions at each step midpoint and a fixed distance along the path."""
    if lag_distance <= 0:
        raise ValueError("lag_distance must be positive")
    total, n_pairs = 0., 0
    for steps, lengths in _step_sequences(df, columns):
        if not len(lengths):
            continue
        edges = np.cumsum(lengths)
        target = edges - lengths / 2 + lag_distance
        valid = target < edges[-1]
        j = np.searchsorted(edges, target[valid], side="right")
        unit = steps / lengths[:, None]
        total += float(np.einsum("ij,ij->i", unit[valid], unit[j]).clip(-1, 1).sum())
        n_pairs += int(valid.sum())
    return {"value": total / n_pairs if n_pairs else np.nan, "n_pairs": n_pairs, "lag_distance": lag_distance}


def path_curvature(df, *, columns=("x", "y")):
    """Absolute accumulated turn (radians) divided by valid path length in eligible sections."""
    total_angle, total_length = 0., 0.
    for steps, lengths in _step_sequences(df, columns):
        if len(steps) < 2:
            continue
        a, b = steps[:-1], steps[1:]
        cross = a[:, 0]*b[:, 1] - a[:, 1]*b[:, 0]
        dot = np.einsum("ij,ij->i", a, b)
        total_angle += float(np.abs(np.arctan2(cross, dot)).sum())
        total_length += float(lengths.sum())
    return {"value": total_angle / total_length if total_length > 0 else np.nan,
            "absolute_angle_rad": total_angle if total_length > 0 else np.nan, "path_length": total_length}
