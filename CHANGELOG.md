# Historial de cambios

## 21.0.0
- Primera versión pública en GitHub.
- Estructura de paquete (`src/gpuviewx`), lanzador `run_gpuviewx.pyw` y versión única en `gpuviewx.__version__`.
- Configuración y registro en `%APPDATA%\GPUViewX` cuando se ejecuta el `.exe`; la configuración anterior junto al `.exe` se migra sola.
- Registro rotativo (1 MB x 3) en lugar de un archivo que crecía sin límite. `GPUVIEWX_DEBUG=1` activa el detalle.
- Pregunta en la primera ejecución si debe iniciar con Windows y añade la opción *Iniciar con Windows* al menú y a la bandeja; la ruta se actualiza sola si se mueve el programa.
- Scripts de compilación, inicio automático con Windows e instalador (Inno Setup).
- El ejecutable pasa a llamarse `GPUViewX.exe` (antes `gpu.exe`); el programa sigue detectando y reemplazando copias antiguas.
