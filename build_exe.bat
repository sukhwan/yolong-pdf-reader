@echo off
REM Build "dist\Yolong PDF Reader\Yolong PDF Reader.exe" (folder build: starts faster than --onefile,
REM and keeps the Qt DLLs replaceable as the LGPL requires).
REM Needs PyInstaller in the same Python:  .venv\Scripts\python -m pip install pyinstaller
REM   build_exe.bat      -> build and wait for a key
REM   build_exe.bat ci   -> build without waiting (GitHub Actions, no .venv)
setlocal
cd /d "%~dp0"
set "OUT=dist\Yolong PDF Reader"
set PY=python
if exist ".venv\Scripts\python.exe" set PY=.venv\Scripts\python.exe

"%PY%" -m PyInstaller --noconfirm --clean --windowed --onedir ^
  --name "Yolong PDF Reader" ^
  --icon resources\yolong_pdf.ico ^
  --add-data "resources\yolong_pdf.ico;resources" ^
  --add-data "resources\fonts;resources\fonts" ^
  --add-data "resources\brand\yolong_icon_1024.png;resources\brand" ^
  --collect-submodules core.locales ^
  --exclude-module tkinter ^
  --exclude-module oscrypto ^
  main.py
if errorlevel 1 goto :fail

REM OpenCV's FFmpeg video backend (LGPL, ~25 MB) is loaded only for video I/O, which pdf2docx never uses
del /q "%OUT%\_internal\cv2\opencv_videoio_ffmpeg*.dll" 2>nul

REM ---- license files next to the exe ----
if not exist "%OUT%\licenses" mkdir "%OUT%\licenses"
copy /y LICENSE "%OUT%\LICENSE.txt" >nul || goto :fail
copy /y THIRD_PARTY_NOTICES.txt "%OUT%\" >nul || goto :fail
copy /y README.md "%OUT%\" >nul || goto :fail
copy /y licenses\*.txt "%OUT%\licenses\" >nul || goto :fail
copy /y resources\fonts\OFL.txt "%OUT%\licenses\NanumGothic-OFL.txt" >nul || goto :fail
copy /y resources\fonts\NotoSans-OFL.txt "%OUT%\licenses\NotoSans-OFL.txt" >nul || goto :fail
for /f "delims=" %%P in ('call "%PY%" -c "import sys,os;print(os.path.join(sys.base_prefix,'LICENSE.txt'))"') do set PYLIC=%%P
if exist "%PYLIC%" (
  copy /y "%PYLIC%" "%OUT%\licenses\Python-LICENSE.txt" >nul
) else (
  echo WARNING: Python LICENSE.txt not found: %PYLIC%
)
"%PY%" tools\collect_licenses.py "%OUT%\licenses" || goto :fail

echo.
echo Done: %OUT%\Yolong PDF Reader.exe
if /i not "%~1"=="ci" pause
exit /b 0

:fail
echo.
echo Build failed.
if /i not "%~1"=="ci" pause
exit /b 1
