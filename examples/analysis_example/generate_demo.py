"""Generate independent, synthetic examples in SQLite and CSV."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

import pandas as pd

from utils.readers import AR_APPLICATION_ID, AR_SCHEMA_VERSION


def generate(directory):
    directory.mkdir(parents=True, exist_ok=True)
    video = dict(fps=10, total_frames=12, width=120, height=90)
    metadata = dict(format="annotation-reviewer", has_reviewed=True,
                    frame_numbering="decoded_order_1_based", coordinate_format="xywh_center_pixels",
                    constant_frame_rate=True, info_video=video)
    frames = list(range(1, 13))
    columns = ["frame", "track_id", "class", "x", "y", "w", "h", "source", "detected", "confidence"]
    first = pd.DataFrame([(f, 1, "animal", x, 45., 6., 5., "manual_edit", 1, None)
                          for f, x in zip(frames, (20., 20., 20., 20., 20., 20., 25., 30., 35., 40., 45., 50.))],
                         columns=columns)
    path = directory / "demo_pause.csv"
    if not path.exists():
        first["track_id"] = first["track_id"].astype(float)
        first.loc[0, "info_video"] = json.dumps(video)
        first.loc[0, "info_points"] = json.dumps({"analysis_start_frame": 1, "analysis_end_frame": 12})
        first.to_csv(path, index=False, encoding="utf-8-sig")

    path = directory / "demo_gap.sqlite"
    if not path.exists():
        rows = [(str(f), "", f, f, 1, "animal", 10. + 4*f, 52., 6., 5., "manual_edit", 1, None)
                for f in frames if f not in (5, 9, 10, 11)]
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(f"PRAGMA application_id={AR_APPLICATION_ID}")
            db.execute(f"PRAGMA user_version={AR_SCHEMA_VERSION}")
            db.executescript("""
                CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE reviewed_detections(
                    _review_uid TEXT PRIMARY KEY, _row_hash TEXT NOT NULL, _row_order INTEGER NOT NULL,
                    frame INTEGER, track_id INTEGER, class TEXT, x REAL, y REAL, w REAL, h REAL,
                    source TEXT, detected INTEGER, confidence REAL);
                CREATE TABLE history(position INTEGER PRIMARY KEY, entry_json TEXT NOT NULL);
                CREATE TABLE events(position INTEGER PRIMARY KEY, event_json TEXT NOT NULL);
            """)
            db.executemany("INSERT INTO metadata VALUES (?,?)",
                           [(key, json.dumps(value)) for key, value in dict(metadata, columns=columns).items()])
            db.executemany("INSERT INTO reviewed_detections VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent / "inputs")
    generate(parser.parse_args().output)
