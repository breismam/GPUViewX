@echo off
setlocal
cd /d "%~dp0"
set "EXE=%~dp0dist\gpu.exe"
if not exist "%EXE%" set "EXE=%~dp0gpu.exe"
if not exist "%EXE%" (
  echo No se encontro gpu.exe. Ejecuta primero compilar.bat o copia gpu.exe junto a este archivo.
  pause
  exit /b 1
)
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
