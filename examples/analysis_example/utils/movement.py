from __future__ import annotations
import numpy as np
import pandas as pd
from .preprocessing import assign_segments, point_values, segment_groups, track_keys


def calculate_kinematics(df, *, coordinate_columns=("x", "y")):
    """Store each usable interval's duration, distance and speed at its ending row."""
    out = df.copy() if "segment_id" in df else assign_segments(df)
    for column in ("step_dt_s", "step_distance", "speed", "acceleration"):
        out[column] = np.nan
    for _, g in segment_groups(out):
        g = g.sort_values("frame", kind="stable")
        xy, t, valid = point_values(g, coordinate_columns)
        dt = np.diff(t)
        spatial = valid[:-1] & valid[1:] & (np.diff(g["frame"].to_numpy(float)) == 1)
        timed = spatial & np.isfinite(dt) & (dt > 0)
        ds = np.linalg.norm(np.diff(xy, axis=0), axis=1)
        speed = np.divide(ds, dt, out=np.full_like(ds, np.nan), where=timed)
        out.loc[g.index[1:][spatial], "step_distance"] = ds[spatial]
        out.loc[g.index[1:][timed], ["step_dt_s", "speed"]] = np.column_stack((dt[timed], speed[timed]))
        acc_ok = timed[1:] & timed[:-1]
        out.loc[g.index[2:][acc_ok], "acceleration"] = np.diff(speed)[acc_ok] / (
            (dt[1:][acc_ok] + dt[:-1][acc_ok]) / 2)
    return out


def classify_stationary(df, *, radius, min_duration_s, columns=("x", "y"), max_unknown_gap_s=0.0,
                        exit_radius=None):
    """Classify dwell intervals around a fixed centre until the trajectory leaves it."""
    exit_radius = radius if exit_radius is None else exit_radius
    if not 0 < radius <= exit_radius or min_duration_s <= 0:
        raise ValueError("Use positive radius/duration and an exit radius >= the entry radius.")
    out = df.copy() if "segment_id" in df else assign_segments(df, max_gap_s=max_unknown_gap_s or 0.1)
    out["motion_state"] = "unknown"
    for _, g in segment_groups(out):
        g = g.sort_values("frame", kind="stable")
        xy, t, valid = point_values(g, columns)
        if (not valid.all() or not np.isfinite(t).all() or (np.diff(t) <= 0).any()
                or t[-1] - t[0] < min_duration_s - 1e-12):
            continue
        state = np.full(len(g), "movement", dtype=object)
        state[0] = "unknown"
        end_indices = np.searchsorted(t, t + min_duration_s - 1e-12)
        start = 0
        while start < len(t):
            end = int(end_indices[start])
            if end >= len(t):
                break
            window = xy[start:end+1]
            center = np.median(window, axis=0)
            if (np.linalg.norm(window - center, axis=1) > radius).any():
                start += 1
                continue
            while end + 1 < len(t) and np.linalg.norm(xy[end+1] - center) <= exit_radius:
                end += 1
            state[start+1:end+1] = "stationary"
            # The measured interval leaving this centre remains movement.
            start = end + 1
        out.loc[g.index, "motion_state"] = state
    return out


def summarize_bouts(df):
    """Summarize adjacent interval states and mark censored segment boundaries."""
    if "motion_state" not in df:
        raise ValueError("motion_state is required; call classify_stationary first")
    if "step_dt_s" not in df:
        df = calculate_kinematics(df)
    records = []
    keys = track_keys(df)
    time_column = 'analysis_time_s' if 'analysis_time_s' in df else 'time_s'
    for _, g in segment_groups(df):
        g = g.sort_values("frame", kind="stable")
        state = g["motion_state"]
        valid = g["step_dt_s"].notna()
        new_run = state.ne(state.shift()) | ~valid.shift(fill_value=False)
        for _, part in g.loc[valid].groupby(new_run.cumsum(), sort=False):
            head = part.iloc[0]
            records.append({
                **{key: head[key] for key in keys},
                "segment_id": head["segment_id"],
                "state": head["motion_state"],
                "start_time_s": float(head[time_column] - head["step_dt_s"]),
                "end_time_s": float(part[time_column].iloc[-1]),
                "duration_s": float(part["step_dt_s"].sum()),
                "distance": float(part["step_distance"].sum(min_count=1)),
                "left_censored": part.index[0] == g.index[1],
                "right_censored": part.index[-1] == g.index[-1],
            })
    return pd.DataFrame(records, columns=[*keys, "segment_id", "state", "start_time_s", "end_time_s",
                                         "duration_s", "distance", "left_censored", "right_censored"])
