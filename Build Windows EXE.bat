@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if not %errorlevel%==0 (
    echo Python 3 is required. Install it from https://www.python.org/downloads/windows/
    pause
    exit /b 1
)
echo Installing the Windows packager...
py -3 -m pip install --user pyinstaller
if not %errorlevel%==0 goto :failed
echo Building AstroFileOrganizer.exe...
py -3 -m PyInstaller --noconfirm --clean --onefile --windowed --name AstroFileOrganizer astro_file_organizer.py
if not %errorlevel%==0 goto :failed
echo.
echo Finished. Your portable app is in the dist folder.
pause
exit /b 0
:failed
echo.
echo The build did not finish. Check the message above for details.
pause
exit /b 1
