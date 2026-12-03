"""Summarize sample results without using trajectory rows as independent observations."""
import argparse
import json
from pathlib import Path

import pandas as pd

from analyze_samples import METRICS, PROJECT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path)
    args = parser.parse_args()
    run = args.run_dir
    if run is None:
        manifests = list((PROJECT / "output").glob("run_*/run_manifest.json"))
        if not manifests:
            parser.error("Run analysis first, or provide --run-dir.")
        run = max(manifests, key=lambda manifest: manifest.stat().st_mtime).parent
    manifest = json.loads((run / "run_manifest.json").read_text(encoding="utf-8"))
    samples = [run / sample["sample_id"] / "individual_summary.csv"
               for sample in manifest["extra"]["samples"] if not sample["error"]]
    if not samples:
        parser.error("This run has no successful samples.")
    tables = [pd.read_csv(path, dtype={"sample_id": str, "track_id": str}) for path in samples]
    output = run / "statistics"
    output.mkdir(exist_ok=True)
    observations = pd.concat(tables, ignore_index=True)
    observations.to_csv(output / "track_summaries.csv", index=False)
    # The demonstration gives each sample equal weight. Adapt this aggregation
    # when track IDs are fragments or multiple windows share one individual.
    sample_means = observations.groupby(["coordinate_unit", "sample_id"], sort=True)[list(METRICS)].mean()
    sample_means.to_csv(output / "sample_means.csv")
    summaries = []
    for unit, group in sample_means.groupby(level="coordinate_unit"):
        stats = group.agg(["count", "mean", "std", "median", "min", "max"]).T
        stats.index.name = "metric"
        summaries.append(stats.reset_index().assign(coordinate_unit=unit))
    if summaries:
        pd.concat(summaries, ignore_index=True).to_csv(output / "descriptive_summary.csv", index=False)
    print(output)


if __name__ == "__main__":
    main()
