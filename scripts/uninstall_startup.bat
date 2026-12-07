@echo off
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v GPUViewX /f
echo Inicio automatico de GPUViewX eliminado.
pause
