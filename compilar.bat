@echo off
setlocal
cd /d "%~dp0"
echo === GPUViewX: compilando gpu.exe ===
python -m pip install --upgrade pip
python -m pip install -r requirements.txt || goto :error
python -m PyInstaller --noconfirm --clean --onefile --noconsole --name gpu gpu.pyw || goto :error
echo.
echo Listo: %~dp0dist\gpu.exe
echo Para que inicie con Windows ejecuta instalar_inicio.bat
pause
exit /b 0
:error
echo ERROR: la compilacion fallo.
pause
exit /b 1
