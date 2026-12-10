"""Generate independent, synthetic examples in SQLite and CSV."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

import pandas as pd

from demo_geometry import geometry_fixture, ruler_fixture
from utils.backend import backend_module
from utils.readers import AR_APPLICATION_ID, AR_SCHEMA_VERSION


def write_json(path, document):
    if not path.exists():
        path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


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


def generate(directory):
    directory.mkdir(parents=True, exist_ok=True)
    video = dict(fps=10, total_frames=12, width=120, height=90)
    base = dict(format="annotation-reviewer", has_reviewed=True, frame_numbering="decoded_order_1_based",
                coordinate_format="xywh_center_pixels")
    time_evidence = "Synthetic picture starts specified at exactly 0.10 s intervals."
    metadata = dict(base, info_video=video, time_evidence=time_evidence)
    frames = list(range(1, 13))

    def pixel_rows(selected_frames, x, y):
        return pd.DataFrame(dict(frame=selected_frames, track_id=1, x=x, y=y, w=6., h=5., time_s=[
            (frame - 1) / 10 for frame in selected_frames], source="manual_edit", detected=1)).assign(
                **{"class": "animal"})

    path = directory / "demo_pause.csv"
    if not path.exists():
        x = [20.] * 6 + [25., 30., 35., 40., 45., 50.]
        pixel_rows(frames, x, 45.).to_csv(path, index=False)
    write_json(path.with_suffix(".metadata.json"), metadata)

    observed_frames = [frame for frame in frames if frame not in (5, 9, 10, 11)]
    gap = pixel_rows(observed_frames, [10. + 4 * frame for frame in observed_frames], 52.)
    write_sqlite(directory / "demo_gap.sqlite", gap, metadata)

    rows, geometry, truth = geometry_fixture()
    geometry = dict(base, **geometry)
    write_sqlite(directory / "demo_geometry.sqlite", rows, geometry)
    registered = directory / "demo_geometry.csv"
    if not registered.exists():
        mapper = backend_module("core.annotation_geometry")
        columns, contract = mapper.registered_annotation_rows(rows, geometry)
        rows.assign(**columns).to_csv(registered, index=False)
        write_json(registered.with_suffix(".metadata.json"), dict(geometry, metric_coordinate_contract=contract,
                   csv_sha256=hashlib.sha256(registered.read_bytes()).hexdigest()))
    write_json(directory / "demo_geometry_truth.json", truth)

    ruler, model = ruler_fixture()
    write_sqlite(directory / "demo_ruler.sqlite", ruler, dict(base, **model))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent / "inputs")
    generate(parser.parse_args().output)
