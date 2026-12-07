@echo off
setlocal
set "EXE=%~dp0..\dist\GPUViewX.exe"
if not exist "%EXE%" set "EXE=%~dp0..\GPUViewX.exe"
if not exist "%EXE%" (
  echo No se encontro GPUViewX.exe. Ejecuta primero scripts\build.bat.
  pause
  exit /b 1
)
for %%I in ("%EXE%") do set "EXE=%%~fI"
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v GPUViewX /t REG_SZ /d "\"%EXE%\"" /f >nul
if errorlevel 1 (
  echo No se pudo registrar el inicio automatico.
  pause
  exit /b 1
)
echo GPUViewX se ejecutara al iniciar sesion:
echo   %EXE%
start "" "%EXE%"
pause
