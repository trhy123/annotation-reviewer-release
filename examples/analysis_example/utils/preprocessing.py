from __future__ import annotations
import numpy as np
import pandas as pd

from .backend import backend_module


def track_keys(df):
    return [key for key in ("sample_id", "track_id") if key in df]


def _flag(series):
    return series.astype(str).str.strip().str.lower().isin(("true", "1", "1.0", "yes"))


def hard_break_mask(df):
    """Rows that cannot enter a trajectory or be filled by interpolation."""
    blocked = pd.Series(False, index=df.index)
    if "analysis_keep" in df:
        blocked |= ~backend_module("core.annotation_geometry").analysis_keep_mask(df)
    if "analysis_duplicate_flag" in df:
        blocked |= _flag(df.analysis_duplicate_flag)
    if "metric_status" in df:
        accepted = df.metric_status.isin(("valid", "valid_1d", "valid_pixel"))
        if "point_valid" in df:
            accepted |= df.metric_status.eq("extrapolated") & df.point_valid.fillna(False).astype(bool)
        blocked |= ~accepted
    if "camera_frame_status" in df:
        blocked |= df.camera_frame_status.isin(("unregistered", "camera_unregistered",
                                                "missing_saved_camera_solution", "invalid_saved_camera_solution"))
    if "track_id" in df:
        blocked |= df.track_id.isna()
    return blocked


def link_breaks(df):
    """Return explicit boundary flags on the incoming link of each sorted row."""
    blocked = pd.Series(False, index=df.index)
    if "repair_no_link_before" in df:
        blocked |= _flag(df.repair_no_link_before)
    if "repair_no_link_after" in df:
        blocked |= _flag(df.repair_no_link_after).shift(fill_value=False)
    for column in ("repair_segment_id", "class"):
        if column in df:
            value = df[column].astype("string")
            if column == "repair_segment_id":
                value = value.fillna("")
            blocked |= value.ne(value.shift()).fillna(False)
    return blocked


def point_values(df, columns=("x", "y")):
    xy = df[list(columns)].to_numpy(float, na_value=np.nan)
    time = df.get("analysis_time_s", df.get("time_s", pd.Series(np.nan, index=df.index)))
    t = time.to_numpy(float, na_value=np.nan)
    valid = np.isfinite(xy).all(axis=1) & ~hard_break_mask(df).to_numpy()
    if "point_valid" in df:
        valid &= df["point_valid"].fillna(False).to_numpy(bool)
    if "frame" in df:
        frame = df["frame"].to_numpy(float, na_value=np.nan)
        valid &= np.isfinite(frame) & (frame == np.floor(frame))
        valid &= ~df["frame"].duplicated(keep=False).to_numpy()
    return xy, t, valid


def flag_outliers(df, *, max_speed=None, mad_multiplier=8.0, columns=("x", "y"), max_gap_s=0.1):
    """Flag suspicious steps and short out-and-back excursions for review."""
    out = df.copy()
    out["qc_outlier"] = False
    out["qc_outlier_reason"] = ""
    for _, g in out.groupby(track_keys(out), sort=False):
        g = g.sort_values("frame", kind="stable")
        xy, t, valid = point_values(g, columns)
        dt = np.diff(t)
        usable = valid[:-1] & valid[1:] & (dt > 0) & (dt <= max_gap_s + 1e-12)
        usable &= np.diff(g["frame"].to_numpy(float, na_value=np.nan)) == 1
        usable &= ~link_breaks(g).to_numpy()[1:]
        distance = np.linalg.norm(np.diff(xy, axis=0), axis=1)
        speed = np.divide(distance, dt, out=np.full_like(distance, np.nan), where=usable)
        finite = speed[np.isfinite(speed)]
        if not finite.size:
            continue
        median = np.median(finite)
        mad = 1.4826 * np.median(np.abs(finite - median))
        threshold = max_speed if max_speed is not None else median + mad_multiplier * max(mad, 1e-12)
        bad = speed > threshold
        isolated = np.zeros(len(g), dtype=bool)
        explained = np.zeros(len(speed), dtype=bool)
        for first in np.flatnonzero(bad):
            if explained[first]:
                continue
            for last in (first + 1, first + 2):
                if last >= len(speed) or not bad[last] or not usable[first:last+1].all():
                    continue
                bridge = np.linalg.norm(xy[last+1] - xy[first]) / (t[last+1] - t[first])
                if bridge <= threshold:
                    isolated[first+1:last+1] = True
                    explained[first:last+1] = True
                    break
        suspicious = np.flatnonzero(bad & ~explained)
        out.loc[g.index[np.unique(np.r_[suspicious, suspicious+1])], "qc_outlier_reason"] = "high_step_speed"
        out.loc[g.index[isolated], "qc_outlier_reason"] = "isolated_excursion"
    out["qc_outlier"] = out["qc_outlier_reason"].ne("")
    return out


