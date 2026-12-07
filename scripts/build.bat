@echo off
setlocal
cd /d "%~dp0\.."
echo === GPUViewX: compilacion ===

python -m pip install --upgrade pip || goto :error
python -m pip install -r requirements-dev.txt || goto :error

python -m PyInstaller --noconfirm --clean --onefile --noconsole ^
  --name GPUViewX --paths src run_gpuviewx.pyw || goto :error
echo.
echo Ejecutable: %CD%\dist\GPUViewX.exe

set "ISCC="
where iscc >nul 2>&1 && set "ISCC=iscc"
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%LocalAppData%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LocalAppData%\Programs\Inno Setup 6\ISCC.exe"
if defined ISCC (
  "%ISCC%" installer\GPUViewX.iss || goto :error
  echo Instalador: %CD%\installer\Output
) else (
  echo Inno Setup no esta instalado: se omite el instalador ^(https://jrsoftware.org/isdl.php^).
)
echo.
echo Para que inicie con Windows: scripts\install_startup.bat
pause
exit /b 0
:error
echo ERROR: la compilacion fallo.
pause
exit /b 1
