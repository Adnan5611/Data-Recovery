@echo off
rem Builds a portable Windows app: dist\DataRecovery\DataRecovery.exe
rem (Optional) Then run:  "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer\DataRecovery.iss
rem to get a proper setup.exe installer.
cd /d "%~dp0.."
echo === Installing build dependencies ===
python -m pip install --quiet -r requirements.txt pyinstaller
if errorlevel 1 (
    echo Dependency install failed.
    exit /b 1
)
echo === Building with PyInstaller ===
python -m PyInstaller --noconfirm --clean DataRecovery.spec
if errorlevel 1 (
    echo Build failed.
    exit /b 1
)
echo.
echo DONE. Portable app folder: dist\DataRecovery\
echo To make an installer: install Inno Setup 6, then run:
echo     "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer\DataRecovery.iss
echo Output: installer\Output\DataRecovery-Setup.exe
