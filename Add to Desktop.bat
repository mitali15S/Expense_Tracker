@echo off
cd /d "%~dp0"
python create_desktop_shortcut.py
if %errorlevel% equ 0 (
  echo.
  echo Budgetly icon has been added to your Desktop!
) else (
  echo.
  echo Could not create Desktop shortcut. Make sure Python is installed.
)
pause
