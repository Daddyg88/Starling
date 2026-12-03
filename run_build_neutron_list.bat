@echo off
rem Makes Starling's neutron star list again, this time WITH "nearest scoopable star in the system" for every neutron star, so she can plan
rem fuel stops that cost no extra jump. It streams Spansh's galaxy file through (about 80 GB, never saved) and takes HOURS: leave the PC on and
rem let it run overnight. Safe: it builds a NEW file and only swaps it in when it has finished; your old list is kept as neutron_stars.csv.gz.old.
rem You can also drag a galaxy.json.gz you already have onto this file to use it instead of downloading.
cd /d "%~dp0"
set "PY="
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if not defined PY if exist "..\.venv\Scripts\python.exe" set "PY=..\.venv\Scripts\python.exe"
if not defined PY (
  echo I could not find Starling's Python ^(the .venv folder^).
  echo Looked in: %CD%\.venv  and  %CD%\..\.venv
  echo Take a photo of this window and show Ben.
  pause
  exit /b 1
)
set "SRC=%~1"
if not defined SRC set "SRC=https://downloads.spansh.co.uk/galaxy.json.gz"
echo Using Starling's Python: %PY%
echo Reading from: %SRC%
echo.
echo Close Starling before you go on. This takes hours. You can stop it with Ctrl+C: it keeps what it has found, but then the new list is
echo INCOMPLETE and will not be swapped in. Press any key to start.
pause >nul
echo.
if not exist "data" mkdir "data"
"%PY%" tools\build_neutron_list.py "%SRC%" "data\neutron_stars.new.csv.gz"
if errorlevel 1 (
  echo.
  echo Something went wrong. Your old list is untouched. Take a photo of this window and show Ben.
  pause
  exit /b 1
)
if exist "data\neutron_stars.csv.gz" move /y "data\neutron_stars.csv.gz" "data\neutron_stars.csv.gz.old" >nul
move /y "data\neutron_stars.new.csv.gz" "data\neutron_stars.csv.gz" >nul
rem the ready-made copies belong to the old list: delete them so she makes new ones from the new list the first time she plots
del /q "data\neutron_stars.cache.npz" "data\neutron_stars.sectors.json" 2>nul
echo.
echo Done. Start Starling. The first plot reads the new list once (about 20 seconds), after that it is fast.
pause
