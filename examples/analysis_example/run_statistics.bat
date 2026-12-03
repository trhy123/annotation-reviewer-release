@echo off
setlocal
pushd "%~dp0" || exit /b 1
python aggregate_statistics.py %*
set "STATISTICS_EXIT=%errorlevel%"
popd
exit /b %STATISTICS_EXIT%
