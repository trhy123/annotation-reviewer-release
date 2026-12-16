"""Summarize sample results with equal weight per sample and compatible units."""
import argparse
import json
from pathlib import Path

import pandas as pd

from analyze_samples import METRICS, PROJECT, RULER_METRICS


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path)
    parser.add_argument("--allow-partial", action="store_true", help="Summarize successful samples and flag omissions.")
    args = parser.parse_args(argv)
    run = args.run_dir
    if run is None:
        manifests = list((PROJECT / "output").glob("run_*/run_manifest.json"))
        if not manifests:
            parser.error("Run analysis first, or provide --run-dir.")
        run = max(manifests, key=lambda manifest: manifest.stat().st_mtime).parent
    manifest = json.loads((run / "run_manifest.json").read_text(encoding="utf-8"))
    samples = manifest["extra"]["samples"]
    failed = [sample["sample_id"] for sample in samples if sample["error"]]
    if len(failed) == len(samples) or (failed and not args.allow_partial):
        parser.error(f"Incomplete run. Check run_manifest.json. Failed samples: {', '.join(failed) or '(no samples)'}.")

    tables = []
    for sample in samples:
        if sample["error"]:
            continue
        sample_id = sample["sample_id"]
        path = run / sample_id / "individual_summary.csv"
        table = pd.read_csv(path, dtype={"sample_id": str, "track_id": str})
        if not table.sample_id.eq(sample_id).all():
            raise ValueError(f"Sample IDs in {path} do not match the run manifest.")
        if "coordinate_dimension" not in table:
            table["coordinate_dimension"] = table.coordinate_unit.map(
                {"cm": "2d", "pixel": "pixel", "px": "pixel", "pixel_only": "pixel", "cm_along_ruler": "1d"})
        tables.append(table)

    output = run / ("statistics_partial" if failed else "statistics")
    output.mkdir(exist_ok=True)
    observations = pd.concat(tables, ignore_index=True)
    status = dict(partial=bool(failed), requested=len(samples), included=len(tables),
                  failures=[sample for sample in samples if sample["error"]])
    (output / "status.json").write_text(json.dumps(status, indent=2), encoding="utf-8")
    observations["partial"] = bool(failed)
    observations.to_csv(output / "track_summaries.csv", index=False)
    means, summaries = [], []
    keys = ["coordinate_dimension", "coordinate_unit"]
    for (dimension, unit), group in observations.groupby(keys, sort=True):
        # Keep each metric's sample and track denominators, even when its
        # measurements are missing. Units and geometry determine its schema.
        metrics = [metric for metric in (RULER_METRICS if dimension == "1d" else METRICS) if metric in group]
        by_sample = group.groupby("sample_id", sort=True)
        average = by_sample[metrics].mean()
        track_counts = by_sample[metrics].count().add_suffix("__n_tracks")
        means.append(average.join(track_counts).assign(tracks_total=by_sample.size(),
                     coordinate_dimension=dimension, coordinate_unit=unit).reset_index())
        stats = average.agg(["count", "mean", "std", "median", "min", "max"]).T
        stats.index.name = "metric"
        summaries.append(stats.reset_index().assign(samples_total=len(average),
                         samples_missing=len(average) - stats["count"].to_numpy(),
                         coordinate_dimension=dimension, coordinate_unit=unit))

    if means:
        pd.concat(means, ignore_index=True).assign(partial=bool(failed)).to_csv(output / "sample_means.csv", index=False)
        pd.concat(summaries, ignore_index=True).assign(partial=bool(failed)).to_csv(output / "descriptive_summary.csv", index=False)
    else:
        pd.DataFrame(columns=["sample_id", *keys, "tracks_total"]).to_csv(output / "sample_means.csv", index=False)
        pd.DataFrame(columns=["metric", "count", "mean", "std", "median", "min", "max",
                              "samples_total", "samples_missing", *keys]).to_csv(
                                  output / "descriptive_summary.csv", index=False)
    print(output)


if __name__ == "__main__":
    main()
