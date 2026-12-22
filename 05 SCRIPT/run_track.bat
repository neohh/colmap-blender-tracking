@echo off
setlocal
cd /d "%~dp0.."
if defined TRACK_PYTHON (set "PY=%TRACK_PYTHON%") else (set "PY=python")
"%PY%" -X utf8 "%~dp0track_video.py" %*
if errorlevel 1 (
  echo.
  echo PIPELINE FAILED - see 04 SCENES\^<scene^>\pipeline.log
  pause
)
