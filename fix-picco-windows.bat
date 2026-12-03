@echo off
rem Double-click this file to fix a BOOX Picco. See README.md.
cd /d "%~dp0"
set "PATH=%USERPROFILE%\.local\bin;%PATH%"

where uv >nul 2>nul
if not errorlevel 1 goto run

echo This fix needs a small free tool called uv (https://docs.astral.sh/uv/).
set "ANSWER="
set /p ANSWER=Install it now? Type y and press Enter:
if /i not "%ANSWER%"=="y" goto noinstall
powershell -NoProfile -ExecutionPolicy ByPass -Command "irm https://astral.sh/uv/install.ps1 | iex"
goto run

:noinstall
echo OK, not installing. See README.md for other ways to run the fix.
pause
exit /b 1

:run
uv run fix_picco.py %*
echo.
pause
