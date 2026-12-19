# Annotation Reviewer analysis example

[中文快速入门](README_zh.md)

Analyze saved SQLite annotations, plain CSV or registered CSV with its matching sidecar. The included data generator uses only synthetic coordinates and clocks.

## Install and verify

Extract `AnnotationReviewer-analysis-example.zip` from the matching Reviewer release, or open this directory from that public release tag. Keep the full directory, including `utils/`, together. Use a fresh directory for this release's synthetic inputs. Run the commands with Python 3.11 or newer in your preferred virtual environment.

```bash
python -m pip install -r requirements.txt
python generate_demo.py
python demo_geometry.py
python analyze_samples.py --workers 1
python aggregate_statistics.py
python analyze_samples.py --workers 2
python aggregate_statistics.py
python -m pytest -q
```

The example imports geometry, time and reader modules from `utils/` after installing the requirements. For a separate client that imports `ar_analysis_geometry` directly, install the matching optional wheel with `python -m pip install "path/to/downloaded-file.whl"` in that environment.

## Inspect the synthetic results

| Case | Expected result |
| --- | --- |
| `demo_pause` | A stationary interval followed by motion, in pixels with a verified synthetic time column. |
| `demo_gap` | One reconstructed position at frame 5. Frames 9–11 stay disconnected. Path 28 px over 0.7 s, mean speed 40 px/s. |
| `demo_geometry` | Saved affine Scale and Similarity Camera recover 11 cm over 0.20 s from three admitted steps, mean speed 55 cm/s. Two of eight source rows are excluded from analysis. Origin, beacon, VFR PTS and the 384/168 cm² visible/measured areas have independent expectations. Compare SQLite with `python demo_geometry.py --input inputs/demo_geometry.csv`. |
| `demo_ruler` | 3 cm along the ruler, one reversal, empty duration and speed. |

The clock in `demo_geometry_truth.json` defines picture starts and the terminal edge, including a nominal 50 FPS header as a control. Inspect `time_verified`, `coordinate_contract`, `geometry_backend`, `geometry_admission` and the row and interval counts in each sample manifest. The geometry test disables all fit constructors after generating the saved inputs.

Each analysis prints its new `output/run_*/` path. Pass that path with `--run-dir` to summarize a particular run. A failed sample returns a nonzero exit code and appears in `run_manifest.json`; correct it and rerun the intended manifest. The statistics entry point rejects incomplete runs. Windows users can run `run_all.bat` after setup; `run_analysis.bat` and `run_statistics.bat` accept the corresponding script arguments.

## Adapt the project

Supply one row per sample in `boutlist.csv`. Paths resolve against the manifest's directory, even when launching the scripts from another folder. Use `--manifest`, `--config`, `--output` and `--workers` to select a run. Set coordinate-dependent thresholds in `by_unit`. Each sample gets a separate output directory and read-only SQLite connection. Limit workers using peak memory and available cores. The default keeps a core free where possible. An explicit `--workers` can use all available cores within the memory budget.

Copy the entire `utils/` directory and install the dependencies in `requirements.txt`. Keep study-specific analysis and statistics outside this directory. Replace it as a unit on update, check for changed dependencies and record the module fingerprint for each run. See [the integration guide](ANALYSIS_GUIDE.md).

## Licence

Original project code is licensed under the [GNU AGPL version 3 only](LICENSE)
(`AGPL-3.0-only`). Original written documentation is licensed under
[CC BY 4.0](LICENSES/CC-BY-4.0.txt). Third-party components and research
materials retain their own terms. See [third-party notices](THIRD_PARTY_NOTICES.md).