def interpolate_short_gaps(df, *, max_gap_s=0.1, max_gap_frames=2, max_speed=None):
    """Repair bounded internal gaps and mark positions and any estimated times."""
    if max_gap_s <= 0 or (max_gap_frames is not None and max_gap_frames < 1):
        raise ValueError("Gap limits must be positive.")
    out = df.copy().reset_index(drop=True)
    if 'metric_contract_id' in out:
        return out  # missing registered rows lack a verified per-row geometry record
    out["point_source"] = out.get("point_source", pd.Series("observed", index=out.index)).fillna("observed")
    if "time_imputed" not in out:
        out["time_imputed"] = False
    if "point_valid" not in out:
        out["point_valid"] = np.isfinite(out[["x", "y"]].to_numpy(float, na_value=np.nan)).all(axis=1)
    synthesized = []
    carried = ("sample_id", "track_id", "class", "coordinate_unit", "coordinate_dimension",
               "source_file", "source_format", "repair_segment_id")
    for _, g in out.groupby(track_keys(out), sort=False):
        g = g.sort_values("frame", kind="stable")
        xy, t, valid = point_values(g)
        frames = g["frame"].to_numpy(float, na_value=np.nan)
        ids = g.index.to_numpy()
        blocked = hard_break_mask(g).to_numpy(copy=True)
        blocked |= g.frame.duplicated(keep=False).to_numpy()
        approved_excursion = g.get("qc_outlier_reason", pd.Series("", index=g.index)).eq("isolated_excursion")
        blocked |= ~valid & np.isfinite(xy).all(axis=1) & ~approved_excursion.to_numpy()
        cuts = link_breaks(g).to_numpy()
        endpoints = np.flatnonzero(valid & np.isfinite(t))
        for left, right in zip(endpoints[:-1], endpoints[1:]):
            gap = int(frames[right] - frames[left]) - 1
            elapsed = t[right] - t[left]
            if not 0 < elapsed <= max_gap_s + 1e-12 or gap < 1:
                continue
            if max_gap_frames is not None and gap > max_gap_frames:
                continue
            if blocked[left:right+1].any() or cuts[left+1:right+1].any():
                continue
            if max_speed is not None and np.linalg.norm(xy[right] - xy[left]) / elapsed > max_speed:
                continue
            observed = frames[left:right+1]
            observed_times = t[left:right+1]
            if (not np.isfinite(observed).all() or np.any(observed != np.floor(observed))
                    or np.any(np.diff(observed) <= 0)
                    or np.any(np.diff(observed_times[np.isfinite(observed_times)]) <= 0)):
                continue
            timed = np.isfinite(observed_times)
            known_rows = {int(frames[i]): i for i in range(left+1, right)}
            for frame in range(int(frames[left])+1, int(frames[right])):
                time_value = float(np.interp(frame, observed[timed], observed_times[timed]))
                x, y = xy[left] + (time_value - t[left]) / elapsed * (xy[right] - xy[left])
                index = known_rows.get(frame)
                values = dict(x=x, y=y, time_s=time_value, point_source="interpolated", point_valid=True,
                              time_imputed=index is None or not np.isfinite(t[index]))
                if 'analysis_time_s' in out:
                    values['analysis_time_s'] = time_value
                if index is None:
                    seed = {key: g.iloc[left][key] for key in carried if key in g}
                    synthesized.append(dict(seed, **values, frame=frame, x_raw=np.nan, y_raw=np.nan))
                else:
                    for key, value in values.items():
                        out.at[ids[index], key] = value
    if synthesized:
        out = pd.concat([out, pd.DataFrame(synthesized)], ignore_index=True)
    if "qc_outlier" in out:
        out["qc_outlier"] = out["qc_outlier"].eq(True)
        out["qc_outlier_reason"] = out["qc_outlier_reason"].fillna("")
    out.attrs.update(df.attrs)
    return out.sort_values([*track_keys(out), "frame"], kind="stable").reset_index(drop=True)


