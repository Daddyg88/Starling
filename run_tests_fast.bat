@echo off
rem Quick check while you work: skips the slow test files. Run the full set before a push (python tools\run_tests.py).
cd /d "%~dp0"
python tools\run_tests.py fast
pause
