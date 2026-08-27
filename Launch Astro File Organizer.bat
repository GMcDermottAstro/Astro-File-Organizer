@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
    py -3 astro_file_organizer.py
    goto :end
)
where python >nul 2>nul
if %errorlevel%==0 (
    python astro_file_organizer.py
    goto :end
)
echo Python 3 was not found on this computer.
echo Install it from https://www.python.org/downloads/windows/
echo Be sure to select "Add Python to PATH", then launch this file again.
pause
:end
endlocal
