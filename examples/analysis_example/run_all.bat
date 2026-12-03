@echo off
setlocal
pushd "%~dp0" || exit /b 1
python generate_demo.py && python analyze_samples.py && python aggregate_statistics.py
set "DEMO_EXIT=%errorlevel%"
popd
exit /b %DEMO_EXIT%
