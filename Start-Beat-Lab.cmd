@echo off
if not exist "%~dp0work\runtime\Scripts\pythonw.exe" (
    echo Run Install.cmd first.
    pause
    exit /b 1
)
start "" "%~dp0work\runtime\Scripts\pythonw.exe" "%~dp0BeatLab.pyw"
