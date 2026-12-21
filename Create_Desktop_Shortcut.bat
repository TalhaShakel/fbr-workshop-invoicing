@echo off
set "SCRIPT_DIR=%~dp0"
set "TARGET=%SCRIPT_DIR%Start_FBR_Workshop_App.bat"
set "SHORTCUT=%USERPROFILE%\Desktop\FBR Workshop Invoicing.lnk"

powershell -NoProfile -Command "$s=(New-Object -COM WScript.Shell).CreateShortcut('%SHORTCUT%'); $s.TargetPath='%TARGET%'; $s.WorkingDirectory='%SCRIPT_DIR%'; $s.IconLocation='shell32.dll,70'; $s.Save()"

echo Desktop shortcut ban gaya hai: "FBR Workshop Invoicing"
pause
