@echo off
setlocal
cd /d "%~dp0"
py -3.12 -m venv work\runtime
if errorlevel 1 goto failed
set "PY=work\runtime\Scripts\python.exe"
"%PY%" -m pip install torch==2.8.0 torchvision==0.23.0 torchaudio==2.8.0 --index-url https://download.pytorch.org/whl/cu128
if errorlevel 1 goto failed
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 goto failed
if not exist "work\bin" mkdir "work\bin"
"%PY%" -c "import shutil, imageio_ffmpeg; shutil.copyfile(imageio_ffmpeg.get_ffmpeg_exe(), 'work/bin/ffmpeg.exe')"
if errorlevel 1 goto failed
"%PY%" -m pip check
if errorlevel 1 goto failed
echo Installation complete. Open Start-Beat-Lab.cmd.
pause
exit /b 0
:failed
echo Installation failed. Check the error above.
pause
exit /b 1
