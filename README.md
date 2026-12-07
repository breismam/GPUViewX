# GPUViewX

Monitor de recursos para Windows 10/11 que se incrusta en la barra de tareas. Muestra en tiempo real el uso de **GPU, VRAM, CPU, RAM y disco**, la **red** (opcional) y las **temperaturas de GPU y CPU**, como arcos o barras compactas. Se controla desde el icono de la bandeja del sistema.

![GPUViewX en la barra de tareas](docs/barra.png)

*Captura real: GPU, VRAM, CPU, RAM, disco y temperaturas de GPU y CPU en modo arco.*

## Características

- Métricas: GPU, VRAM, CPU, RAM, disco, red (opcional) y temperatura de GPU y CPU.
- Dos estilos por métrica: **arco** o **barra**; orientación **horizontal** o **vertical**.
- Se **incrusta en la barra de tareas** o flota sobre el escritorio, con opción de no tapar el área de trabajo.
- Tema **automático** (sigue a Windows), **claro** u **oscuro**.
- Las temperaturas cambian de color según el calor (verde, amarillo, naranja y rojo desde 85 °C).
- Menú contextual propio y menú en la bandeja para mostrar u ocultar cada sección.
- Instancia única: al abrir una copia nueva se reemplaza la anterior.
- Posición y opciones guardadas automáticamente.
- La primera vez pregunta si debe **iniciar con Windows**; se puede cambiar después con la opción *Iniciar con Windows* del menú.

## Requisitos

- Windows 10 u 11.
- GPU NVIDIA para GPU, VRAM y temperatura de GPU (se lee con GPUtil).
- Opcional: [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) con el servidor web remoto activo (puerto 8085) para la temperatura real de la CPU. Sin él se usa la zona térmica ACPI.
- Para ejecutar desde el código: Python 3.10 o superior.

## Instalación

### Opción A: instalador

Ejecuta `GPUViewX-Setup-<versión>.exe` (se genera con `scripts\build.bat`, o se descarga de Releases cuando esté publicado). No necesita permisos de administrador y ofrece iniciar el programa con Windows. Se desinstala desde *Configuración > Aplicaciones*.

### Opción B: ejecutable portable

1. Ejecuta `scripts\build.bat`. Genera `dist\GPUViewX.exe`.
2. Ábrelo: la primera vez pregunta si quieres que inicie con Windows. Puedes cambiarlo en cualquier momento desde el menú (clic derecho) con *Iniciar con Windows*.

Si mueves el `.exe` de carpeta, la ruta de inicio se actualiza sola la siguiente vez que lo abras. Los scripts `scripts\install_startup.bat` y `uninstall_startup.bat` hacen lo mismo sin abrir el programa.

### Opción C: desde el código fuente

```bash
git clone https://github.com/breismam/GPUViewX.git
cd GPUViewX
pip install -r requirements.txt
pythonw run_gpuviewx.pyw
```

## Uso

Clic derecho sobre la barra o sobre el icono de la bandeja para elegir secciones, estilo (arco o barra), orientación, transparencia, tema y si se incrusta en la barra de tareas.

## Datos del programa

| Ejecución | Configuración y registro |
|---|---|
| `GPUViewX.exe` | `%APPDATA%\GPUViewX\` |
| Código fuente | Carpeta del proyecto |

- `gpu_bar_config.json`: opciones y posición.
- `gpu_bar.log`: registro rotativo (1 MB x 3). Para más detalle, define la variable de entorno `GPUVIEWX_DEBUG=1`.

## Compilar

`scripts\build.bat` instala las dependencias, genera `dist\GPUViewX.exe` con PyInstaller y, si Inno Setup 6 está instalado, también el instalador en `installer\Output\`. El workflow `.github/workflows/build.yml` hace lo mismo en GitHub Actions al subir una etiqueta `v*`.

## Estructura

```
GPUViewX/
├── src/gpuviewx/        Código del programa (app.py) y versión
├── run_gpuviewx.pyw     Lanzador y punto de entrada de PyInstaller
├── scripts/             build, inicio automático
├── installer/           Script de Inno Setup
├── docs/                Capturas
├── .github/workflows/   Compilación automática
├── requirements*.txt    Dependencias
├── pyproject.toml
└── CHANGELOG.md
```

## Solución de problemas

- **No aparecen GPU ni VRAM:** requiere GPU NVIDIA con controlador instalado.
- **Temperatura de CPU aproximada:** abre LibreHardwareMonitor con el servidor web activo.
- **El programa no inicia:** revisa `gpu_bar.log` en la carpeta de datos.

## Autor

Desarrollado por Breismam Alfonso Rueda Díaz (XiuaElectronics S.A.S.) con la ayuda de Claude (Anthropic).

## Licencia

MIT. Ver [LICENSE](LICENSE).
