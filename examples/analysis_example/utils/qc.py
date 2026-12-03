from __future__ import annotations
import numpy as np
import pandas as pd
from .preprocessing import track_keys


def quality_report(df):
    report = {"rows": int(len(df)), "tracks": int(df.track_id.nunique()) if "track_id" in df else 0,
              "duplicate_track_frame": 0, "nonfinite_xy": 0, "nonmonotonic_time_pairs": 0,
              "invalid_points": int((~df.point_valid.fillna(False).astype(bool)).sum()) if "point_valid" in df else 0,
              "missing_times": int((~np.isfinite(df.time_s.to_numpy(float, na_value=np.nan))).sum()) if "time_s" in df else 0,
              "outlier_points": int(df.qc_outlier.sum()) if "qc_outlier" in df else 0,
              "interpolated_points": int(df.point_source.eq("interpolated").sum()) if "point_source" in df else 0}
    if {"track_id", "frame"}.issubset(df.columns):
        report["duplicate_track_frame"] = int(df.duplicated([*track_keys(df), "frame"], keep=False).sum())
    if {"x", "y"}.issubset(df.columns):
        xy = df[["x", "y"]].apply(pd.to_numeric, errors="coerce").to_numpy(float)
        report["nonfinite_xy"] = int((~np.isfinite(xy).all(axis=1)).sum())
    if {"track_id", "time_s"}.issubset(df.columns):
        for _, g in df.groupby(track_keys(df), sort=False):
            if "frame" in g:
                g = g.sort_values("frame", kind="stable")
            t = pd.to_numeric(g.time_s, errors="coerce").to_numpy(float)
            report["nonmonotonic_time_pairs"] += int(np.sum(np.diff(t[np.isfinite(t)]) <= 0))
    return report
