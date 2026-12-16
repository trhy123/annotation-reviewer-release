# Using the analysis example in your project

[Quick start](README.md) · [中文](ANALYSIS_GUIDE_zh.md)

Follow the quick start to generate the fixtures. Chapter 16 of the Reviewer manual covers metric definitions, assumptions and statistical design. This guide covers integration with your own scripts.

## Read one sample

Python 3.11 or later, with `python -m pip install -r requirements.txt` in the example directory, is sufficient. Run this snippet from that directory.

```python
from pathlib import Path
from utils import load_trajectory
from utils.backend import backend_provenance

rows = load_trajectory(Path("inputs/demo_geometry.sqlite"))
print(backend_provenance()["sha256"])
print(rows.attrs["time_available"], rows.attrs["time_verified"])
print(rows[["frame", "track_id", "analysis_time_s"]].head())
```

- `utils/readers.py` reads SQLite, plain CSV or registered CSV with its matching metadata JSON. Use `load_trajectory(csv_path, metadata_path)` for the pair. Keep files from one save together. The reader applies saved Camera, Scale, Origin and reference points without fitting. Routine analysis needs no video.
- Inspect the coordinate contract before choosing columns and thresholds. Keep px, planar cm and distances along one ruler separate. Preserve quality flags and measurement-domain exclusions through filtering. The `demo_geometry.py` checks compare admissible points, distances, elapsed time and areas with independently specified values.
- Use `analysis_time_s` when `time_available` is true. `time_verified` records the supporting evidence. A positive saved FPS can supply original-speed timing by assumption. PTS describe playback and a saved experiment-time mapping accounts for speed changes. Without a usable clock keep spatial and frame-based results.

## Analyze a batch

Each row in `boutlist.csv` names a unique sample and an annotation path relative to the list. Use the optional metadata column for paired CSV. Frame limits are inclusive. Set per-file `confirmed_fps`, `frame_origin`, `time_evidence` and `fps_override_reason` only when applicable. Check the sample manifest for the actual clock and overrides.

```bash
python analyze_samples.py --manifest boutlist.csv --config analysis_config.json --workers 2
python aggregate_statistics.py
```

Use `--workers 1` for diagnosis. To summarize a particular run, pass `--run-dir` with its printed path. Inspect `statistics/status.json` for the requested and included samples. For an incomplete run use `--allow-partial` to explicitly summarize successes and report omissions. Compare `track_summaries.csv`, `sample_means.csv` and `descriptive_summary.csv` before selecting an independent unit for inference.

## Maintain a copy

Keep your entry points, configuration and study-specific metrics outside `utils/`. Copy that directory as a unit along with the dependency list. On update, replace the entire directory, install any changed requirements and rerun the synthetic checks. `utils/_release.json` records the API and module hashes. Record the returned fingerprint with each run. The standalone wheel is optional and is for clients importing `ar_analysis_geometry` directly.
