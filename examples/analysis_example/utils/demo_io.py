"""Write synthetic fixtures without overwriting an existing sample."""
from contextlib import closing
import json
import sqlite3

from .readers import AR_APPLICATION_ID, AR_SCHEMA_VERSION


def write_sqlite(path, rows, metadata):
    if path.exists():
        return
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(f"PRAGMA application_id={AR_APPLICATION_ID}")
        db.execute(f"PRAGMA user_version={AR_SCHEMA_VERSION}")
        db.executescript("""
            CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE reviewed_detections(
                _review_uid TEXT PRIMARY KEY, _row_hash TEXT NOT NULL DEFAULT '', _row_order INTEGER NOT NULL,
                frame INTEGER, track_id INTEGER, x REAL, y REAL, w REAL, h REAL, class TEXT,
                source TEXT, detected INTEGER, confidence REAL, time_s REAL, analysis_keep INTEGER);
            CREATE TABLE history(position INTEGER PRIMARY KEY, entry_json TEXT NOT NULL);
            CREATE TABLE events(position INTEGER PRIMARY KEY, event_json TEXT NOT NULL);
        """)
        db.executemany("INSERT INTO metadata VALUES (?,?)",
                       [(key, json.dumps(value)) for key, value in dict(metadata, columns=list(rows)).items()])
        columns = ", ".join(f'"{column}"' for column in rows)
        placeholders = ", ".join("?" for _ in range(len(rows.columns) + 2))
        db.executemany(f"INSERT INTO reviewed_detections (_review_uid, _row_order, {columns}) VALUES ({placeholders})",
                       ((str(index), index, *row) for index, row in enumerate(rows.itertuples(index=False, name=None))))
