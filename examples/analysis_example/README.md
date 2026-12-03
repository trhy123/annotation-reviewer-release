# Annotation Reviewer analysis example

This standalone project reads saved Annotation Reviewer files and demonstrates trajectory preprocessing, sample analysis and statistical summaries.

## Run the example

Use these commands from the example directory.

```bash
python -m pip install -r requirements.txt
python generate_demo.py
python analyze_samples.py
python aggregate_statistics.py
```

On Windows, `run_all.bat` runs the three scripts after setup. The generator writes a CSV with embedded metadata and a SQLite file under `inputs/`. Each analysis writes to a new `output/run_*/` directory. See [the analysis guide](ANALYSIS_GUIDE.md) for the expected results.

## Adapt the project

Copy this directory for a new project. Update `boutlist.csv` and `analysis_config.json` and adapt the analysis and statistics scripts for your study. Manifest paths resolve relative to `boutlist.csv`. Pass `--manifest`, `--config`, `--output` or `--workers` to `analyze_samples.py` to override its defaults. Use `--run-dir` with `aggregate_statistics.py` to select a specific analysis run.

For your own workflow, copy `utils/` and `requirements.txt`. The guide lists the modules and shows how to call them. `utils.readers` supports saved SQLite annotations and CSV with embedded or companion metadata. When time cannot be verified, the reader leaves it missing. Check the coordinate space, calibration and study design before applying the demonstration metrics to research data.

## Verify

Run `python -m pytest` from this directory. The tests cover reader compatibility, segmentation, short gap repair, timing, stationary drift, spatial boundaries, direction and worker limits.
