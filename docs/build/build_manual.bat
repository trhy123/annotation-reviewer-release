@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "MANUAL_OUTPUT=..\..\.."
set "PYTHONPYCACHEPREFIX=%MANUAL_OUTPUT%\.pycache"
if /i "%~1"=="--merge-only" (
    python -X pycache_prefix="%PYTHONPYCACHEPREFIX%" -X utf8 build_manual.py --md-dir "%MANUAL_OUTPUT%"
) else (
    python -X pycache_prefix="%PYTHONPYCACHEPREFIX%" -X utf8 build_manual.py --md-dir "%MANUAL_OUTPUT%" --pdf-dir "%MANUAL_OUTPUT%" %*
)
set "MANUAL_RESULT=%ERRORLEVEL%"
popd
exit /b %MANUAL_RESULT%
