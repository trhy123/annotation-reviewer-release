from __future__ import annotations
import math
import numpy as np
import pandas as pd
from .preprocessing import assign_segments, point_values, segment_groups, track_keys


def _circle_fraction(offset, change, radius):
    """Fraction of each line segment strictly inside the circle."""
    if math.isinf(radius):
        return np.ones(len(offset))
    a = np.einsum("ij,ij->i", change, change)
    b = np.einsum("ij,ij->i", offset, change)
    c = np.einsum("ij,ij->i", offset, offset) - radius**2
    delta = b*b - a*c
    variable = (a > 0) & (delta > 0)
    fraction = ((a == 0) & (c < 0)).astype(float)
    root = np.sqrt(delta[variable])
    lo = np.clip((-b[variable] - root) / a[variable], 0, 1)
    hi = np.clip((-b[variable] + root) / a[variable], 0, 1)
    fraction[variable] = hi - lo
    return fraction


def zone_occupancy(df, *, center, zones, columns=("x", "y")):
    """Allocate valid intervals to named radial zones with linear boundary crossings."""
    if any(not 0 <= inner < outer for inner, outer in zones.values()):
        raise ValueError("Each zone needs 0 <= inner < outer.")
    if "segment_id" not in df:
        df = assign_segments(df)
    keys = track_keys(df)
    totals = {tuple(key) if isinstance(key, tuple) else (key,): [0., dict.fromkeys(zones, 0.)]
              for key, _ in df.groupby(keys, sort=False)}
    for group, g in segment_groups(df):
        g = g.sort_values("frame", kind="stable")
        xy, t, valid = point_values(g, columns)
        dt = np.diff(t)
        ok = valid[:-1] & valid[1:] & (dt > 0) & (np.diff(g["frame"].to_numpy(float)) == 1)
        state = totals[group[:-1]]
        state[0] += float(dt[ok].sum())
        offset = xy[:-1][ok] - np.asarray(center, dtype=float)
        change = np.diff(xy, axis=0)[ok]
        for name, (inner, outer) in zones.items():
            fraction = _circle_fraction(offset, change, outer) - _circle_fraction(offset, change, inner)
            state[1][name] += float(np.dot(dt[ok], np.clip(fraction, 0, 1)))
    rows = []
    for group, (elapsed, durations) in totals.items():
        for name, duration in durations.items():
            rows.append({**dict(zip(keys, group)), "zone": name,
                         "duration_s": duration if elapsed > 0 else np.nan,
                         "valid_time_s": elapsed,
                         "occupancy": duration / elapsed if elapsed > 0 else np.nan})
    return pd.DataFrame(rows, columns=[*keys, "zone", "duration_s", "valid_time_s", "occupancy"])


def grid_coverage(df, *, bounds, cell_size, columns=("x", "y")):
    """Count point-visited cells and clip edge cell areas to the rectangle."""
    xmin, ymin, xmax, ymax = map(float, bounds)
    if not math.isfinite(cell_size) or cell_size <= 0 or not (xmin < xmax and ymin < ymax):
        raise ValueError("Use a positive cell size and nonempty bounds.")
    xy = df[list(columns)].to_numpy(float, na_value=np.nan)
    limit = np.array([xmax - xmin, ymax - ymin])
    valid = np.isfinite(xy).all(axis=1) & (xy >= [xmin, ymin]).all(axis=1) & (xy <= [xmax, ymax]).all(axis=1)
    if "point_valid" in df:
        valid &= df["point_valid"].fillna(False).to_numpy(bool)
    cells = np.floor((xy[valid] - [xmin, ymin]) / cell_size).astype(int)
    cells = np.minimum(cells, np.ceil(limit / cell_size).astype(int) - 1)
    unique = np.unique(cells, axis=0)
    sides = np.clip(limit - unique * cell_size, 0, cell_size)
    area = float(np.prod(sides, axis=1).sum())
    return {"visited_cells": len(unique), "nominal_visited_area": float(len(unique) * cell_size**2),
            "visited_area": area, "coverage": area / float(np.prod(limit)) if len(unique) else np.nan,
            "cell_size": cell_size, "visited_cell_indices": unique.tolist()}
