@echo off
setlocal
pushd "%~dp0" || exit /b 1
python analyze_samples.py %*
set "ANALYSIS_EXIT=%errorlevel%"
popd
exit /b %ANALYSIS_EXIT%
