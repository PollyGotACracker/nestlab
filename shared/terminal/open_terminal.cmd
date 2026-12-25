@echo off
setlocal
set "editor=code.cmd"
if /i "%~1"=="cursor" set "editor=cursor.cmd"
set "profile=%TEMP%\nestlab-terminal-%editor%"
if not exist "%profile%\User" mkdir "%profile%\User" || exit /b 1
if not exist "%profile%\User\settings.json" copy /-Y "%~dp0editor_profile.json" "%profile%\User\settings.json" >nul || exit /b 1
for %%I in ("%~dp0.") do %editor% --new-window --user-data-dir="%profile%" --extensions-dir="%profile%\extensions" --extensionDevelopmentPath="%%~fI"
