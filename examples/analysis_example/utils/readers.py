from __future__ import annotations
import json
import math
import re
import sqlite3
from contextlib import closing
from pathlib import Path
import numpy as np
import pandas as pd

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


def _metadata_sqlite(path: Path):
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
        selected = [c for c in columns if c not in INTERNAL_COLUMNS]
        order = "frame," if "frame" in selected else ""
        q = lambda s: '"' + str(s).replace('"', '""') + '"'
        df = pd.read_sql_query("SELECT " + ",".join(q(c) for c in selected) +
                               " FROM reviewed_detections ORDER BY " + order + '"_row_order"', con)
        for col in meta.get("json_columns", []):
            if col in df:
                df[col] = df[col].map(_json_load)
    return df, meta


def read_sqlite(path, *, assume_cfr=False, fps=None, frame_origin=None):
    """Read an Annotation Reviewer result DB using a read-only SQLite connection."""
    path = Path(path)
    df, meta = _metadata_sqlite(path)
    return normalize_rows(df, meta, source_format="annotation_reviewer_sqlite", source_path=path,
                          assume_cfr=assume_cfr, fps=fps, frame_origin=frame_origin)


def read_csv(path, metadata_path=None, *, assume_cfr=False, fps=None, frame_origin=None):
    """Read Reviewer CSV and optional <stem>.metadata.json sidecar."""
    path = Path(path)
    df = pd.read_csv(path, encoding="utf-8-sig", low_memory=False, dtype={"track_id": "string"})
    sidecar = Path(metadata_path) if metadata_path else path.with_suffix(".metadata.json")
    meta = {}
    if metadata_path is not None or sidecar.is_file():
        meta = json.loads(sidecar.read_text(encoding="utf-8-sig"))
        if not isinstance(meta, dict):
            raise ValueError("The CSV metadata sidecar must contain a JSON object.")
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
    if isinstance(meta.get("info_video"), dict) and isinstance(meta.get("info_points"), dict):
        meta.setdefault("frame_numbering", "decoded_order_1_based")
    return normalize_rows(df, meta, source_format="annotation_reviewer_csv", source_path=path,
                          assume_cfr=assume_cfr, fps=fps, frame_origin=frame_origin)


def normalize_rows(df, metadata, source_format, source_path, *, assume_cfr=False, fps=None, frame_origin=None):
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
    # Explicit physical coordinates, if present, are preserved as authoritative source values.
    physical = {"x_cm", "y_cm"} & set(out.columns)
    if len(physical) == 1:
        raise ValueError("Physical coordinates must provide both x_cm and y_cm.")
    out["x"] = pd.to_numeric(out["x_cm"], errors="coerce") if physical else out["x_raw"]
    out["y"] = pd.to_numeric(out["y_cm"], errors="coerce") if physical else out["y_raw"]
    video = metadata.get("info_video") or metadata.get("video_info") or {}
    if fps is None:
        fps = metadata.get("fps") or (video.get("fps") if isinstance(video, dict) else None)
    if frame_origin is None:
        frame_origin = metadata.get("frame_origin")
    if frame_origin is None and metadata.get("frame_numbering") == "decoded_order_1_based":
        frame_origin = 1
    rate = pd.to_numeric(fps, errors="coerce") if fps is not None else np.nan
    origin = pd.to_numeric(frame_origin, errors="coerce") if frame_origin is not None else np.nan
    if "time_s" in out:
        out["time_s"] = pd.to_numeric(out["time_s"], errors="coerce")
        time_basis = "time_s_column"
    elif "timestamp_s" in out:
        out["time_s"] = pd.to_numeric(out["timestamp_s"], errors="coerce")
        time_basis = "timestamp_s_column"
    elif (assume_cfr or metadata.get("constant_frame_rate") is True) and math.isfinite(rate) and rate > 0 and math.isfinite(origin):
        out["time_s"] = (out["frame"] - origin) / rate
        time_basis = f"frame/fps ({rate} fps; frame_origin={origin})"
    else:
        out["time_s"] = np.nan
        time_basis = "unconfirmed_frame_rate_or_origin"
    out["sample_id"] = str(metadata.get("sample_id", source_path.stem))
    out["source_format"] = source_format
    out["source_file"] = str(source_path)
    frame = out["frame"].to_numpy(float, na_value=np.nan)
    xy = out[["x", "y"]].to_numpy(float, na_value=np.nan)
    out["point_valid"] = (np.isfinite(frame) & (frame >= 1) & (frame == np.floor(frame))
                          & np.isfinite(xy).all(axis=1) & out["track_id"].notna())
    out["coordinate_unit"] = "cm" if physical else "pixel"
    out.attrs["metadata"] = metadata
    out.attrs["time_basis"] = time_basis
    out.attrs["calibration"] = metadata.get("scale_calibration", video.get("scale_calibration") if isinstance(video, dict) else None)
    out.attrs["camera_motion_applied"] = metadata.get("camera_motion_applied") is True
    return out.sort_values(["track_id", "frame"], kind="stable").reset_index(drop=True)


def load_trajectory(path, metadata_path=None, *, assume_cfr=False, fps=None, frame_origin=None):
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in {".sqlite", ".sqlite3", ".db"}:
        return read_sqlite(path, assume_cfr=assume_cfr, fps=fps, frame_origin=frame_origin)
    if suffix == ".csv":
        return read_csv(path, metadata_path, assume_cfr=assume_cfr, fps=fps, frame_origin=frame_origin)
    raise ValueError(f"Unsupported trajectory format: {suffix}")
