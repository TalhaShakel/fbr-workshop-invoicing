@echo off
title Install Python 3.12 on D Drive (Global PATH)
echo ==========================================================
echo  Python 3.12.7 ko sirf D:\Python312 par install kiya ja raha hai
echo  (Global System PATH + D:\PythonData cache ke sath)
echo ==========================================================
echo.

net session >nul 2>&1
if errorlevel 1 (
    echo NOTE: Global System PATH ke liye is file par Right-Click kar ke
    echo       "Run as administrator" select karein.
    echo.
    pause
    exit /b 1
)

if not exist D:\ (
    echo ERROR: D: drive nahi mili.
    pause
    exit /b 1
)

mkdir D:\PythonSetup 2>nul
mkdir D:\Python312 2>nul
mkdir D:\PythonData\pip_cache 2>nul
mkdir D:\PythonData\user 2>nul

echo [1/4] Official Python 3.12.7 installer D:\PythonSetup mein download ho raha hai...
curl -L -o D:\PythonSetup\python-3.12.7-amd64.exe https://www.python.org/ftp/python/3.12.7/python-3.12.7-amd64.exe
if errorlevel 1 (
    echo ERROR: Download fail ho gaya. Internet check kar ke dobara chalayein.
    pause
    exit /b 1
)

echo [2/4] D:\Python312 mein install ho raha hai (1-2 minute wait karein)...
D:\PythonSetup\python-3.12.7-amd64.exe /passive InstallAllUsers=1 TargetDir=D:\Python312 PrependPath=1 Include_launcher=0 Include_test=0 Include_doc=0
if errorlevel 1 (
    echo ERROR: Python install fail ho gaya.
    pause
    exit /b 1
)

echo [3/4] Global System PATH aur D:\PythonData environment variables set ho rahe hain...
powershell -NoProfile -Command ^
  "$paths = @('D:\Python312', 'D:\Python312\Scripts'); " ^
  "$curr = [Environment]::GetEnvironmentVariable('Path', 'Machine'); " ^
  "$parts = ($curr -split ';') | Where-Object { $_ -ne '' }; " ^
  "foreach ($p in $paths) { if ($parts -notcontains $p) { $parts = @($p) + $parts } }; " ^
  "[Environment]::SetEnvironmentVariable('Path', ($parts -join ';'), 'Machine'); " ^
  "[Environment]::SetEnvironmentVariable('PIP_CACHE_DIR', 'D:\PythonData\pip_cache', 'Machine'); " ^
  "[Environment]::SetEnvironmentVariable('PYTHONUSERBASE', 'D:\PythonData\user', 'Machine')"

echo [4/4] Temporary setup file delete ki ja rahi hai...
del /q D:\PythonSetup\python-3.12.7-amd64.exe 2>nul
rmdir D:\PythonSetup 2>nul

echo.
echo ==========================================================
echo  DONE! Python D:\Python312 mein globally install ho gaya hai.
echo ==========================================================
D:\Python312\python.exe --version
echo.
echo Check karne ke liye naya CMD khol kar "python --version" chalayein.
echo Phir D:\FBR_Workshop_Invoicing mein Start_FBR_Workshop_App.bat run karein.
pause
