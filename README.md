# GPUViewX

Monitor de recursos integrado en la barra de tareas de Windows 11. Muestra en tiempo real el uso de **GPU, VRAM, CPU, RAM y disco**, además de las **temperaturas de GPU y CPU**, como arcos o barras compactas que se incrustan junto a la barra de tareas. Escrito en Python (tkinter) y controlado desde el icono de la bandeja del sistema.

![Barra en la barra de tareas](docs/barra.png)

*Captura real: GPU, VRAM, CPU, RAM, disco y temperaturas de GPU y CPU en modo arco.*

## Características

- Métricas: GPU, VRAM, CPU, RAM, Disco, Red (opcional) y temperaturas de GPU y CPU.
- Dos estilos por métrica: **arco** o **barra**.
- Orientación **horizontal** o **vertical**.
- Se **incrusta en la barra de tareas** o flota sobre el escritorio, con opción de no tapar el área de trabajo.
- Tema **automático** (sigue a Windows), **claro** u **oscuro**.
- Las temperaturas cambian de color según el calor (verde, amarillo, naranja y rojo desde 85 °C).
- Menú contextual con estilo propio y menú en el icono de bandeja para mostrar u ocultar cada sección.
- Instancia única, posición y opciones guardadas en `gpu_bar_config.json`, y registro en `gpu_bar.log`.

## Requisitos

- Windows 10/11
- Python 3.10 o superior
- GPU NVIDIA para GPU, VRAM y temperatura de GPU (se lee con GPUtil)
- Opcional: [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) con el servidor web remoto activo (puerto 8085) para la temperatura real de la CPU. Sin él se usa la zona térmica ACPI.

## Instalación y uso

```bash
git clone https://github.com/breismam/GPUViewX.git
cd GPUViewX
pip install -r requirements.txt
pythonw gpu.pyw
```

Se controla desde el icono de la bandeja del sistema (clic derecho).

## Compilar a .exe

```bash
python -m PyInstaller --onefile --noconsole gpu.pyw
```

El ejecutable queda en `dist/gpu.exe`. El archivo `gpu.spec` incluido permite repetir la compilación con `python -m PyInstaller gpu.spec`.

## Inicio automático con Windows

Tras compilar (o al copiar `gpu.exe` junto a los scripts), ejecuta `instalar_inicio.bat`: registra el programa en `HKCU\...\Run` y se abre en cada inicio de sesión, sin permisos de administrador. `desinstalar_inicio.bat` lo quita. Atajo: `compilar.bat` instala dependencias y genera `dist/gpu.exe`.

## Archivos

| Archivo | Descripción |
|---|---|
| `gpu.pyw` | Código fuente de la aplicación |
| `gpu.spec` | Configuración de PyInstaller |
| `requirements.txt` | Dependencias de Python |
| `compilar.bat` | Genera `dist/gpu.exe` |
| `instalar_inicio.bat` / `desinstalar_inicio.bat` | Activan o quitan el inicio con Windows |
| `docs/` | Capturas del programa |

## Autor

Desarrollado por Breismam Alfonso Rueda Díaz (XiuaElectronics S.A.S.) con la ayuda de Claude (Anthropic).

## Licencia

MIT. Ver [LICENSE](LICENSE).