def assign_segments(df, *, max_gap_s=0.1):
    """Start a new segment after a missing frame, invalid point or time discontinuity."""
    out = df.copy()
    out["segment_id"] = -1
    next_id = 0
    for _, g in out.groupby(track_keys(out), sort=False):
        g = g.sort_values("frame", kind="stable")
        _, t, valid = point_values(g)
        dt = np.diff(t)
        df_frame = np.diff(g["frame"].to_numpy(float, na_value=np.nan))
        separated = ~valid[:-1] | (df_frame != 1) | link_breaks(g).to_numpy()[1:]
        if g.attrs.get("time_available", np.isfinite(t).any()):
            separated |= ~np.isfinite(dt) | (dt <= 0) | (dt > max_gap_s + 1e-12)
        cut = np.r_[True, separated] & valid
        ids = np.cumsum(cut) - 1 + next_id
        out.loc[g.index[valid], "segment_id"] = ids[valid]
        next_id += int(cut.sum())
    return out


def segment_groups(df):
    return df[df.segment_id >= 0].groupby([*track_keys(df), "segment_id"], sort=False)


def smooth_tracks(df, *, method="gaussian", sigma_s=0.08, window_points=5, columns=("x", "y")):
    """Smooth within segments, using time weights for irregularly sampled Gaussian smoothing."""
    from scipy.ndimage import gaussian_filter1d
    if method not in ("gaussian", "moving_average"):
        raise ValueError("method must be gaussian or moving_average")
    if method == "gaussian" and sigma_s <= 0:
        raise ValueError("sigma_s must be positive")
    out = df.copy() if "segment_id" in df else assign_segments(df)
    out["x_smooth"], out["y_smooth"] = out[columns[0]], out[columns[1]]
    for _, g in segment_groups(out):
        g = g.sort_values("frame", kind="stable")
        xy, t, valid = point_values(g, columns)
        if len(t) < 2 or not valid.all():
            continue
        if method == "moving_average":
            smoothed = pd.DataFrame(xy).rolling(max(1, int(window_points)), center=True, min_periods=1).mean().to_numpy()
        else:
            dt = np.diff(t)
            if (~np.isfinite(dt) | (dt <= 0)).any():
                continue
            if np.allclose(dt, dt[0], rtol=.01, atol=1e-9):
                smoothed = gaussian_filter1d(xy, sigma_s / dt[0], mode="nearest", axis=0)
            else:
                smoothed = np.empty_like(xy)
                starts = np.searchsorted(t, t - 4 * sigma_s)
                stops = np.searchsorted(t, t + 4 * sigma_s, side="right")
                for i, (left, right) in enumerate(zip(starts, stops)):
                    weights = np.exp(-0.5 * ((t[left:right] - t[i]) / sigma_s) ** 2)
                    smoothed[i] = np.average(xy[left:right], weights=weights, axis=0)
        out.loc[g.index, ["x_smooth", "y_smooth"]] = smoothed
    out["smoothing_method"] = method
    return out
