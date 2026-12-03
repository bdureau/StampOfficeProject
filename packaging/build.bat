@echo off
rem ---------------------------------------------------------------------------
rem StampOffice - build of the five programs (one folder) and of the installer
rem
rem   Double-click this file, or run it from a command prompt.
rem   Needs: Python 3.9+ 64-bit (python.org) and Inno Setup 6 (jrsoftware.org).
rem   Result:  dist\StampOffice\              programs ready to use (portable)
rem            installer\StampOffice-Setup-<version>.exe
rem ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0.."

rem 1. Isolated Python environment (created the first time only)
if not exist ".venv\Scripts\python.exe" (
    echo Creating the Python environment .venv ...
    python -m venv .venv || goto :error
)
call ".venv\Scripts\activate.bat" || goto :error
python -m pip install --upgrade pip || goto :error
python -m pip install -r requirements.txt "pyinstaller>=6.0" || goto :error

rem 2. The five executables in dist\StampOffice (shared _internal folder)
python -m PyInstaller --noconfirm --clean --distpath dist --workpath build packaging\StampOffice.spec || goto :error

rem 3. The installer
set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
    echo.
    echo Inno Setup 6 was not found: only dist\StampOffice was built.
    echo Install it from https://jrsoftware.org/isinfo.php then run this file again.
    goto :end
)
"%ISCC%" packaging\StampOffice.iss || goto :error

echo.
echo Done:
echo   dist\StampOffice\
dir /b installer\*.exe
goto :end

:error
echo.
echo *** The build failed (see the messages above). ***
pause
exit /b 1

:end
pause
endlocal
