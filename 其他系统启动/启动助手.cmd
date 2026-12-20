@echo off
setlocal
chcp 65001 >nul
py -3 -c "import sys;sys.exit(sys.version_info < (3,9))" >nul 2>nul
if not errorlevel 1 (
    py -3 -X utf8 "%~dp0..\prove.py" --launch
    exit /b
)
python -c "import sys;sys.exit(sys.version_info < (3,9))" >nul 2>nul
if not errorlevel 1 (
    python -X utf8 "%~dp0..\prove.py" --launch
    exit /b
)
echo Install Python 3.9 or newer and open this launcher again.
pause
exit /b 1
