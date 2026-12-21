@echo off
title FBR Digital Invoicing - Engineering Workshop (v3.2)
cd /d "%~dp0"

REM Zero C-Drive storage: keep libs, pip cache, temp, pycache inside this folder
if not exist "libs" mkdir "libs"
if not exist "pip_cache" mkdir "pip_cache"
if not exist "temp" mkdir "temp"
if not exist "pycache" mkdir "pycache"

set "PIP_CACHE_DIR=%CD%\pip_cache"
set "TMP=%CD%\temp"
set "TEMP=%CD%\temp"
set "PYTHONPYCACHEPREFIX=%CD%\pycache"
set "PYTHONPATH=%CD%\libs"

REM Detect Python using flat goto labels (no nested parentheses or nested quotes)
if exist "D:\Python312\python.exe" goto use_d_python
where py >nul 2>&1
if not errorlevel 1 goto use_py_launcher
where python >nul 2>&1
if not errorlevel 1 goto use_sys_python

echo ==============================================================
echo  Python 3 Windows par nahi mila.
echo  Isi folder mein mojood Install_Python_on_D.bat chalayein.
echo ==============================================================
pause
exit /b 1

:use_d_python
echo Using Python: D:\Python312\python.exe
"D:\Python312\python.exe" -c "import requests, reportlab" >nul 2>&1
if errorlevel 1 "D:\Python312\python.exe" -m pip install --no-warn-script-location --target "%CD%\libs" --cache-dir "%CD%\pip_cache" -r requirements.txt
if errorlevel 1 goto pip_fail
echo Starting FBR Digital Invoicing Desktop App v3.2...
"D:\Python312\python.exe" app.py
goto done

:use_py_launcher
echo Using Python: py -3
py -3 -c "import requests, reportlab" >nul 2>&1
if errorlevel 1 py -3 -m pip install --no-warn-script-location --target "%CD%\libs" --cache-dir "%CD%\pip_cache" -r requirements.txt
if errorlevel 1 goto pip_fail
echo Starting FBR Digital Invoicing Desktop App v3.2...
py -3 app.py
goto done

:use_sys_python
echo Using Python: python
python -c "import requests, reportlab" >nul 2>&1
if errorlevel 1 python -m pip install --no-warn-script-location --target "%CD%\libs" --cache-dir "%CD%\pip_cache" -r requirements.txt
if errorlevel 1 goto pip_fail
echo Starting FBR Digital Invoicing Desktop App v3.2...
python app.py
goto done

:pip_fail
echo.
echo Library install fail ho gayi. Internet check karke dobara chalayein.

:done
echo.
pause
