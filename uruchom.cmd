@echo off
rem Use the Windows short path: legacy MediaPipe cannot load models from Unicode paths.
"%~sdp0python\.venv\Scripts\python.exe" "%~dp0python\gesture_tracker.py" %*
if errorlevel 1 pause
