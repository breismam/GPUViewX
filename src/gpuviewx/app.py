"""GPUViewX: monitor de recursos (GPU, VRAM, CPU, RAM, disco, red y temperaturas)
integrado en la barra de tareas de Windows."""

# ══════════════════════════════════════════════════════════
#  RUTAS BASE
# ══════════════════════════════════════════════════════════
import sys, os, shutil

try:
    from gpuviewx import __version__
except Exception:                      # ejecución suelta del archivo
    __version__ = "21.0.0"

_FROZEN = getattr(sys, "frozen", False)

if _FROZEN:
    BASE_DIR = os.path.dirname(sys.executable)
    # Instalado (p. ej. en Archivos de programa) no se puede escribir junto al .exe:
    # configuración y registro van a %APPDATA%\GPUViewX.
    DATA_DIR = os.path.join(os.environ.get("APPDATA") or BASE_DIR, "GPUViewX")
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    DATA_DIR = BASE_DIR

try:
    os.makedirs(DATA_DIR, exist_ok=True)
except OSError:
    DATA_DIR = BASE_DIR

LOG_FILE    = os.path.join(DATA_DIR, "gpu_bar.log")
CONFIG_FILE = os.path.join(DATA_DIR, "gpu_bar_config.json")

# Migración única: configuración que antes vivía junto al .exe
if _FROZEN and DATA_DIR != BASE_DIR and not os.path.exists(CONFIG_FILE):
    _old_cfg = os.path.join(BASE_DIR, "gpu_bar_config.json")
    if os.path.exists(_old_cfg):
        try:
            shutil.copy2(_old_cfg, CONFIG_FILE)
        except OSError:
            pass

# ══════════════════════════════════════════════════════════
#  LOGGING (rotativo: 1 MB x 3 archivos; GPUVIEWX_DEBUG=1 activa el nivel DEBUG)
# ══════════════════════════════════════════════════════════
import logging
from logging.handlers import RotatingFileHandler

logging.raiseExceptions = False        # un fallo al rotar no debe tumbar el programa
logging.basicConfig(
    level=logging.DEBUG if os.environ.get("GPUVIEWX_DEBUG") else logging.INFO,
    format="%(asctime)s [pid %(process)d] %(levelname)s %(name)s: %(message)s",
    handlers=[RotatingFileHandler(LOG_FILE, maxBytes=1_000_000, backupCount=2, encoding="utf-8")],
)

class _ToLog:
    def __init__(self, logger, level):
        self.logger = logger
        self.level  = level
    def write(self, msg):
        msg = msg.rstrip()
        if msg:
            self.logger.log(self.level, msg)
    def flush(self):
        pass

sys.stdout = _ToLog(logging.getLogger("STDOUT"), logging.INFO)
sys.stderr = _ToLog(logging.getLogger("STDERR"), logging.ERROR)

def _log_uncaught(et, ev, tb):
    logging.error("Excepción no capturada", exc_info=(et, ev, tb))
sys.excepthook = _log_uncaught
logging.info("=== GPUViewX %s iniciando | BASE_DIR=%s | DATA_DIR=%s ===", __version__, BASE_DIR, DATA_DIR)

# ══════════════════════════════════════════════════════════
#  PARCHE ANTI-VENTANAS-NEGRAS
# ══════════════════════════════════════════════════════════
import subprocess as _subprocess_module

_CREATE_NO_WINDOW     = 0x08000000
_STARTF_USESHOWWINDOW = 0x00000001
_SW_HIDE              = 0
_OrigPopen = _subprocess_module.Popen

class _SilentPopen(_OrigPopen):
    def __init__(self, *args, **kwargs):
        if sys.platform == "win32":
            if not kwargs.get("startupinfo"):
                si = _subprocess_module.STARTUPINFO()
                si.dwFlags    |= _STARTF_USESHOWWINDOW
                si.wShowWindow = _SW_HIDE
                kwargs["startupinfo"] = si
            kwargs["creationflags"] = kwargs.get("creationflags", 0) | _CREATE_NO_WINDOW
        super().__init__(*args, **kwargs)

_subprocess_module.Popen = _SilentPopen
import subprocess
subprocess.Popen = _SilentPopen

# ══════════════════════════════════════════════════════════
#  IMPORTS PRINCIPALES
# ══════════════════════════════════════════════════════════
import threading
import time
import ctypes
import json
import math
import re
import tkinter as tk
from tkinter import Canvas
import psutil
import GPUtil
from PIL import Image, ImageDraw, ImageFont
import pystray

try:
    import GPUtil as _gputil_mod
    _gputil_mod.subprocess.Popen = _SilentPopen
except Exception:
    pass

# ══════════════════════════════════════════════════════════
#  CONFIGURACIÓN POR DEFECTO
# ══════════════════════════════════════════════════════════
UPDATE_INTERVAL  = 1.0
TOPMOST_INTERVAL = 250   # ms — revisión barata del z-order (solo corrige si hace falta)

# Tamaño del arco por sección (modo horizontal)
ARC_SIZE   = 36   # diámetro del arco
ARC_PAD    = 8    # padding entre secciones
FONT_LABEL = 9
FONT_PCT   = 10

# Modo vertical: altura de cada sección
VERT_ROW_H = 28

# Colores de cada métrica
COLORS = {
    "GPU":  "#A855F7",   # violeta
    "VRAM": "#EC4899",   # rosa
    "CPU":  "#22C55E",   # verde
    "RAM":  "#3B82F6",   # azul
    "DISK": "#F97316",   # naranja
}

# Color de fondo por defecto (se sobreescribe con alpha)
BG_RGB     = (14, 14, 14)
TRACK_COLOR = "#2e2e2e"
TEXT_DIM    = "#8a8a8a"
TEXT_BRIGHT = "#ededed"
BG_HEX      = "#141414"
SEP_COLOR   = "#2a2a2a"
MENU        = {}          # colores del menu contextual (los rellena apply_theme)

# Paletas. En el tema claro los colores de las metricas son mas oscuros
# para mantener el contraste sobre fondo claro.
THEMES = {
    "dark": {
        "bg": "#141414", "track": "#2e2e2e", "sep": "#2a2a2a",
        "text": "#ededed", "dim": "#8a8a8a",
        "colors": {"GPU": "#A855F7", "VRAM": "#EC4899", "CPU": "#22C55E",
                   "RAM": "#3B82F6", "DISK": "#F97316", "NET": "#84CC16",
                   "TGPU": "#14B8A6", "TCPU": "#EAB308"},
        "menu": {"bg": "#1e1f24", "border": "#383a42", "text": "#f2f2f5",
                 "dim": "#9a9ca8", "chip_off": "#2a2c33", "hover": "#34363f",
                 "accent": "#4f8cff", "danger": "#ff5c5c", "switch_off": "#4a4d58"},
    },
    "light": {
        "bg": "#ececec", "track": "#cfcfcf", "sep": "#d6d6d6",
        "text": "#1b1b1b", "dim": "#666666",
        "colors": {"GPU": "#7C3AED", "VRAM": "#DB2777", "CPU": "#16A34A",
                   "RAM": "#2563EB", "DISK": "#EA580C", "NET": "#65A30D",
                   "TGPU": "#0D9488", "TCPU": "#CA8A04"},
        "menu": {"bg": "#ffffff", "border": "#d9dae0", "text": "#1c1d22",
                 "dim": "#6c6e7a", "chip_off": "#eeeff3", "hover": "#e3e5ec",
                 "accent": "#2563eb", "danger": "#dc2626", "switch_off": "#c3c5cf"},
    },
}

def get_system_theme():
    """
    'light' o 'dark' segun el tema de Windows. Se usa SystemUsesLightTheme
    (el de la barra de tareas, donde vive el dash) y, si no existe,
    AppsUseLightTheme.
    """
    try:
        import winreg
        ruta = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ruta) as k:
            for nombre in ("SystemUsesLightTheme", "AppsUseLightTheme"):
                try:
                    valor, _ = winreg.QueryValueEx(k, nombre)
                    return "light" if int(valor) else "dark"
                except OSError:
                    continue
    except Exception:
        pass
    return "dark"

def apply_theme(name):
    """Actualiza los colores globales; el siguiente dibujo ya usa la paleta nueva."""
    global TRACK_COLOR, TEXT_DIM, TEXT_BRIGHT, BG_HEX, SEP_COLOR, CURRENT_THEME
    t = THEMES.get(name, THEMES["dark"])
    COLORS.update(t["colors"])
    TRACK_COLOR = t["track"]
    TEXT_DIM    = t["dim"]
    TEXT_BRIGHT = t["text"]
    BG_HEX      = t["bg"]
    SEP_COLOR   = t["sep"]
    CURRENT_THEME = name
    MENU.clear()
    MENU.update(t["menu"])

apply_theme("dark")

# Secciones de temperatura: se muestran como "50°" y cambian de color segun el calor
LABEL_TEXT  = {"TGPU": "T.GPU", "TCPU": "T.CPU"}
TEMP_LABELS = ("TGPU", "TCPU")

def temp_color(t):
    """Verde < 60 °C, amarillo < 75, naranja < 85, rojo desde 85. Gris si no hay dato."""
    if t is None:
        return TEXT_DIM
    claro = (CURRENT_THEME == "light")
    if t < 60:
        return "#16A34A" if claro else "#22C55E"
    if t < 75:
        return "#CA8A04" if claro else "#EAB308"
    if t < 85:
        return "#EA580C" if claro else "#F97316"
    return "#DC2626" if claro else "#EF4444"

# ══════════════════════════════════════════════════════════
#  UTILIDADES WINDOWS
# ══════════════════════════════════════════════════════════
user32 = ctypes.windll.user32

def _embed_pref():
    """Lee 'embed_taskbar' del JSON antes de crear ventanas (decide el modo DPI)."""
    try:
        import json as _j
        with open(CONFIG_FILE, encoding="utf-8") as f:
            d = _j.load(f)
        if int(d.get("cfg_version", 0)) < 2:
            return True                      # config antigua: aplicar el nuevo valor por defecto
        return bool(d.get("embed_taskbar", True))
    except Exception:
        return True

try:
    if _embed_pref():
        # La barra de tareas es PerMonitorV2; para poder ser su ventana hija
        # el dash debe tener el mismo modo DPI (-4 = PER_MONITOR_AWARE_V2).
        if not user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            user32.SetProcessDPIAware()
    else:
        user32.SetProcessDPIAware()
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

HWND_TOPMOST     = -1
HWND_NOTOPMOST   = -2
SWP_NOMOVE       = 0x0002
SWP_NOSIZE       = 0x0001
SWP_NOZORDER     = 0x0004
SWP_NOACTIVATE   = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW   = 0x0040
GWL_EXSTYLE      = -20
GW_HWNDPREV      = 3            # ventana inmediatamente por encima en el z-order
WS_EX_TOPMOST    = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW  = 0x00040000
WS_EX_LAYERED    = 0x00080000
WS_EX_NOACTIVATE = 0x08000000   # clic sin activar la ventana (no roba el foco)
LWA_ALPHA        = 0x00000002
GWL_STYLE        = -16
HWND_TOP         = 0
WS_POPUP         = 0x80000000
WS_CHILD         = 0x40000000
WS_CLIPSIBLINGS  = 0x04000000
EMBED_GAP        = 8            # px entre el dash y el area de notificaciones

# Clases de ventana de la barra de tareas de Windows
# (Shell_SecondaryTrayWnd = barra del segundo monitor)
_TASKBAR_CLASSES = ("Shell_TrayWnd", "Shell_SecondaryTrayWnd")

def get_screen_size():
    try:
        return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    except Exception:
        return 1920, 1080

def force_topmost(hwnd, restack=False):
    """
    Coloca la ventana en la banda TOPMOST sin activarla.
    restack=True: primero la saca y luego la vuelve a poner como TOPMOST.
    Esto la obliga a quedar en la CIMA de todas las ventanas topmost
    (incluida la barra de tareas), no solo dentro de la banda.
    """
    try:
        if restack:
            user32.SetWindowPos(
                hwnd, HWND_NOTOPMOST, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
            )
        user32.SetWindowPos(
            hwnd, HWND_TOPMOST, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
        )
    except Exception:
        logging.exception("force_topmost falló")

def _class_name(hwnd):
    """Nombre de clase de una ventana ('' si falla)."""
    try:
        buf = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, buf, 64)
        return buf.value
    except Exception:
        return ""

class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

def _rect(hwnd):
    """(izq, arr, der, aba) de una ventana, o None si falla."""
    try:
        r = _RECT()
        if user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return (r.left, r.top, r.right, r.bottom)
    except Exception:
        pass
    return None

def _intersects(a, b):
    return bool(a and b and a[0] < b[2] and b[0] < a[2]
                and a[1] < b[3] and b[1] < a[3])

def _window_band(hwnd):
    """Banda z-order (1=escritorio, 2=UIAccess...). None si el sistema no la expone."""
    try:
        band = ctypes.c_uint(0)
        if user32.GetWindowBand(hwnd, ctypes.byref(band)):
            return band.value
    except Exception:
        pass
    return None

def _windows_above(hwnd, max_steps=400):
    """Ventanas por encima de hwnd en el z-order (de la mas cercana a la cima)."""
    out = []
    try:
        cur = user32.GetWindow(hwnd, GW_HWNDPREV)
        while cur and len(out) < max_steps:
            out.append(cur)
            cur = user32.GetWindow(cur, GW_HWNDPREV)
    except Exception:
        logging.exception("_windows_above falló")
    return out

def _taskbar_covering(hwnd):
    """
    Devuelve el hwnd de una barra de tareas visible que este por encima de
    nuestra ventana Y se superponga con ella (la que realmente nos tapa).
    Una barra que esta por encima pero lejos (p. ej. la del otro monitor)
    se ignora, porque no nos oculta nada.
    """
    mine = _rect(hwnd)
    for w in _windows_above(hwnd):
        if _class_name(w) in _TASKBAR_CLASSES and user32.IsWindowVisible(w):
            if _intersects(mine, _rect(w)):
                return w
    return None

# Estado del control de z-order (reintentos y limite de diagnostico)
_zstate = {"fails": 0, "last_try": 0.0, "diag_n": 0, "diag_t": 0.0}

def _diag_conflict(hwnd, tb, intento):
    """Registra (con limite de frecuencia) por que la barra sigue encima."""
    now = time.time()
    if _zstate["diag_n"] >= 5 and now - _zstate["diag_t"] < 30:
        return
    _zstate["diag_n"] += 1
    _zstate["diag_t"] = now
    arriba = [_class_name(w) for w in _windows_above(hwnd)[:10]]
    logging.warning(
        "z-order: tras reapilar, la barra SIGUE encima | intento=%d "
        "mi_hwnd=%s mi_rect=%s mi_banda=%s | barra_hwnd=%s clase=%s rect=%s banda=%s | encima=%s",
        intento, hwnd, _rect(hwnd), _window_band(hwnd),
        tb, _class_name(tb), _rect(tb), _window_band(tb), arriba,
    )

def ensure_on_top(hwnd):
    """
    Reafirma la posicion solo si hace falta (evita parpadeo):
      - si perdio el estilo TOPMOST -> se lo devuelve
      - si una barra de tareas nos tapa -> se vuelve a apilar arriba
    Si tras reapilar la barra sigue encima (Windows gana la pelea),
    se limita a un reintento cada 3 s y se deja constancia en el log.
    Devuelve True si intento corregir algo.
    """
    try:
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if not (ex & WS_EX_TOPMOST):
            force_topmost(hwnd)
            return True

        if not _taskbar_covering(hwnd):
            _zstate["fails"] = 0
            return False

        now = time.time()
        if _zstate["fails"] >= 3 and now - _zstate["last_try"] < 3.0:
            return False
        _zstate["last_try"] = now

        force_topmost(hwnd, restack=True)
        tb = _taskbar_covering(hwnd)
        if tb:
            _zstate["fails"] += 1
            _diag_conflict(hwnd, tb, _zstate["fails"])
        else:
            _zstate["fails"] = 0
        return True
    except Exception:
        logging.exception("ensure_on_top falló")
    return False

class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", _RECT),
                ("rcWork", _RECT), ("dwFlags", ctypes.c_ulong)]

MONITOR_DEFAULTTONEAREST = 2

try:
    user32.MonitorFromRect.argtypes = [ctypes.POINTER(_RECT), ctypes.c_ulong]
    user32.MonitorFromRect.restype  = ctypes.c_void_p
    user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_MONITORINFO)]
    user32.GetMonitorInfoW.restype  = ctypes.c_int
except Exception:
    pass

def _work_area_for(x, y, w, h):
    """
    Area de trabajo (monitor SIN la barra de tareas) del monitor donde esta
    el dash: (izq, arr, der, aba), o None si no se pudo leer.
    """
    try:
        r    = _RECT(x, y, x + w, y + h)
        hmon = user32.MonitorFromRect(ctypes.byref(r), MONITOR_DEFAULTTONEAREST)
        if not hmon:
            return None
        mi        = _MONITORINFO()
        mi.cbSize = ctypes.sizeof(_MONITORINFO)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            a = mi.rcWork
            return (a.left, a.top, a.right, a.bottom)
    except Exception:
        logging.exception("_work_area_for falló")
    return None

def clamp_to_work_area(x, y, w, h, gap=2):
    """
    Mueve (x, y) lo minimo necesario para que el dash quede dentro del area
    de trabajo, es decir, pegado a la barra de tareas pero sin taparse.
    Funciona con la barra abajo, arriba o a los lados, y en cualquier monitor.
    """
    wa = _work_area_for(x, y, w, h)
    if not wa:
        return x, y
    izq, arr, der, aba = wa
    nx = max(izq, min(x, der - w))
    ny = max(arr, min(y, aba - h - gap))
    return nx, ny

def set_toolwindow(hwnd):
    """
    Ventana de herramientas, sin botón en la barra de tareas y NO activable:
    al hacer clic sobre el dash Windows no le da el foco, así que la barra
    de tareas no se reordena por encima de él.
    """
    try:
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(
            hwnd, GWL_EXSTYLE,
            (style | WS_EX_TOOLWINDOW | WS_EX_LAYERED | WS_EX_NOACTIVATE)
            & ~WS_EX_APPWINDOW,
        )
        # Aplica el cambio de estilo extendido sin mover ni activar
        user32.SetWindowPos(
            hwnd, 0, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER
            | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
    except Exception:
        logging.exception("set_toolwindow falló")

def set_window_alpha(hwnd, alpha_0_255):
    """Transparencia real del fondo vía WS_EX_LAYERED + LWA_ALPHA."""
    try:
        user32.SetLayeredWindowAttributes(hwnd, 0, int(alpha_0_255), LWA_ALPHA)
    except Exception:
        logging.exception("set_window_alpha falló")

# ══════════════════════════════════════════════════════════
#  PERSISTENCIA
# ══════════════════════════════════════════════════════════
def _leer_json(ruta):
    with open(ruta, "r", encoding="utf-8") as f:
        d = json.load(f)
    if not isinstance(d, dict) or not d:
        raise ValueError("config vacía")
    return d

def load_config():
    """
    Lee la configuración. Si el archivo está a medias (otra copia lo está
    escribiendo justo ahora) reintenta y, si sigue mal, usa la última copia
    buena (.bak). Antes, un archivo a medias devolvía {} y el dash arrancaba
    con TODAS las secciones encendidas y luego sobrescribía tus ajustes.
    """
    if not os.path.exists(CONFIG_FILE) and not os.path.exists(CONFIG_FILE + ".bak"):
        return {}
    for intento in range(6):
        try:
            return _leer_json(CONFIG_FILE)
        except Exception:
            time.sleep(0.1)
    try:
        d = _leer_json(CONFIG_FILE + ".bak")
        logging.warning("Config principal ilegible: se usa la última copia buena (.bak)")
        return d
    except Exception:
        logging.warning("No se pudo leer la configuración: se usan valores por defecto")
        return {}

def save_config(cfg):
    """Guardado atómico: escribe a un temporal y lo reemplaza (nunca queda a medias)."""
    tmp = f"{CONFIG_FILE}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        try:                                     # última copia buena
            with open(tmp, "rb") as a, open(CONFIG_FILE + ".bak", "wb") as b:
                b.write(a.read())
        except Exception:
            pass
        for intento in range(5):                 # en Windows puede estar abierto por otra copia
            try:
                os.replace(tmp, CONFIG_FILE)
                return
            except PermissionError:
                time.sleep(0.05)
        os.replace(tmp, CONFIG_FILE)
    except Exception:
        logging.exception("save_config falló")
        try:
            os.remove(tmp)
        except Exception:
            pass

# ══════════════════════════════════════════════════════════
#  LECTURA DE MÉTRICAS — DISCO Y VRAM CORREGIDOS
# ══════════════════════════════════════════════════════════
_LAST_DISK = None

def read_gpu():
    """
    Lee GPU load y memoria de vídeo.
    VRAM: GPUtil devuelve memoryUsed/memoryTotal en MB ya listos.
    Se valida que total > 0 antes de calcular el porcentaje.
    """
    try:
        gpus = GPUtil.getGPUs()
        if not gpus:
            return None
        g = gpus[0]
        total = int(g.memoryTotal or 0)
        used  = int(g.memoryUsed  or 0)
        # Clampar para evitar >100 % por imprecisiones del driver
        pct_vram = int(min(used / max(total, 1) * 100, 100))
        return {
            "usage":      int(min((g.load or 0) * 100, 100)),
            "vram_pct":   pct_vram,
            "vram_used":  used,
            "vram_total": total,
            "temp":       getattr(g, "temperature", None),
        }
    except Exception:
        logging.exception("read_gpu falló")
        return None

def read_cpu():
    try:
        return int(psutil.cpu_percent(interval=None))
    except Exception:
        return 0

def read_ram():
    try:
        m = psutil.virtual_memory()
        return int(m.percent), int(m.used // 1024**2), int(m.total // 1024**2)
    except Exception:
        return 0, 0, 0

def read_disk():
    """
    Lectura robusta del disco del sistema.
    Estrategia en cascada:
      1. Detectar la unidad donde vive el ejecutable (C: en 99 % de casos).
      2. Si falla, intentar C:\\ directamente.
      3. Si falla, iterar particiones reales (físicas, no virtuales).
      4. Devolver (pct, used_gb, total_gb, etiqueta_unidad).
    Registra en log qué punto de montaje usa para facilitar depuración.
    """
    mount = None
    label = "C:"

    # 1. Unidad del ejecutable
    try:
        drive = os.path.splitdrive(
            sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__)
        )[0]
        if drive:
            mount = drive + "\\"
            label = drive
    except Exception:
        pass

    # 2. Fallback C:\\
    if not mount:
        try:
            psutil.disk_usage("C:\\")
            mount = "C:\\"
            label = "C:"
        except Exception:
            pass

    # 3. Primera partición física válida
    if not mount:
        try:
            for p in psutil.disk_partitions(all=False):
                if not p.mountpoint:
                    continue
                try:
                    psutil.disk_usage(p.mountpoint)
                    mount = p.mountpoint
                    label = p.device.rstrip("\\") or p.mountpoint
                    break
                except Exception:
                    continue
        except Exception:
            pass

    if not mount:
        logging.warning("read_disk: no se encontró punto de montaje válido")
        return 0, 0.0, 0.0, "?"

    try:
        u   = psutil.disk_usage(mount)
        pct = int(u.percent)
        used_gb  = round(u.used  / 1024**3, 1)
        total_gb = round(u.total / 1024**3, 1)
        global _LAST_DISK
        _firma = (mount, pct, used_gb, total_gb)
        if _firma != _LAST_DISK:
            logging.debug("read_disk: mount=%s pct=%d used=%.1fGB total=%.1fGB",
                          mount, pct, used_gb, total_gb)
            _LAST_DISK = _firma
        return pct, used_gb, total_gb, label
    except Exception:
        logging.exception("read_disk: disk_usage(%s) falló", mount)
        return 0, 0.0, 0.0, label

# ══════════════════════════════════════════════════════════
#  ICONO DE BANDEJA
# ══════════════════════════════════════════════════════════
tray_icon      = None
tray_icon_lock = threading.Lock()

def _make_tray_image(size=64):
    try:
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        d   = ImageDraw.Draw(img)
        d.ellipse([4, 4, size-4, size-4], fill=(30, 30, 30, 230))
        # Arco decorativo
        d.arc([10, 10, size-10, size-10], start=-220, end=40,
              fill=(168, 85, 247), width=4)
        font = None
        try:
            font = ImageFont.truetype("seguisb.ttf", int(size * 0.28))
        except Exception:
            pass
        if font is None:
            font = ImageFont.load_default()
        try:
            bb = d.textbbox((0, 0), "SYS", font=font)
            w, h = bb[2]-bb[0], bb[3]-bb[1]
        except Exception:
            w, h = size//3, size//4
        d.text(((size-w)/2, (size-h)/2), "SYS", font=font,
               fill=(220, 220, 220, 255))
        return img
    except Exception:
        return Image.new("RGBA", (size, size), (30, 30, 30, 255))

def update_tray_tooltip(text):
    global tray_icon
    with tray_icon_lock:
        if tray_icon:
            try:
                tray_icon.title = text
            except Exception:
                pass

# ══════════════════════════════════════════════════════════
#  HELPERS DE DIBUJO
# ══════════════════════════════════════════════════════════
def _hex_to_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))

def _blend(color_hex, pct):
    """Interpola entre gris oscuro y el color según porcentaje."""
    r, g, b = _hex_to_rgb(color_hex)
    t = pct / 100
    rr = int(42 + (r - 42) * t)
    gg = int(42 + (g - 42) * t)
    bb = int(42 + (b - 42) * t)
    return f"#{rr:02x}{gg:02x}{bb:02x}"

def draw_arc_on_canvas(canvas, cx, cy, r, pct, color,
                       track=TRACK_COLOR, width=3):
    """
    Dibuja un arco de progreso circular.
    Arco de fondo (track) completo, arco de progreso encima.
    Tk Canvas no soporta arcos con ancho, se simulan con
    múltiples óvalos desplazados (técnica outline-only).
    """
    x0, y0 = cx - r, cy - r
    x1, y1 = cx + r, cy + r
    # Track completo
    canvas.create_arc(x0, y0, x1, y1, start=90, extent=-360,
                      outline=track, width=width, style="arc")
    # Arco de progreso
    extent = -int(360 * max(0, min(pct, 100)) / 100)
    if extent != 0:
        canvas.create_arc(x0, y0, x1, y1, start=90, extent=extent,
                          outline=color, width=width, style="arc",
                          tags=("arc",))

def draw_bar_on_canvas(canvas, x0, y0, x1, y1, pct, color,
                       track=TRACK_COLOR, radius=3):
    """Barra horizontal con esquinas redondeadas (simuladas con óvalo)."""
    # Track
    canvas.create_rectangle(x0, y0, x1, y1, fill=track, outline="",
                             tags=("bar_track",))
    # Fill
    fill_w = int((x1 - x0) * max(0, min(pct, 100)) / 100)
    if fill_w > 0:
        canvas.create_rectangle(x0, y0, x0 + fill_w, y1,
                                 fill=color, outline="",
                                 tags=("bar_fill",))

# ══════════════════════════════════════════════════════════
#  INICIO AUTOMÁTICO CON WINDOWS (HKCU\\...\\Run, sin permisos de administrador)
# ══════════════════════════════════════════════════════════
_RUN_KEY  = r"Software\Microsoft\Windows\CurrentVersion\Run"
_RUN_NAME = "GPUViewX"

def _autostart_command():
    """Comando que Windows ejecutará al iniciar sesión."""
    if _FROZEN:
        return f'"{sys.executable}"'
    py = sys.executable
    pyw = os.path.join(os.path.dirname(py), "pythonw.exe")
    if os.path.exists(pyw):
        py = pyw
    return f'"{py}" "{os.path.abspath(sys.argv[0])}"'

def autostart_enabled():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
            winreg.QueryValueEx(k, _RUN_NAME)
        return True
    except Exception:
        return False

def set_autostart(on):
    """Activa o desactiva el inicio con Windows. Devuelve True si quedó aplicado."""
    try:
        import winreg
        if on:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
                winreg.SetValueEx(k, _RUN_NAME, 0, winreg.REG_SZ, _autostart_command())
        else:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
                    winreg.DeleteValue(k, _RUN_NAME)
            except FileNotFoundError:
                pass
        logging.info("Inicio con Windows -> %s", on)
        return True
    except Exception:
        logging.exception("No se pudo cambiar el inicio con Windows")
        return False

# ══════════════════════════════════════════════════════════
#  MONITOR BAR
# ══════════════════════════════════════════════════════════
PDH_FMT_DOUBLE = 0x00000200
PDH_MORE_DATA  = 0x800007D2

class _PDH_VALUE(ctypes.Structure):
    _fields_ = [("CStatus", ctypes.c_ulong), ("doubleValue", ctypes.c_double)]

class _PDH_ITEM(ctypes.Structure):
    _fields_ = [("szName", ctypes.c_wchar_p), ("FmtValue", _PDH_VALUE)]

class CpuTempReader:
    """
    Temperatura del equipo SIN permisos de administrador, con los contadores
    'Thermal Zone Information' de Windows (PDH). Devuelve la zona termica mas
    alta con lectura valida; si el equipo no expone ninguna, read() devuelve
    None y el dash muestra '—'. Las zonas detectadas quedan en el log.
    """
    def __init__(self):
        self.ok       = False
        self._n       = 0
        self._firma   = None
        self._query   = ctypes.c_void_p()
        self._counter = ctypes.c_void_p()
        try:
            self._pdh = ctypes.windll.pdh
            if self._pdh.PdhOpenQueryW(None, ctypes.c_void_p(0), ctypes.byref(self._query)) != 0:
                logging.warning("Temp CPU: PdhOpenQueryW falló")
                return
            ruta = r"\Thermal Zone Information(*)\Temperature"
            r = self._pdh.PdhAddEnglishCounterW(
                self._query, ruta, ctypes.c_void_p(0), ctypes.byref(self._counter))
            if r != 0:
                logging.warning("Temp CPU: contador no disponible (0x%08X)", r & 0xFFFFFFFF)
                return
            self._pdh.PdhCollectQueryData(self._query)
            self.ok = True
        except Exception:
            logging.exception("CpuTempReader: init falló")

    def read(self):
        """Temperatura en °C (la zona mas alta valida) o None."""
        if not self.ok:
            return None
        try:
            pdh   = self._pdh
            pdh.PdhCollectQueryData(self._query)
            size  = ctypes.c_ulong(0)
            count = ctypes.c_ulong(0)
            r = pdh.PdhGetFormattedCounterArrayW(
                self._counter, PDH_FMT_DOUBLE, ctypes.byref(size), ctypes.byref(count), None)
            if (r & 0xFFFFFFFF) != PDH_MORE_DATA or size.value == 0:
                return None
            buf = ctypes.create_string_buffer(size.value)
            r = pdh.PdhGetFormattedCounterArrayW(
                self._counter, PDH_FMT_DOUBLE, ctypes.byref(size), ctypes.byref(count), buf)
            if r != 0:
                return None
            items = ctypes.cast(buf, ctypes.POINTER(_PDH_ITEM))
            zonas = {}
            for i in range(count.value):
                it = items[i]
                if it.FmtValue.CStatus in (0, 1):          # dato valido / nuevo
                    zonas[it.szName or f"zona{i}"] = round(it.FmtValue.doubleValue - 273.15, 1)
            validas = [t for t in zonas.values() if 10.0 <= t <= 125.0]

            self._n += 1
            firma = tuple(sorted(zonas))
            if firma != self._firma or self._n % 300 == 0:
                self._firma = firma
                logging.info("Zonas térmicas (°C): %s", zonas)
            # Para saber si la zona REALMENTE varía con la carga: se anota cuando
            # cambia >= 2 °C respecto a la última anotación (máx. 1 vez cada 5 s).
            mx = max(validas) if validas else None
            ahora = time.time()
            if mx is not None and (getattr(self, "_ult_t", None) is None or
                    (abs(mx - self._ult_v) >= 2.0 and ahora - self._ult_t >= 5.0)):
                logging.info("Temp CPU cambio: %.1f °C", mx)
                self._ult_v, self._ult_t = mx, ahora
            return mx
        except Exception:
            logging.exception("CpuTempReader.read falló")
            return None

class DiskActivityReader:
    """
    Actividad del disco igual que el Administrador de tareas: 100 - '% Idle Time'
    del contador PhysicalDisk (PDH). Con varios discos toma el mas ocupado, como
    hace el Administrador de tareas. Si PDH falla, read() devuelve None.
    (Antes el dash mostraba el espacio OCUPADO de C:, que es otra cosa.)
    """
    def __init__(self):
        self.ok       = False
        self._query   = ctypes.c_void_p()
        self._counter = ctypes.c_void_p()
        try:
            self._pdh = ctypes.windll.pdh
            if self._pdh.PdhOpenQueryW(None, ctypes.c_void_p(0), ctypes.byref(self._query)) != 0:
                logging.warning("Actividad disco: PdhOpenQueryW falló")
                return
            ruta = r"\PhysicalDisk(*)\% Idle Time"
            r = self._pdh.PdhAddEnglishCounterW(
                self._query, ruta, ctypes.c_void_p(0), ctypes.byref(self._counter))
            if r != 0:
                logging.warning("Actividad disco: contador no disponible (0x%08X)", r & 0xFFFFFFFF)
                return
            self._pdh.PdhCollectQueryData(self._query)
            self.ok = True
        except Exception:
            logging.exception("DiskActivityReader: init falló")

    def read(self):
        """Actividad en % (0-100) del disco mas ocupado, o None."""
        if not self.ok:
            return None
        try:
            pdh   = self._pdh
            pdh.PdhCollectQueryData(self._query)
            size  = ctypes.c_ulong(0)
            count = ctypes.c_ulong(0)
            r = pdh.PdhGetFormattedCounterArrayW(
                self._counter, PDH_FMT_DOUBLE, ctypes.byref(size), ctypes.byref(count), None)
            if (r & 0xFFFFFFFF) != PDH_MORE_DATA or size.value == 0:
                return None
            buf = ctypes.create_string_buffer(size.value)
            r = pdh.PdhGetFormattedCounterArrayW(
                self._counter, PDH_FMT_DOUBLE, ctypes.byref(size), ctypes.byref(count), buf)
            if r != 0:
                return None
            items = ctypes.cast(buf, ctypes.POINTER(_PDH_ITEM))
            activos = []
            for i in range(count.value):
                it = items[i]
                if it.FmtValue.CStatus in (0, 1):
                    activos.append(100.0 - it.FmtValue.doubleValue)
            if not activos:
                return None
            return int(round(max(0.0, min(100.0, max(activos)))))
        except Exception:
            logging.exception("DiskActivityReader.read falló")
            return None

class CpuUtilityReader:
    """
    Uso de CPU igual que el Administrador de tareas: contador PDH
    '\\Processor Information(_Total)\\% Processor Utility' (el uso ponderado por
    frecuencia; con turbo puede ser mayor que el '% de tiempo ocupado' de psutil,
    por eso antes el dash marcaba menos). Se limita a 100 como el Administrador.
    Si el contador no existe, read() devuelve None y se usa psutil.
    """
    def __init__(self):
        self.ok       = False
        self._query   = ctypes.c_void_p()
        self._counter = ctypes.c_void_p()
        try:
            self._pdh = ctypes.windll.pdh
            if self._pdh.PdhOpenQueryW(None, ctypes.c_void_p(0), ctypes.byref(self._query)) != 0:
                logging.warning("Uso CPU: PdhOpenQueryW falló")
                return
            ruta = r"\Processor Information(_Total)\% Processor Utility"
            r = self._pdh.PdhAddEnglishCounterW(
                self._query, ruta, ctypes.c_void_p(0), ctypes.byref(self._counter))
            if r != 0:
                logging.warning("Uso CPU: contador no disponible (0x%08X); uso psutil", r & 0xFFFFFFFF)
                return
            self._pdh.PdhCollectQueryData(self._query)
            self.ok = True
            logging.info("Uso CPU: leyendo 'Processor Utility' (igual que el Administrador de tareas)")
        except Exception:
            logging.exception("CpuUtilityReader: init falló")

    def read(self):
        """Uso de CPU en % (0-100) o None."""
        if not self.ok:
            return None
        try:
            self._pdh.PdhCollectQueryData(self._query)
            val = _PDH_VALUE()
            r = self._pdh.PdhGetFormattedCounterValue(
                self._counter, PDH_FMT_DOUBLE, None, ctypes.byref(val))
            if r != 0 or val.CStatus not in (0, 1):
                return None
            return int(round(max(0.0, min(100.0, val.doubleValue))))
        except Exception:
            logging.exception("CpuUtilityReader.read falló; se desactiva y se usa psutil")
            self.ok = False                 # no repetir el error cada segundo
            return None

def _pdh_array(pdh, counter):
    """Lee un contador con varias instancias (PDH) -> {nombre_instancia: valor_double}."""
    size  = ctypes.c_ulong(0)
    count = ctypes.c_ulong(0)
    r = pdh.PdhGetFormattedCounterArrayW(
        counter, PDH_FMT_DOUBLE, ctypes.byref(size), ctypes.byref(count), None)
    if (r & 0xFFFFFFFF) != PDH_MORE_DATA or size.value == 0:
        return {}
    buf = ctypes.create_string_buffer(size.value)
    r = pdh.PdhGetFormattedCounterArrayW(
        counter, PDH_FMT_DOUBLE, ctypes.byref(size), ctypes.byref(count), buf)
    if r != 0:
        return {}
    items = ctypes.cast(buf, ctypes.POINTER(_PDH_ITEM))
    out = {}
    for i in range(count.value):
        it = items[i]
        if it.FmtValue.CStatus in (0, 1):
            out[it.szName or f"if{i}"] = it.FmtValue.doubleValue
    return out

def _fmt_bps(bps):
    """Bits/s -> texto corto: 850K, 1.2M, 0K."""
    if bps >= 1e6:
        v = bps / 1e6
        return f"{v:.1f}M" if v < 10 else f"{v:.0f}M"
    return f"{bps / 1e3:.0f}K"

class NetReader:
    """
    Red como el Administrador de tareas: % de uso del adaptador MAS ocupado
    = (bytes recibidos + enviados por segundo) * 8 / ancho de banda del enlace.
    Contadores PDH 'Network Interface'. Ignora loopback y adaptadores
    virtuales de tunel. read() -> (pct, bajada_bps, subida_bps) o None.
    """
    IGNORAR = ("loopback", "isatap", "teredo", "6to4", "pseudo")

    def __init__(self):
        self.ok     = False
        self._query = ctypes.c_void_p()
        self._c     = {}
        self._log   = None
        try:
            self._pdh = ctypes.windll.pdh
            if self._pdh.PdhOpenQueryW(None, ctypes.c_void_p(0), ctypes.byref(self._query)) != 0:
                logging.warning("Red: PdhOpenQueryW falló")
                return
            rutas = {
                "bw": r"\Network Interface(*)\Current Bandwidth",
                "rx": r"\Network Interface(*)\Bytes Received/sec",
                "tx": r"\Network Interface(*)\Bytes Sent/sec",
            }
            for clave, ruta in rutas.items():
                h = ctypes.c_void_p()
                r = self._pdh.PdhAddEnglishCounterW(
                    self._query, ruta, ctypes.c_void_p(0), ctypes.byref(h))
                if r != 0:
                    logging.warning("Red: contador %s no disponible (0x%08X)", clave, r & 0xFFFFFFFF)
                    return
                self._c[clave] = h
            self._pdh.PdhCollectQueryData(self._query)
            self.ok = True
        except Exception:
            logging.exception("NetReader: init falló")

    def read(self):
        if not self.ok:
            return None
        try:
            pdh = self._pdh
            pdh.PdhCollectQueryData(self._query)
            bw = _pdh_array(pdh, self._c["bw"])
            rx = _pdh_array(pdh, self._c["rx"])
            tx = _pdh_array(pdh, self._c["tx"])
            mejor, bajada, subida = 0.0, 0.0, 0.0
            usadas = []
            for nombre, ancho in bw.items():
                if ancho <= 0 or any(x in nombre.lower() for x in self.IGNORAR):
                    continue
                r_, t_ = rx.get(nombre, 0.0), tx.get(nombre, 0.0)
                usadas.append(nombre)
                bajada += r_ * 8
                subida += t_ * 8
                mejor = max(mejor, (r_ + t_) * 8 / ancho * 100.0)
            firma = tuple(sorted(usadas))
            if firma != self._log:
                self._log = firma
                logging.info("Red: adaptadores medidos: %s", list(firma))
            return int(round(min(100.0, mejor))), bajada, subida
        except Exception:
            logging.exception("NetReader.read falló; se desactiva")
            self.ok = False
            return None

LHM_URL = "http://127.0.0.1:8085/data.json"

class LhmTempReader:
    """
    Temperatura REAL de la CPU leida de LibreHardwareMonitor (servidor web local:
    Options -> Remote Web Server -> Run, puerto 8085). Toma 'CPU Package'; si no
    existe, 'Core Max'. Si LibreHardwareMonitor no esta abierto devuelve None y el
    dash usa la zona ACPI. Tras un fallo reintenta cada 15 s (no frena el bucle).
    """
    REINTENTO = 15.0

    def __init__(self):
        self._next   = 0.0
        self._fuente = None

    @staticmethod
    def _valor(txt):
        """'95,0 °C' o '95.0 °C' -> 95.0"""
        m = re.search(r"[-+]?\d+(?:[.,]\d+)?", txt or "")
        return float(m.group(0).replace(",", ".")) if m else None

    def _buscar(self, nodo, en_cpu, hallados):
        en_cpu = en_cpu or ("cpu" in str(nodo.get("ImageURL", "")).lower())
        txt = str(nodo.get("Text", ""))
        val = str(nodo.get("Value", ""))
        if en_cpu and "°C" in val and not nodo.get("Children"):
            v = self._valor(val)
            if v is not None:
                hallados[txt] = v
        for h in nodo.get("Children", []) or []:
            self._buscar(h, en_cpu, hallados)

    def read(self):
        """Temperatura de CPU en °C o None si LibreHardwareMonitor no responde."""
        ahora = time.time()
        if ahora < self._next:
            return None
        try:
            import urllib.request
            with urllib.request.urlopen(LHM_URL, timeout=0.6) as r:
                datos = json.loads(r.read().decode("utf-8", "replace"))
            hallados = {}
            self._buscar(datos, False, hallados)
            for clave in ("CPU Package", "Core Max"):
                if clave in hallados and 10.0 <= hallados[clave] <= 125.0:
                    if self._fuente != clave:
                        self._fuente = clave
                        logging.info("Temp CPU: leyendo '%s' desde LibreHardwareMonitor", clave)
                    return hallados[clave]
            nucleos = [v for k, v in hallados.items()
                       if "distance" not in k.lower() and 10.0 <= v <= 125.0]
            if nucleos:
                if self._fuente != "max-nucleos":
                    self._fuente = "max-nucleos"
                    logging.info("Temp CPU: usando el maximo de los nucleos (LibreHardwareMonitor)")
                return max(nucleos)
            self._next = ahora + self.REINTENTO
            return None
        except Exception:
            if self._fuente != "sin-lhm":
                self._fuente = "sin-lhm"
                logging.info("Temp CPU: LibreHardwareMonitor no responde en %s; uso la zona ACPI", LHM_URL)
            self._next = ahora + self.REINTENTO
            return None

class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

class StyledMenu:
    """
    Menu contextual moderno: una tarjeta con chips de color, selectores
    segmentados e interruptores. Sigue el tema claro/oscuro, aparece con un
    pequeño fundido y se cierra al hacer clic fuera o con Esc.
    """
    WIDTH = 380
    F     = "Segoe UI"

    def __init__(self, bar):
        self.bar     = bar
        self.root    = bar.root
        self.win     = None
        self.card    = None
        self.anchor  = (0, 0, 0, 0)
        self._poll   = None
        self._opened = 0.0
        self._closed = 0.0

    # ── ciclo de vida ─────────────────────────────────────

    def toggle(self, anchor):
        if self.win is not None:
            self.close()
        elif time.time() - self._closed > 0.35:      # evita reabrir con el mismo clic
            self.show(anchor)

    def show(self, anchor):
        self.close()
        self.anchor = anchor
        win = tk.Toplevel(self.root)
        self.win = win
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=MENU["border"])
        self.card = tk.Frame(win, bg=MENU["bg"])
        self.card.pack(fill="both", expand=True, padx=1, pady=1)
        self._build()
        self._place()
        win.attributes("-alpha", 0.0)
        win.deiconify()
        self._round_corners()
        self._fade(0)
        self._opened = time.time()
        win.bind("<Escape>", lambda e: self.close())
        try:
            win.focus_force()
        except Exception:
            pass
        self._poll_outside()

    def close(self):
        if self._poll is not None:
            try:
                self.root.after_cancel(self._poll)
            except Exception:
                pass
            self._poll = None
        if self.win is not None:
            try:
                self.win.destroy()
            except Exception:
                pass
            self.win     = None
            self._closed = time.time()

    def refresh(self):
        """Reconstruye el contenido tras cambiar un ajuste o el tema."""
        if self.win is None:
            return
        try:
            self.anchor = self.bar._anchor_rect()
            self.win.configure(bg=MENU["border"])
            self.card.configure(bg=MENU["bg"])
            self._build()
            self._place()
        except Exception:
            logging.exception("StyledMenu.refresh falló")

    # ── ventana ───────────────────────────────────────────

    def _place(self):
        win = self.win
        win.update_idletasks()
        w = max(self.WIDTH, win.winfo_reqwidth())
        h = win.winfo_reqheight()
        izq, arr, der, aba = self.anchor
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        x = max(8, min(der - w, sw - w - 8))          # alineado al borde derecho del dash
        y = arr - h - 10                              # justo encima del dash
        if y < 8:
            y = min(aba + 10, sh - h - 8)
        win.geometry(f"{w}x{h}+{int(x)}+{int(y)}")

    def _fade(self, i):
        if self.win is None:
            return
        pasos = 6
        try:
            self.win.attributes("-alpha", min(1.0, (i + 1) / pasos))
        except Exception:
            return
        if i + 1 < pasos:
            self.root.after(16, lambda: self._fade(i + 1))

    def _round_corners(self):
        """Esquinas redondeadas en Windows 11 (en Windows 10 se ignora)."""
        try:
            self.win.update_idletasks()
            hwnd = int(self.win.frame(), 16)
            pref = ctypes.c_int(2)                    # DWMWCP_ROUND
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), 4)
        except Exception:
            pass

    def _poll_outside(self):
        """Cierra el menu si se hace clic (izq. o der.) fuera de el."""
        if self.win is None:
            return
        try:
            if time.time() - self._opened > 0.25:
                down = (user32.GetAsyncKeyState(0x01) | user32.GetAsyncKeyState(0x02)) & 0x8000
                if down:
                    pt = _POINT()
                    user32.GetCursorPos(ctypes.byref(pt))
                    x0, y0 = self.win.winfo_rootx(), self.win.winfo_rooty()
                    if not (x0 <= pt.x < x0 + self.win.winfo_width()
                            and y0 <= pt.y < y0 + self.win.winfo_height()):
                        self.close()
                        return
        except Exception:
            pass
        self._poll = self.root.after(40, self._poll_outside)

    # ── contenido ─────────────────────────────────────────

    def _act(self, fn, *args):
        """Ejecuta una accion y reconstruye el menu para reflejar el nuevo estado."""
        try:
            fn(*args)
        except Exception:
            logging.exception("Acción del menú falló")
        self.root.after_idle(self.refresh)

    def _close_then(self, fn):
        self.close()
        try:
            fn()
        except Exception:
            logging.exception("Acción del menú falló")

    def _build(self):
        for w in self.card.winfo_children():
            w.destroy()
        bar, m, F = self.bar, MENU, self.F

        # Encabezado
        head = tk.Frame(self.card, bg=m["bg"])
        head.pack(fill="x", padx=14, pady=(13, 2))
        tk.Label(head, text="Monitor del sistema", font=(F, 11, "bold"),
                 fg=m["text"], bg=m["bg"]).pack(side="left")
        estado = "Incrustado" if bar._embedded else "Flotante"
        tk.Label(head, text=estado, font=(F, 8), fg=m["dim"],
                 bg=m["bg"]).pack(side="right")

        self._header("SECCIONES VISIBLES")
        self._chips(bar.ALL_LABELS, bar.visible_sections, bar._toggle_section)

        self._header("GRÁFICO", "activo = barra  ·  apagado = solo %")
        self._chips(bar.ALL_LABELS, bar.bar_mode, bar.toggle_bar_mode)

        self._header("TRANSPARENCIA")
        valores = [("25%", 64), ("40%", 102), ("55%", 140),
                   ("70%", 178), ("85%", 217), ("100%", 255)]
        actual  = min(valores, key=lambda t: abs(t[1] - bar.alpha))[1]
        self._segmented(valores, actual, bar.set_alpha)

        self._row_segmented("ORIENTACIÓN",
                            [("Horizontal", "horizontal"), ("Vertical", "vertical")],
                            bar.orientation, bar.set_orientation)
        self._row_segmented("TEMA",
                            [("Auto", "auto"), ("Claro", "light"), ("Oscuro", "dark")],
                            bar.theme_mode, bar.set_theme_mode)

        self._separator()
        self._switch_row("Incrustar en la barra de tareas", "reinicia el dash",
                         bar.embed_taskbar, bar.toggle_embed)
        self._switch_row("No tapar la barra", "cuando va flotante",
                         bar.snap_workarea, bar.toggle_snap)
        self._switch_row("Iniciar con Windows", "al iniciar sesión",
                         autostart_enabled(), bar.toggle_autostart)
        self._separator()

        foot = tk.Frame(self.card, bg=m["bg"])
        foot.pack(fill="x", padx=12, pady=(0, 12))
        self._button(foot, "Mostrar / Ocultar", bar.toggle_visibility, False)
        self._button(foot, "Acerca de", bar.show_about, False)
        self._button(foot, "Salir", bar.stop, True)

    def _header(self, texto, pista=None):
        m = MENU
        fila = tk.Frame(self.card, bg=m["bg"])
        fila.pack(fill="x", padx=14, pady=(9, 0))
        tk.Label(fila, text=texto, font=(self.F, 7, "bold"),
                 fg=m["dim"], bg=m["bg"]).pack(side="left")
        if pista:
            tk.Label(fila, text=pista, font=(self.F, 7),
                     fg=m["dim"], bg=m["bg"]).pack(side="right")

    def _separator(self):
        tk.Frame(self.card, bg=MENU["border"], height=1).pack(fill="x", padx=14, pady=9)

    def _chips(self, etiquetas, estado, accion):
        m = MENU
        fila = tk.Frame(self.card, bg=m["bg"])
        fila.pack(fill="x", padx=12, pady=(3, 2))
        for et in etiquetas:
            on = bool(estado.get(et, True))
            chip = tk.Label(fila, text=LABEL_TEXT.get(et, et), font=(self.F, 8, "bold"),
                            fg="#ffffff" if on else m["dim"],
                            bg=COLORS[et] if on else m["chip_off"],
                            pady=6, cursor="hand2")
            chip.pack(side="left", expand=True, fill="x", padx=2)
            chip.bind("<Button-1>", lambda e, et=et: self._act(accion, et))
            if not on:
                chip.bind("<Enter>", lambda e, w=chip: w.configure(bg=MENU["hover"]))
                chip.bind("<Leave>", lambda e, w=chip: w.configure(bg=MENU["chip_off"]))

    def _segmented(self, opciones, actual, accion, padre=None, lado=None):
        m = MENU
        if padre is None:
            marco = tk.Frame(self.card, bg=m["bg"])
            marco.pack(fill="x", padx=12, pady=(3, 2))
        else:
            marco = padre
        caja = tk.Frame(marco, bg=m["chip_off"])
        if lado:
            caja.pack(side=lado, fill="x", expand=True)
        else:
            caja.pack(fill="x", padx=2)
        for texto, valor in opciones:
            sel = (valor == actual)
            b = tk.Label(caja, text=texto,
                         font=(self.F, 8, "bold" if sel else "normal"),
                         fg="#ffffff" if sel else m["text"],
                         bg=m["accent"] if sel else m["chip_off"],
                         padx=6, pady=5, cursor="hand2")
            b.pack(side="left", expand=True, fill="x", padx=2, pady=2)
            b.bind("<Button-1>", lambda e, v=valor: self._act(accion, v))
            if not sel:
                b.bind("<Enter>", lambda e, w=b: w.configure(bg=MENU["hover"]))
                b.bind("<Leave>", lambda e, w=b: w.configure(bg=MENU["chip_off"]))

    def _row_segmented(self, titulo, opciones, actual, accion):
        m = MENU
        fila = tk.Frame(self.card, bg=m["bg"])
        fila.pack(fill="x", padx=12, pady=(9, 0))
        tk.Label(fila, text=titulo, font=(self.F, 7, "bold"), fg=m["dim"],
                 bg=m["bg"], width=12, anchor="w").pack(side="left", padx=(2, 0))
        self._segmented(opciones, actual, accion, padre=fila, lado="right")

    def _switch_row(self, texto, sub, valor, accion):
        m = MENU
        fila = tk.Frame(self.card, bg=m["bg"], cursor="hand2")
        fila.pack(fill="x", padx=14, pady=(4, 3))
        cuerpo = tk.Frame(fila, bg=m["bg"], cursor="hand2")
        cuerpo.pack(side="left")
        t1 = tk.Label(cuerpo, text=texto, font=(self.F, 9), fg=m["text"],
                      bg=m["bg"], anchor="w", cursor="hand2")
        t1.pack(anchor="w")
        t2 = tk.Label(cuerpo, text=sub, font=(self.F, 7), fg=m["dim"],
                      bg=m["bg"], anchor="w", cursor="hand2")
        t2.pack(anchor="w")
        sw = self._switch(fila, valor)
        sw.pack(side="right")
        for w in (fila, cuerpo, t1, t2, sw):
            w.bind("<Button-1>", lambda e: self._act(accion))

    def _switch(self, padre, encendido):
        m = MENU
        c = tk.Canvas(padre, width=38, height=20, bg=m["bg"],
                      highlightthickness=0, cursor="hand2")
        col = m["accent"] if encendido else m["switch_off"]
        c.create_oval(0, 0, 20, 20, fill=col, outline=col)
        c.create_oval(18, 0, 38, 20, fill=col, outline=col)
        c.create_rectangle(10, 0, 28, 20, fill=col, outline=col)
        x = 21 if encendido else 3
        c.create_oval(x, 3, x + 14, 17, fill="#ffffff", outline="#ffffff")
        return c

    def _button(self, padre, texto, accion, peligro):
        m = MENU
        fg_normal = m["danger"] if peligro else m["text"]
        b = tk.Label(padre, text=texto, font=(self.F, 9, "bold" if peligro else "normal"),
                     fg=fg_normal, bg=m["chip_off"], pady=7, cursor="hand2")
        b.pack(side="left", expand=True, fill="x", padx=2)
        b.bind("<Button-1>", lambda e: self._close_then(accion))
        b.bind("<Enter>", lambda e: b.configure(bg=m["danger"] if peligro else m["hover"],
                                                fg="#ffffff" if peligro else m["text"]))
        b.bind("<Leave>", lambda e: b.configure(bg=m["chip_off"], fg=fg_normal))

APP_TITLE     = "GPUViewX"
APP_VERSION   = __version__
APP_DEVELOPER = "Breismam Alfonso Rueda Díaz"
APP_HELPER    = "Claude (Anthropic)"
APP_COMPANY   = "XiuaElectronics S.A.S."
APP_YEAR      = "2026"
APP_LINK      = ""      # opcional: pon aqui tu sitio web (ej. "https://tusitio.com"); vacio = no se muestra

class AboutDialog:
    """Ventana 'Acerca de': tarjeta con el mismo estilo del menu (tema claro/oscuro)."""
    WIDTH = 320
    F     = "Segoe UI"

    def __init__(self, root):
        self.root = root
        self.win  = None

    def close(self):
        if self.win is not None:
            try:
                self.win.destroy()
            except Exception:
                pass
            self.win = None

    def _abrir_enlace(self):
        try:
            import webbrowser
            webbrowser.open(APP_LINK)
        except Exception:
            logging.exception("No se pudo abrir el enlace")

    def show(self, anchor=None):
        self.close()
        m, F = MENU, self.F
        win = tk.Toplevel(self.root)
        self.win = win
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=m["border"])
        card = tk.Frame(win, bg=m["bg"])
        card.pack(fill="both", expand=True, padx=1, pady=1)

        # Franja de color con los colores de las secciones
        franja = tk.Frame(card, bg=m["bg"])
        franja.pack(fill="x")
        for et in ("GPU", "VRAM", "CPU", "RAM", "DISK", "NET", "TGPU", "TCPU"):
            tk.Frame(franja, bg=COLORS[et], height=4).pack(side="left", expand=True, fill="x")

        tk.Label(card, text=APP_TITLE, font=(F, 15, "bold"),
                 fg=m["text"], bg=m["bg"]).pack(pady=(18, 0))
        tk.Label(card, text=f"Versión {APP_VERSION}", font=(F, 9),
                 fg=m["dim"], bg=m["bg"]).pack(pady=(2, 0))
        tk.Label(card, text="GPU · VRAM · CPU · RAM · Disco · Temperaturas",
                 font=(F, 8), fg=m["dim"], bg=m["bg"]).pack(pady=(10, 0))

        tk.Frame(card, bg=m["border"], height=1).pack(fill="x", padx=24, pady=14)

        tk.Label(card, text="DESARROLLADO POR", font=(F, 7, "bold"),
                 fg=m["dim"], bg=m["bg"]).pack()
        tk.Label(card, text=APP_DEVELOPER, font=(F, 12, "bold"),
                 fg=m["accent"], bg=m["bg"]).pack(pady=(3, 0))
        tk.Label(card, text="con la ayuda de", font=(F, 8),
                 fg=m["dim"], bg=m["bg"]).pack(pady=(8, 0))
        tk.Label(card, text=APP_HELPER, font=(F, 10, "bold"),
                 fg=m["text"], bg=m["bg"]).pack(pady=(1, 0))

        tk.Frame(card, bg=m["border"], height=1).pack(fill="x", padx=24, pady=(14, 10))
        tk.Label(card, text=f"© {APP_YEAR} {APP_COMPANY}", font=(F, 8),
                 fg=m["dim"], bg=m["bg"]).pack()
        if APP_LINK:
            enlace = tk.Label(card, text=APP_LINK.replace("https://", "").replace("http://", ""),
                              font=(F, 8, "underline"), fg=m["accent"], bg=m["bg"],
                              cursor="hand2")
            enlace.pack(pady=(3, 0))
            enlace.bind("<Button-1>", lambda e: self._abrir_enlace())

        btn = tk.Label(card, text="Cerrar", font=(F, 9), fg=m["text"],
                       bg=m["chip_off"], pady=7, cursor="hand2")
        btn.pack(fill="x", padx=24, pady=(18, 18))
        btn.bind("<Button-1>", lambda e: self.close())
        btn.bind("<Enter>", lambda e: btn.configure(bg=m["hover"]))
        btn.bind("<Leave>", lambda e: btn.configure(bg=m["chip_off"]))
        win.bind("<Escape>", lambda e: self.close())

        # Centrada en la pantalla
        win.update_idletasks()
        w = max(self.WIDTH, win.winfo_reqwidth())
        h = win.winfo_reqheight()
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        win.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        win.deiconify()
        try:
            win.update_idletasks()
            hwnd = int(win.frame(), 16)
            pref = ctypes.c_int(2)                        # esquinas redondeadas (Win11)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), 4)
        except Exception:
            pass
        try:
            win.focus_force()
        except Exception:
            pass

class MonitorBar:
    ALL_LABELS = ["GPU", "VRAM", "CPU", "RAM", "DISK", "NET", "TGPU", "TCPU"]

    _ZONE_NONE   = 0
    _ZONE_RIGHT  = 1
    _ZONE_BOTTOM = 2
    _ZONE_TOP    = 3

    def __init__(self, root):
        self.root = root

        cfg = load_config()

        # ── Estado persistido ──────────────────────────────
        self.orientation = cfg.get("orientation", "horizontal")  # "horizontal" | "vertical"
        self.alpha       = int(cfg.get("alpha", 220))            # 0-255
        self.arc_mode    = cfg.get("arc_mode", True)             # True=arco, False=barra
        self.snap_workarea = bool(cfg.get("snap_workarea", True))   # no tapar la barra de tareas
        if int(cfg.get("cfg_version", 0)) < 2:
            self.embed_taskbar = True        # config antigua: incrustado por defecto
        else:
            self.embed_taskbar = bool(cfg.get("embed_taskbar", True))
        self._float_bar_h  = None            # alto del modo flotante (para guardarlo en el JSON)
        self._emb_max_h    = 44              # alto maximo cuando va incrustado
        self.theme_mode    = cfg.get("theme", "auto")      # auto | light | dark
        self.autostart_asked = bool(cfg.get("autostart_asked", False))
        if self.theme_mode not in ("auto", "light", "dark"):
            self.theme_mode = "auto"
        self._theme_name   = self._effective_theme()
        apply_theme(self._theme_name)
        self._embedded     = False
        self._tb_hwnd      = None
        self._embed_log    = None

        # Primera vez (sin config): todo encendido. Con config guardada se respeta
        # EXACTAMENTE lo elegido; una sección nueva que aparezca en una versión
        # futura arranca apagada (la activas tú desde el menú).
        _tiene_cfg  = bool(cfg.get("visible_sections"))
        default_vis = {l: (not _tiene_cfg) for l in self.ALL_LABELS}
        default_bar = {l: True for l in self.ALL_LABELS}
        self.visible_sections = {**default_vis, **cfg.get("visible_sections", {})}
        self.bar_mode         = {**default_bar, **cfg.get("bar_mode",         {})}
        logging.info("Config cargada: visibles=%s | con gráfico=%s",
                     [l for l in self.ALL_LABELS if self.visible_sections.get(l)],
                     [l for l in self.ALL_LABELS if self.bar_mode.get(l)])

        # ── Dimensiones iniciales ──────────────────────────
        self.screen_w, self.screen_h = get_screen_size()
        n_vis = max(1, sum(1 for l in self.ALL_LABELS
                           if self.visible_sections.get(l, True)))

        if self.orientation == "horizontal":
            default_w = n_vis * (ARC_SIZE + ARC_PAD * 2) + ARC_PAD
            default_h = ARC_SIZE + 22   # arco + etiqueta debajo
            self.width = int(cfg.get("width", default_w))
            self.bar_h = int(cfg.get("bar_h", default_h))
        else:
            default_w = 120
            default_h = n_vis * VERT_ROW_H + 8
            self.width = int(cfg.get("width", default_w))
            self.bar_h = int(cfg.get("bar_h", default_h))

        # Config antigua (sin las secciones de temperatura): agrandar el dash
        # y que las nuevas se dibujen como el resto (arco o solo texto).
        _cvis = cfg.get("visible_sections", {})
        _cbar = cfg.get("bar_mode", {})
        if _cbar:
            for _l in self.ALL_LABELS:
                if _l not in _cbar:
                    self.bar_mode[_l] = bool(_cbar.get("CPU", True))
        if _cvis and "width" in cfg and self.orientation == "horizontal":
            _nuevos = [l for l in self.ALL_LABELS if l not in _cvis]
            if _nuevos:
                _n_old = max(1, sum(1 for l, v in _cvis.items() if v))
                self.width = int(cfg["width"] / _n_old * n_vis)

        self.x = int(cfg.get("x", (self.screen_w - self.width) // 2))
        self.y = int(cfg.get("y", self.screen_h - self.bar_h - 4))

        # ── Ventana Tk ─────────────────────────────────────
        try:
            self.root.overrideredirect(True)
            if self.embed_taskbar:
                # Invisible hasta quedar incrustado: asi nunca aparece flotando
                self.root.attributes("-alpha", 0.0)
            self.root.attributes("-topmost", True)
            self.root.configure(bg=BG_HEX)
        except Exception:
            logging.exception("Error configurando ventana")

        self.root.update()
        self._hwnd = None
        try:
            raw    = int(self.root.frame(), 16)
            parent = user32.GetParent(raw)
            self._hwnd = parent if parent else raw
        except Exception:
            logging.exception("No se pudo obtener HWND")

        if self._hwnd:
            set_toolwindow(self._hwnd)
            force_topmost(self._hwnd)
            set_window_alpha(self._hwnd, 0 if self.embed_taskbar else self.alpha)

        if self._hwnd:
            logging.info(
                "Ventana del dash: hwnd=%s clase=%s banda=%s exstyle=0x%08X rect=%s",
                self._hwnd, _class_name(self._hwnd), _window_band(self._hwnd),
                user32.GetWindowLongW(self._hwnd, GWL_EXSTYLE) & 0xFFFFFFFF,
                _rect(self._hwnd),
            )

        self._apply_geometry()

        self.canvas = Canvas(
            self.root, width=self.width, height=self.bar_h,
            highlightthickness=0, bg=BG_HEX,
        )
        self.canvas.pack(fill="both", expand=True)

        # ── Estado interno ─────────────────────────────────
        self.visible         = True
        self._drag_x         = None
        self._drag_y         = None
        self._press_x        = None
        self._press_y        = None
        self._resize_zone    = self._ZONE_NONE
        self._resize_start_x = 0
        self._resize_start_y = 0
        self._resize_orig_w  = self.width
        self._resize_orig_h  = self.bar_h
        self._resize_orig_y  = self.y
        self._layout_lock    = threading.Lock()
        self._snap_tick      = 0
        self._last_updates   = {}
        self._menu_vis_vars  = {}
        self._menu_bar_vars  = {}

        # IDs canvas de elementos actualizables
        # {label: {"arc": id, "txt_pct": id, "txt_sub": id, "bar_fill": id}}
        self._elem = {}

        self.canvas.bind("<Motion>",          self._on_hover)
        self.canvas.bind("<ButtonPress-1>",   self._on_press)
        self.canvas.bind("<B1-Motion>",        self._on_motion)
        self.canvas.bind("<ButtonRelease-1>",  self._on_release)
        self.canvas.bind("<Double-Button-1>",  self._on_double_click)
        self.canvas.bind("<Button-3>",         self._on_right_click)

        # Reafirmar "siempre al frente" después de cualquier clic
        self.canvas.bind("<ButtonPress-1>",   lambda e: self._raise_burst(), add="+")
        self.canvas.bind("<ButtonRelease-1>", lambda e: self._raise_burst(), add="+")
        self.canvas.bind("<ButtonRelease-3>", lambda e: self._raise_burst(), add="+")

        self.draw_layout()

        self._stop = False
        threading.Thread(target=self._update_loop, daemon=True).start()
        self._schedule_topmost()
        self._schedule_theme()
        if self.embed_taskbar:
            self._start_embedded()
        self.root.after(2500, self._init_autostart)
        logging.info("MonitorBar init completo")

    # ── Topmost periódico ─────────────────────────────────

    def _schedule_topmost(self):
        if self._stop:
            return
        if self._hwnd and self.visible:
            if self._embedded:
                self._keep_embedded()
            else:
                if self._snap_tick % 4 == 0:
                    self._snap_workarea()
                self._snap_tick += 1
                ensure_on_top(self._hwnd)
        self.root.after(TOPMOST_INTERVAL, self._schedule_topmost)

    def _raise_burst(self):
        """
        Tras un clic, la barra de tareas puede reordenarse con un pequeño
        retraso. Se reafirma la posición varias veces en el siguiente medio
        segundo para que el dash no se quede atrás ni un instante.
        """
        for delay in (0, 40, 120, 300, 600):
            self.root.after(delay, self._ensure_top_now)

    def _ensure_top_now(self):
        if self._stop or not (self._hwnd and self.visible):
            return
        ensure_on_top(self._hwnd)

    def _snap_workarea(self):
        """
        Windows 11 no deja que ningun programa normal se ponga ENCIMA de la
        barra de tareas, asi que el dash se mantiene pegado justo ARRIBA de
        ella (dentro del area de trabajo). Se omite mientras se arrastra o
        redimensiona, y se aplica al soltar el clic.
        """
        if not self.snap_workarea or self._embedded:
            return False
        if self._drag_x is not None or self._resize_zone != self._ZONE_NONE:
            return False
        nx, ny = clamp_to_work_area(self.x, self.y, self.width, self.bar_h)
        if (nx, ny) == (self.x, self.y):
            return False
        self.x, self.y = nx, ny
        self._apply_geometry()
        self._persist()
        logging.info("Dash ajustado al area de trabajo -> (%d, %d)", nx, ny)
        return True

    def toggle_snap(self):
        """Activa/desactiva el anclaje sobre la barra de tareas."""
        try:
            self.snap_workarea = not self.snap_workarea
            if self.snap_workarea:
                self._snap_workarea()
            self._persist()
        except Exception:
            logging.exception("toggle_snap falló")

    def toggle_autostart(self):
        """Activa/desactiva el inicio con Windows."""
        try:
            set_autostart(not autostart_enabled())
            self.autostart_asked = True
            self._persist()
        except Exception:
            logging.exception("toggle_autostart falló")

    def _init_autostart(self):
        """Primera ejecución: pregunta si debe iniciar con Windows. Si ya está
        activado, solo actualiza la ruta (por si se movió el programa)."""
        try:
            if autostart_enabled():
                set_autostart(True)
                if not self.autostart_asked:
                    self.autostart_asked = True
                    self._persist()
                return
            if self.autostart_asked:
                return
            # YESNO | ICONQUESTION | SETFOREGROUND | TOPMOST
            r = ctypes.windll.user32.MessageBoxW(
                0,
                "¿Quieres que GPUViewX se inicie automáticamente cada vez que "
                "inicies sesión en Windows?\n\n"
                "Puedes cambiarlo después desde el menú (clic derecho).",
                "GPUViewX", 0x4 | 0x20 | 0x10000 | 0x40000)
            self.autostart_asked = True
            if r == 6:                                   # IDYES
                set_autostart(True)
            self._persist()
        except Exception:
            logging.exception("_init_autostart falló")

    # ── Incrustar en la barra de tareas (EXPERIMENTAL) ────

    def _apply_geometry(self):
        """Posiciona/dimensiona la ventana segun el modo (flotante o incrustado)."""
        if self._embedded:
            self._place_embedded()
        else:
            self.root.geometry(f"{self.width}x{self.bar_h}+{self.x}+{self.y}")

    def _embed(self):
        """
        Convierte el dash en ventana HIJA de la barra de tareas (misma tecnica
        que usa TrafficMonitor). Si algo falla, revierte y el dash sigue
        flotando exactamente como antes.
        """
        hwnd = self._hwnd
        if not hwnd or self._embedded:
            return False
        try:
            tb = user32.FindWindowW("Shell_TrayWnd", None)
            if not tb:
                logging.warning("Incrustar: no se encontró Shell_TrayWnd")
                return False

            estilo0 = user32.GetWindowLongW(hwnd, GWL_STYLE)
            ex0     = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)

            # El dash debe caber en la altura de la barra (p. ej. 48 px)
            alto0 = self.bar_h
            tbr0  = _rect(tb)
            if tbr0:
                self._emb_max_h = max(28, (tbr0[3] - tbr0[1]) - 4)
            if self.bar_h > self._emb_max_h:
                self._float_bar_h = self.bar_h
                self.bar_h        = self._emb_max_h
                self.canvas.config(height=self.bar_h)
                self.draw_layout()
                if self._last_updates:
                    self._apply_updates(self._last_updates)

            self.root.attributes("-topmost", False)
            # Microsoft: pasar de POPUP a CHILD ANTES de llamar a SetParent
            nuevo = ((estilo0 & 0xFFFFFFFF) & ~WS_POPUP) | WS_CHILD | WS_CLIPSIBLINGS
            user32.SetWindowLongW(hwnd, GWL_STYLE, ctypes.c_int32(nuevo).value)
            user32.SetWindowLongW(
                hwnd, GWL_EXSTYLE,
                ctypes.c_int32((ex0 & 0xFFFFFFFF) & ~WS_EX_TOPMOST).value,
            )
            user32.SetParent(hwnd, tb)
            err = ctypes.GetLastError()

            if user32.GetParent(hwnd) != tb:
                logging.warning(
                    "Incrustar: SetParent falló (err=%s) | dpi_dash=%s dpi_barra=%s | se revierte",
                    err, self._dpi_awareness(hwnd), self._dpi_awareness(tb),
                )
                user32.SetWindowLongW(hwnd, GWL_STYLE, estilo0)
                user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex0)
                self.root.attributes("-topmost", True)
                force_topmost(hwnd)
                if self.bar_h != alto0:                 # deshacer el cambio de alto
                    self.bar_h        = alto0
                    self._float_bar_h = None
                    self.canvas.config(height=self.bar_h)
                    self.draw_layout()
                    if self._last_updates:
                        self._apply_updates(self._last_updates)
                return False

            user32.SetWindowPos(
                hwnd, 0, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER
                | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            )
            self._tb_hwnd  = tb
            self._embedded = True
            self._place_embedded()
            logging.info(
                "Incrustado en la barra de tareas | barra=%s dpi_dash=%s dpi_barra=%s rect_dash=%s",
                tb, self._dpi_awareness(hwnd), self._dpi_awareness(tb), _rect(hwnd),
            )
            return True
        except Exception:
            logging.exception("_embed falló")
            return False

    @staticmethod
    def _dpi_awareness(hwnd):
        """Modo DPI de una ventana (solo para diagnostico). None si no se puede leer."""
        try:
            ctx = user32.GetWindowDpiAwarenessContext(ctypes.c_void_p(hwnd))
            return user32.GetAwarenessFromDpiAwarenessContext(ctypes.c_void_p(ctx))
        except Exception:
            return None

    def _place_embedded(self):
        """
        Coloca el dash a la izquierda del area de notificaciones, centrado en
        vertical. Coordenadas relativas a la barra (es su ventana madre).
        Solo llama a Windows si algo cambio (posicion, tamaño u orden).
        """
        tb  = self._tb_hwnd
        tbr = _rect(tb)
        if not tbr:
            return
        tray_h = user32.FindWindowExW(tb, 0, "TrayNotifyWnd", None)
        tray   = _rect(tray_h) if tray_h else None
        tb_w   = tbr[2] - tbr[0]
        tb_h   = tbr[3] - tbr[1]

        if tray and tray[2] > tray[0]:
            rel_x = (tray[0] - tbr[0]) - self.width - EMBED_GAP
        else:
            rel_x = tb_w - self.width - 340          # sin referencia: cerca del borde derecho
        rel_x = max(0, rel_x)
        rel_y = max(0, (tb_h - self.bar_h) // 2)

        quiero = (tbr[0] + rel_x, tbr[1] + rel_y,
                  tbr[0] + rel_x + self.width, tbr[1] + rel_y + self.bar_h)
        actual = _rect(self._hwnd)
        hay_hermano_encima = bool(user32.GetWindow(self._hwnd, GW_HWNDPREV))
        if actual == quiero and not hay_hermano_encima:
            return

        user32.SetWindowPos(
            self._hwnd, HWND_TOP, rel_x, rel_y, self.width, self.bar_h,
            SWP_NOACTIVATE | SWP_SHOWWINDOW,
        )
        firma = (rel_x, rel_y, self.width, self.bar_h, tray)
        if firma != self._embed_log:
            self._embed_log = firma
            logging.info("Incrustado: pos_rel=(%d,%d) tam=%dx%d rect_bandeja=%s rect_barra=%s",
                         rel_x, rel_y, self.width, self.bar_h, tray, tbr)

    def _keep_embedded(self):
        """Mantiene el dash en su sitio dentro de la barra (reajusta si cambia)."""
        try:
            if not user32.IsWindow(self._tb_hwnd) or user32.GetParent(self._hwnd) != self._tb_hwnd:
                if self._embed_log != "perdida":
                    self._embed_log = "perdida"
                    logging.warning("Incrustación perdida (¿se reinició el Explorador?)")
                return
            self._place_embedded()
        except Exception:
            logging.exception("_keep_embedded falló")

    def toggle_embed(self):
        """Activa/desactiva la incrustacion; requiere reiniciar el dash (modo DPI)."""
        try:
            self.embed_taskbar = not self.embed_taskbar
            self._persist()
            logging.info("Incrustar en la barra -> %s (reiniciando dash)", self.embed_taskbar)
            self.restart()
        except Exception:
            logging.exception("toggle_embed falló")

    def restart(self):
        """Relanza el dash (libera el mutex antes para que la nueva copia arranque)."""
        try:
            h = globals().get("_MUTEX_HANDLE")
            if h:
                ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(h))
                globals()["_MUTEX_HANDLE"] = None
            args = [sys.executable]
            if not getattr(sys, "frozen", False):
                args.append(os.path.abspath(sys.argv[0]))
            subprocess.Popen(args, cwd=BASE_DIR)
            try:
                if tray_icon:
                    tray_icon.stop()
            except Exception:
                pass
            self.stop()
        except Exception:
            logging.exception("restart falló")

    # ── Arranque directamente incrustado ──────────────────

    def _start_embedded(self):
        """
        Incrusta ANTES de mostrar nada: la ventana nace invisible (alpha 0),
        se incrusta y solo entonces se hace visible. Si la barra aun no existe
        (p. ej. al iniciar sesion) se muestra flotando y se reintenta.
        """
        ok = self._embed()
        self._reveal()
        if not ok:
            self._embed_tries = 0
            self.root.after(3000, self._retry_embed)

    def _reveal(self):
        """Hace visible la ventana con su transparencia configurada."""
        try:
            self.root.attributes("-alpha", self.alpha / 255.0)
            if self._hwnd:
                set_window_alpha(self._hwnd, self.alpha)
        except Exception:
            logging.exception("_reveal falló")

    def _retry_embed(self):
        if self._stop or self._embedded or not self.embed_taskbar:
            return
        self._embed_tries += 1
        if self._embed():
            logging.info("Incrustado tras %d reintento(s)", self._embed_tries)
            return
        if self._embed_tries < 10:
            self.root.after(3000, self._retry_embed)

    def _anchor_rect(self):
        """Rectangulo del dash en pantalla (izq, arr, der, aba)."""
        if self._embedded and self._hwnd:
            r = _rect(self._hwnd)
            if r:
                return r
        return (self.x, self.y, self.x + self.width, self.y + self.bar_h)

    # ── Tema claro / oscuro ───────────────────────────────

    def _effective_theme(self):
        if self.theme_mode in ("light", "dark"):
            return self.theme_mode
        return get_system_theme()

    def _schedule_theme(self):
        """Cada 2 s revisa si Windows cambio de tema (solo en modo automatico)."""
        if self._stop:
            return
        try:
            if self.theme_mode == "auto":
                nuevo = get_system_theme()
                if nuevo != self._theme_name:
                    self._set_theme(nuevo)
        except Exception:
            logging.exception("_schedule_theme falló")
        self.root.after(2000, self._schedule_theme)

    def _set_theme(self, name):
        """Aplica una paleta y redibuja el dash y el menu."""
        self._theme_name = name
        apply_theme(name)
        self.root.configure(bg=BG_HEX)
        self.canvas.configure(bg=BG_HEX)
        self.draw_layout()
        if self._last_updates:
            self._apply_updates(self._last_updates)
        menu = getattr(self, "_styled_menu", None)
        if menu is not None:
            menu.refresh()
        logging.info("Tema aplicado: %s (modo %s)", name, self.theme_mode)

    def set_theme_mode(self, mode):
        """mode: 'auto' (sigue a Windows), 'light' o 'dark'."""
        try:
            if mode not in ("auto", "light", "dark"):
                return
            self.theme_mode = mode
            self._persist()
            nuevo = self._effective_theme()
            if nuevo != self._theme_name:
                self._set_theme(nuevo)
            elif getattr(self, "_styled_menu", None) is not None:
                self._styled_menu.refresh()
        except Exception:
            logging.exception("set_theme_mode falló")

    # ── Layout ────────────────────────────────────────────

    def _visible_labels(self):
        return [l for l in self.ALL_LABELS if self.visible_sections.get(l, True)]

    def draw_layout(self):
        """Reconstruye el canvas completo según orientación y modo."""
        with self._layout_lock:
            try:
                self.canvas.delete("all")
                self._elem = {}
                labels = self._visible_labels()
                if not labels:
                    self.canvas.create_text(
                        self.width // 2, self.bar_h // 2,
                        text="—", fill=TEXT_DIM,
                        font=("Segoe UI", 10),
                    )
                    return

                if self.orientation == "horizontal":
                    self._draw_horizontal(labels)
                else:
                    self._draw_vertical(labels)

            except Exception:
                logging.exception("draw_layout falló")

    def _draw_horizontal(self, labels):
        """
        Modo horizontal: una sección por columna.
        Cada sección muestra un arco de progreso (o barra fina) + etiqueta + %.
        """
        n     = len(labels)
        sec_w = self.width // n
        cy    = self.bar_h // 2 - 6  # centro del arco

        for i, label in enumerate(labels):
            x0    = i * sec_w
            color = COLORS[label]
            cx    = x0 + sec_w // 2

            mode = self.bar_mode.get(label, True)

            if mode:
                # ── Barra de progreso: % arriba, barra, etiqueta debajo ──
                mid   = self.bar_h // 2
                m_x   = 12                                    # margen lateral de la barra
                bx0   = x0 + m_x
                bx1   = x0 + sec_w - m_x
                if bx1 - bx0 < 16:                            # columna muy estrecha
                    bx0, bx1 = x0 + 4, x0 + sec_w - 4
                by0, by1 = mid - 1, mid + 3                   # 4 px de alto
                id_pct = self.canvas.create_text(
                    cx, mid - 11,
                    text="—", fill=TEXT_BRIGHT,
                    font=("Segoe UI", FONT_PCT, "bold"),
                    tags=(f"pct_{label}",),
                )
                self.canvas.create_rectangle(                 # pista
                    bx0, by0, bx1, by1, fill=TRACK_COLOR, outline="",
                )
                id_bar = self.canvas.create_rectangle(        # relleno (empieza vacío)
                    bx0, by0, bx0, by1, fill=color, outline="",
                    tags=(f"bar_{label}",),
                )
                id_lbl = self.canvas.create_text(
                    cx, mid + 11,
                    text=LABEL_TEXT.get(label, label), fill=color,
                    font=("Segoe UI", FONT_LABEL, "bold"),
                    tags=(f"lbl_{label}",),
                )
                # Sub-texto (RAM MB, DISK GB, ...): solo si hay altura Y ancho de sobra
                # (en columnas angostas se pisaría con el de la columna vecina)
                id_sub = self.canvas.create_text(
                    cx, mid + 23,
                    text="", fill=TEXT_DIM,
                    font=("Segoe UI", 7),
                    tags=(f"sub_{label}",),
                    state="normal" if (self.bar_h >= 58 and sec_w >= 92) else "hidden",
                )
                self._elem[label] = {
                    "arc": id_bar, "pct": id_pct,
                    "lbl": id_lbl, "sub": id_sub,
                    "bar_x0": bx0, "bar_x1": bx1,
                    "bar_y0": by0, "bar_y1": by1,
                }
            else:
                # ── Solo texto (sin gráfico) ──
                id_pct = self.canvas.create_text(
                    cx, self.bar_h // 2 - 6,
                    text="—%", fill=TEXT_BRIGHT,
                    font=("Segoe UI", FONT_PCT, "bold"),
                    tags=(f"pct_{label}",),
                )
                id_lbl = self.canvas.create_text(
                    cx, self.bar_h // 2 + 8,
                    text=LABEL_TEXT.get(label, label), fill=color,
                    font=("Segoe UI", FONT_LABEL, "bold"),
                    tags=(f"lbl_{label}",),
                )
                self._elem[label] = {
                    "arc": None, "pct": id_pct,
                    "lbl": id_lbl, "sub": None,
                }

            # Separador vertical sutil entre secciones
            if i > 0:
                self.canvas.create_line(
                    x0, 6, x0, self.bar_h - 6,
                    fill=SEP_COLOR, width=1,
                )

    def _draw_vertical(self, labels):
        """
        Modo vertical: una sección por fila.
        Barra horizontal fina + etiqueta + % en cada fila.
        """
        row_h = self.bar_h // max(len(labels), 1)

        for i, label in enumerate(labels):
            color = COLORS[label]
            y0 = i * row_h
            yc = y0 + row_h // 2

            mode = self.bar_mode.get(label, True)

            # Etiqueta
            id_lbl = self.canvas.create_text(
                8, yc,
                text=LABEL_TEXT.get(label, label), fill=color,
                font=("Segoe UI", FONT_LABEL, "bold"),
                anchor="w",
                tags=(f"lbl_{label}",),
            )

            # Porcentaje al lado derecho
            id_pct = self.canvas.create_text(
                self.width - 6, yc - 5,
                text="—%", fill=TEXT_BRIGHT,
                font=("Segoe UI", FONT_PCT, "bold"),
                anchor="e",
                tags=(f"pct_{label}",),
            )

            # Sub-texto (GB/MB) debajo del %
            id_sub = self.canvas.create_text(
                self.width - 6, yc + 7,
                text="", fill=TEXT_DIM,
                font=("Segoe UI", 7),
                anchor="e",
                tags=(f"sub_{label}",),
            )

            if mode:
                # Barra delgada
                lbl_w  = 38
                bar_x0 = lbl_w
                bar_x1 = self.width - 6
                bar_y0 = yc - 2
                bar_y1 = yc + 2
                # Track
                self.canvas.create_rectangle(
                    bar_x0, bar_y0, bar_x1, bar_y1,
                    fill=TRACK_COLOR, outline="",
                )
                # Fill (empieza vacío)
                id_bar = self.canvas.create_rectangle(
                    bar_x0, bar_y0, bar_x0, bar_y1,
                    fill=color, outline="",
                    tags=(f"bar_{label}",),
                )
                self._elem[label] = {
                    "arc": id_bar, "pct": id_pct, "lbl": id_lbl, "sub": id_sub,
                    "bar_x0": bar_x0, "bar_x1": bar_x1,
                    "bar_y0": bar_y0, "bar_y1": bar_y1,
                }
            else:
                self._elem[label] = {
                    "arc": None, "pct": id_pct, "lbl": id_lbl, "sub": id_sub,
                }

            # Separador horizontal sutil
            if i > 0:
                self.canvas.create_line(
                    6, y0, self.width - 6, y0,
                    fill=SEP_COLOR, width=1,
                )

    # ── Bucle de actualización ────────────────────────────

    def _update_loop(self):
        cpu_temp = CpuTempReader()          # se crea en este hilo (PDH es por hilo)
        disk_act = DiskActivityReader()
        lhm_temp = LhmTempReader()
        cpu_util = CpuUtilityReader()
        net_rd   = NetReader()
        read_cpu()                          # inicia el contador de respaldo (psutil)
        while not self._stop:
            try:
                gpu                        = read_gpu()
                cpu                        = cpu_util.read()
                if cpu is None:
                    cpu = read_cpu()        # respaldo: % de tiempo ocupado de psutil
                ram_pct, ram_mb, ram_total = read_ram()
                disk_pct, disk_used, disk_total, disk_lbl = read_disk()

                updates = {}

                if self.visible_sections.get("GPU"):
                    if gpu:
                        updates["GPU"] = (gpu["usage"], None)
                    else:
                        updates["GPU"] = (0, "N/A")

                if self.visible_sections.get("VRAM"):
                    if gpu:
                        sub = f"{gpu['vram_used']}M/{gpu['vram_total']}M"
                        updates["VRAM"] = (gpu["vram_pct"], sub)
                    else:
                        updates["VRAM"] = (0, "N/A")

                if self.visible_sections.get("CPU"):
                    updates["CPU"] = (cpu, None)

                if self.visible_sections.get("RAM"):
                    updates["RAM"] = (ram_pct, f"{ram_mb}M/{ram_total}M")

                if self.visible_sections.get("DISK"):
                    # % = ACTIVIDAD (como el Administrador de tareas);
                    # el espacio ocupado queda en el sub-texto.
                    act = disk_act.read()
                    updates["DISK"] = (
                        act,
                        f"{disk_lbl} {disk_pct}% lleno",
                    )

                if self.visible_sections.get("NET"):
                    n = net_rd.read()
                    if n is None:
                        updates["NET"] = (None, "sin datos")
                    else:
                        updates["NET"] = (n[0], f"↓{_fmt_bps(n[1])} ↑{_fmt_bps(n[2])}")

                if self.visible_sections.get("TGPU"):
                    t = gpu.get("temp") if gpu else None
                    updates["TGPU"] = (int(round(t)) if t is not None else None, None)

                if self.visible_sections.get("TCPU"):
                    t = lhm_temp.read()                 # sensor real (LibreHardwareMonitor)
                    if t is None:
                        t = cpu_temp.read()             # respaldo: zona ACPI de Windows
                    updates["TCPU"] = (int(round(t)) if t is not None else None, None)

                self.root.after(0, lambda u=updates: self._apply_updates(u))

                tooltip = " | ".join(
                    "{}:{}{}".format(
                        LABEL_TEXT.get(k, k),
                        "—" if v[0] is None else v[0],
                        "°" if k in TEMP_LABELS else "%",
                    )
                    for k, v in updates.items()
                )
                update_tray_tooltip(tooltip)

            except Exception:
                logging.exception("Excepción en _update_loop")
            time.sleep(UPDATE_INTERVAL)

    def _apply_updates(self, updates):
        self._last_updates = updates
        for label, (pct, sub) in updates.items():
            self._set_section(label, pct, sub)

    def _set_section(self, label, pct, sub=None):
        """Actualiza el arco/barra y los textos de una sección."""
        try:
            elem = self._elem.get(label)
            if not elem:
                return

            es_temp = label in TEMP_LABELS
            color   = temp_color(pct) if es_temp else COLORS[label]
            mode    = self.bar_mode.get(label, True)

            # Texto: porcentaje (o grados en las secciones de temperatura)
            unidad  = "°" if es_temp else "%"
            pct_str = f"{pct}{unidad}" if pct is not None else f"—{unidad}"
            self.canvas.itemconfig(elem["pct"], text=pct_str)
            if es_temp and elem.get("lbl"):
                self.canvas.itemconfig(elem["lbl"], fill=color)
            if pct is None:
                pct = 0                       # sin dato: arco/barra vacios

            # Sub-texto (solo si existe el elemento)
            if elem.get("sub") and sub:
                self.canvas.itemconfig(elem["sub"], text=sub)

            if mode and elem.get("arc") is not None and "bar_x0" in elem:
                # Barra (horizontal y vertical): actualizar el ancho del relleno
                bx0 = elem["bar_x0"]
                bx1 = elem["bar_x1"]
                by0 = elem["bar_y0"]
                by1 = elem["bar_y1"]
                fill_w = int((bx1 - bx0) * max(0, min(pct, 100)) / 100)
                self.canvas.coords(
                    elem["arc"],
                    bx0, by0, bx0 + fill_w, by1,
                )
                if es_temp:
                    self.canvas.itemconfig(elem["arc"], fill=color)

        except Exception:
            logging.exception("_set_section falló para %s", label)

    # ── Detección de zona de resize ───────────────────────

    def _get_resize_zone(self, x, y):
        RH = 8
        RV = 6
        if x >= self.width - RH:
            return self._ZONE_RIGHT
        if y >= self.bar_h - RV:
            return self._ZONE_BOTTOM
        if y <= RV:
            return self._ZONE_TOP
        return self._ZONE_NONE

    def _get_label_at(self, x, y):
        if self._get_resize_zone(x, y) != self._ZONE_NONE:
            return None
        labels = self._visible_labels()
        if not labels:
            return None
        if self.orientation == "horizontal":
            n     = len(labels)
            sec_w = self.width // n
            idx   = x // sec_w
            if idx < len(labels):
                return labels[idx]
        else:
            row_h = self.bar_h // max(len(labels), 1)
            idx   = y // row_h
            if idx < len(labels):
                return labels[idx]
        return None

    # ── Eventos de ratón ──────────────────────────────────

    def _on_hover(self, event):
        try:
            zone = self._get_resize_zone(event.x, event.y)
            if zone == self._ZONE_RIGHT:
                self.canvas.config(cursor="size_we")
            elif zone in (self._ZONE_BOTTOM, self._ZONE_TOP):
                self.canvas.config(cursor="size_ns")
            else:
                self.canvas.config(cursor="fleur")      # arrastrar; el clic ya no activa nada
        except Exception:
            pass

    def _on_press(self, event):
        zone = self._get_resize_zone(event.x, event.y)
        if self._embedded:
            zone = self._ZONE_NONE          # incrustado: sin redimensionar
        self._resize_zone     = zone
        self._resize_start_x  = event.x_root
        self._resize_start_y  = event.y_root
        self._resize_orig_w   = self.width
        self._resize_orig_h   = self.bar_h
        self._resize_orig_y   = self.y
        self._press_x         = event.x_root
        self._press_y         = event.y_root
        if zone == self._ZONE_NONE and not self._embedded:   # incrustado: sin arrastrar
            self._drag_x = event.x_root
            self._drag_y = event.y_root
        else:
            self._drag_x = self._drag_y = None

    def _on_motion(self, event):
        try:
            zone = self._resize_zone

            if zone == self._ZONE_RIGHT:
                delta      = event.x_root - self._resize_start_x
                new_w      = max(100, self._resize_orig_w + delta)
                new_w      = min(new_w, self.screen_w - self.x)
                self.width = new_w
                self._apply_geometry()
                self.canvas.config(width=self.width)
                self.draw_layout()
                if self._last_updates:
                    self._apply_updates(self._last_updates)

            elif zone == self._ZONE_BOTTOM:
                delta      = event.y_root - self._resize_start_y
                new_h      = max(28, min(120, self._resize_orig_h + delta))
                self.bar_h = new_h
                self._apply_geometry()
                self.canvas.config(height=self.bar_h)
                self.draw_layout()
                if self._last_updates:
                    self._apply_updates(self._last_updates)

            elif zone == self._ZONE_TOP:
                delta      = event.y_root - self._resize_start_y
                new_h      = max(28, min(120, self._resize_orig_h - delta))
                new_y      = self._resize_orig_y + (self._resize_orig_h - new_h)
                self.bar_h = new_h
                self.y     = new_y
                self._apply_geometry()
                self.canvas.config(height=self.bar_h)
                self.draw_layout()
                if self._last_updates:
                    self._apply_updates(self._last_updates)

            elif self._drag_x is not None:
                dx       = event.x_root - self._drag_x
                dy       = event.y_root - self._drag_y
                self.x   = max(0, min(self.x + dx, self.screen_w - self.width))
                self.y   = max(0, min(self.y + dy, self.screen_h - self.bar_h))
                self._apply_geometry()
                self._drag_x = event.x_root
                self._drag_y = event.y_root

        except Exception:
            logging.exception("Error en _on_motion")

    def _on_release(self, event):
        try:
            was_resizing = self._resize_zone != self._ZONE_NONE
            self._resize_zone = self._ZONE_NONE

            if was_resizing:
                self._snap_workarea()
                self._persist()
                return

            if self._press_x is not None:
                dx = abs(event.x_root - self._press_x)
                dy = abs(event.y_root - self._press_y)
                self._drag_x = self._drag_y = None

                if dx <= 4 and dy <= 4:
                    return          # un clic simple no hace nada: el gráfico se activa solo desde el menú

                self._snap_workarea()
                self._persist()
        except Exception:
            logging.exception("Error en _on_release")

    def _on_double_click(self, event):
        """Doble clic: alterna orientación horizontal / vertical."""
        try:
            if self._embedded:
                return
            self.set_orientation(
                "vertical" if self.orientation == "horizontal" else "horizontal"
            )
        except Exception:
            logging.exception("Error en _on_double_click")

    def _on_right_click(self, event):
        """Menu contextual moderno; si algo falla se usa el clasico de Tk."""
        try:
            if getattr(self, "_styled_menu", None) is None:
                self._styled_menu = StyledMenu(self)
            self._styled_menu.toggle(self._anchor_rect())
            return
        except Exception:
            logging.exception("Menú moderno falló; se usa el clásico")
        self._on_right_click_classic(event)

    def _on_right_click_classic(self, event):
        try:
            self._menu_vis_vars = {}
            self._menu_bar_vars = {}
            for label in self.ALL_LABELS:
                self._menu_vis_vars[label] = tk.BooleanVar(
                    master=self.root,
                    value=bool(self.visible_sections.get(label, True)),
                )
                self._menu_bar_vars[label] = tk.BooleanVar(
                    master=self.root,
                    value=bool(self.bar_mode.get(label, True)),
                )

            menu = tk.Menu(self.root, tearoff=0)

            # Secciones visibles
            vis_menu = tk.Menu(menu, tearoff=0)
            for label in self.ALL_LABELS:
                vis_menu.add_checkbutton(
                    label=label,
                    variable=self._menu_vis_vars[label],
                    onvalue=True, offvalue=False,
                    command=lambda l=label: self._toggle_section(l),
                )
            menu.add_cascade(label="Secciones", menu=vis_menu)

            # Modo barra
            mode_menu = tk.Menu(menu, tearoff=0)
            for label in self.ALL_LABELS:
                mode_menu.add_checkbutton(
                    label=f"{label}  — gráfico activo",
                    variable=self._menu_bar_vars[label],
                    onvalue=True, offvalue=False,
                    command=lambda l=label: self.toggle_bar_mode(l),
                )
            menu.add_cascade(label="Gráfico / solo %", menu=mode_menu)

            menu.add_separator()

            # Orientación
            orient_menu = tk.Menu(menu, tearoff=0)
            orient_menu.add_command(
                label="Horizontal",
                command=lambda: self.set_orientation("horizontal"),
            )
            orient_menu.add_command(
                label="Vertical",
                command=lambda: self.set_orientation("vertical"),
            )
            menu.add_cascade(label="Orientación", menu=orient_menu)

            # Transparencia
            alpha_menu = tk.Menu(menu, tearoff=0)
            for label_a, val in [
                ("100%  — sólido",   255),
                ("85%",              217),
                ("70%",              178),
                ("55%",              140),
                ("40%",              102),
                ("25%  — casi transparente", 64),
            ]:
                alpha_menu.add_command(
                    label=label_a,
                    command=lambda v=val: self.set_alpha(v),
                )
            menu.add_cascade(label="Transparencia", menu=alpha_menu)

            # Barra de tareas
            menu.add_separator()
            self._menu_snap_var  = tk.BooleanVar(master=self.root, value=self.snap_workarea)
            self._menu_embed_var = tk.BooleanVar(master=self.root, value=self.embed_taskbar)
            menu.add_checkbutton(
                label="Incrustar en la barra de tareas (reinicia)",
                variable=self._menu_embed_var,
                onvalue=True, offvalue=False,
                command=self.toggle_embed,
            )
            menu.add_checkbutton(
                label="No tapar la barra (si va flotante)",
                variable=self._menu_snap_var,
                onvalue=True, offvalue=False,
                command=self.toggle_snap,
            )
            self._menu_auto_var = tk.BooleanVar(master=self.root, value=autostart_enabled())
            menu.add_checkbutton(
                label="Iniciar con Windows",
                variable=self._menu_auto_var,
                onvalue=True, offvalue=False,
                command=self.toggle_autostart,
            )

            menu.add_separator()
            menu.add_command(label="Mostrar / Ocultar", command=self.toggle_visibility)
            menu.add_command(label="Acerca de…", command=self.show_about)
            menu.add_separator()
            menu.add_command(label="Salir", command=self.stop)

            menu.tk_popup(event.x_root, event.y_root)

        except Exception:
            logging.exception("Menú contextual falló")
        finally:
            try:
                menu.grab_release()
            except Exception:
                pass

    # ── Acciones ──────────────────────────────────────────

    def show_about(self):
        """Muestra la ventana 'Acerca de' (desarrollador y version)."""
        try:
            if getattr(self, "_about", None) is None:
                self._about = AboutDialog(self.root)
            self._about.show()
        except Exception:
            logging.exception("show_about falló")

    def set_orientation(self, orient):
        """Cambia entre horizontal y vertical, recalcula tamaño óptimo."""
        try:
            if self._embedded and orient == "vertical":
                return          # no cabe en la altura de la barra
            self.orientation = orient
            labels = self._visible_labels()
            n = max(1, len(labels))

            if orient == "horizontal":
                self.width = n * (ARC_SIZE + ARC_PAD * 2) + ARC_PAD
                self.bar_h = ARC_SIZE + 26
            else:
                self.width = 130
                self.bar_h = n * VERT_ROW_H + 8

            # Asegurar que no se sale de pantalla
            self.width = min(self.width, self.screen_w)
            self.bar_h = min(self.bar_h, self.screen_h,
                             self._emb_max_h if self._embedded else self.screen_h)
            self.x     = max(0, min(self.x, self.screen_w - self.width))
            self.y     = max(0, min(self.y, self.screen_h - self.bar_h))

            self._apply_geometry()
            self.canvas.config(width=self.width, height=self.bar_h)
            self.draw_layout()
            if self._last_updates:
                self._apply_updates(self._last_updates)
            self._persist()
            logging.info("Orientación -> %s", orient)
        except Exception:
            logging.exception("set_orientation falló")

    def set_alpha(self, value):
        """Cambia la transparencia de la ventana (0-255)."""
        try:
            self.alpha = max(30, min(255, value))
            if self._hwnd:
                set_window_alpha(self._hwnd, self.alpha)
            self._persist()
        except Exception:
            logging.exception("set_alpha falló")

    def toggle_bar_mode(self, label):
        try:
            self.bar_mode[label] = not self.bar_mode.get(label, True)
            if label in self._menu_bar_vars:
                self._menu_bar_vars[label].set(self.bar_mode[label])
            self.draw_layout()
            if self._last_updates:
                self._apply_updates(self._last_updates)
            self._persist()
        except Exception:
            logging.exception("toggle_bar_mode falló para %s", label)

    def _toggle_section(self, label):
        try:
            new_val = not self.visible_sections.get(label, True)
            self.visible_sections[label] = new_val
            if label in self._menu_vis_vars:
                self._menu_vis_vars[label].set(new_val)
            # Recalcular tamaño automáticamente
            self.set_orientation(self.orientation)
        except Exception:
            logging.exception("_toggle_section falló para %s", label)

    def toggle_visibility(self):
        try:
            if self.visible:
                self.root.withdraw()
                self.visible = False
            else:
                self.root.deiconify()
                if self._hwnd:
                    force_topmost(self._hwnd)
                    set_window_alpha(self._hwnd, self.alpha)
                self.visible = True
        except Exception:
            logging.exception("toggle_visibility falló")

    def _persist(self):
        save_config({
            "x":               self.x,
            "y":               self.y,
            "width":           self.width,
            "bar_h":           self._float_bar_h or self.bar_h,
            "orientation":     self.orientation,
            "alpha":           self.alpha,
            "arc_mode":        self.arc_mode,
            "visible_sections": self.visible_sections,
            "bar_mode":        self.bar_mode,
            "snap_workarea":   self.snap_workarea,
            "embed_taskbar":   self.embed_taskbar,
            "theme":           self.theme_mode,
            "autostart_asked": self.autostart_asked,
            "cfg_version":     2,
        })

    def stop(self):
        logging.info("Deteniendo MonitorBar")
        try:
            self._persist()                  # guarda el estado final al salir
        except Exception:
            logging.exception("No se pudo guardar al salir")
        self._stop = True
        try:
            self.root.quit()
        except Exception:
            logging.exception("Error en root.quit")

# ══════════════════════════════════════════════════════════
#  BANDEJA DEL SISTEMA
# ══════════════════════════════════════════════════════════
def start_tray(monitor):
    global tray_icon
    try:
        icon       = pystray.Icon("gpu_bar")
        icon.icon  = _make_tray_image(64)
        icon.title = "System Monitor"
        tray_icon  = icon

        def _tk(fn):
            """Ejecuta fn en el hilo Tk."""
            def _inner(ico, item):
                monitor.root.after(0, fn)
            return _inner

        def on_show(ico, item):
            monitor.root.after(0, monitor.toggle_visibility)

        def on_orient_h(ico, item):
            monitor.root.after(0, lambda: monitor.set_orientation("horizontal"))

        def on_orient_v(ico, item):
            monitor.root.after(0, lambda: monitor.set_orientation("vertical"))

        def on_alpha(val):
            def _inner(ico, item):
                monitor.root.after(0, lambda: monitor.set_alpha(val))
            return _inner

        def on_toggle_section(label):
            def _inner(ico, item):
                monitor.root.after(0, lambda: monitor._toggle_section(label))
            return _inner

        def on_toggle_bar(label):
            def _inner(ico, item):
                monitor.root.after(0, lambda: monitor.toggle_bar_mode(label))
            return _inner

        def on_snap(ico, item):
            monitor.root.after(0, monitor.toggle_snap)

        def on_autostart(ico, item):
            monitor.root.after(0, monitor.toggle_autostart)

        def on_theme(modo):
            def _inner(ico, item):
                monitor.root.after(0, lambda: monitor.set_theme_mode(modo))
            return _inner

        def on_embed(ico, item):
            monitor.root.after(0, monitor.toggle_embed)

        def on_exit(ico, item):
            try:
                ico.stop()
            except Exception:
                pass
            monitor.root.after(0, monitor.stop)

        items = [
            pystray.MenuItem("Mostrar / Ocultar", on_show),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Horizontal", on_orient_h,
                checked=lambda item: monitor.orientation == "horizontal"),
            pystray.MenuItem("Vertical",   on_orient_v,
                checked=lambda item: monitor.orientation == "vertical"),
            pystray.Menu.SEPARATOR,
        ]
        for label in MonitorBar.ALL_LABELS:
            items.append(pystray.MenuItem(
                f"Ver {LABEL_TEXT.get(label, label)}",
                on_toggle_section(label),
                checked=lambda item, l=label: monitor.visible_sections.get(l, True),
            ))
        items.append(pystray.Menu.SEPARATOR)
        for label in MonitorBar.ALL_LABELS:
            items.append(pystray.MenuItem(
                f"Gráfico {LABEL_TEXT.get(label, label)}",
                on_toggle_bar(label),
                checked=lambda item, l=label: monitor.bar_mode.get(l, True),
            ))
        items += [
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("No tapar la barra de tareas", on_snap,
                checked=lambda item: monitor.snap_workarea),
            pystray.MenuItem("Incrustar en la barra de tareas (reinicia)", on_embed,
                checked=lambda item: monitor.embed_taskbar),
            pystray.MenuItem("Iniciar con Windows", on_autostart,
                checked=lambda item: autostart_enabled()),
            pystray.MenuItem("Tema", pystray.Menu(
                pystray.MenuItem("Automático (Windows)", on_theme("auto"), radio=True,
                    checked=lambda item: monitor.theme_mode == "auto"),
                pystray.MenuItem("Claro", on_theme("light"), radio=True,
                    checked=lambda item: monitor.theme_mode == "light"),
                pystray.MenuItem("Oscuro", on_theme("dark"), radio=True,
                    checked=lambda item: monitor.theme_mode == "dark"),
            )),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Acerca de…", lambda ico, item: monitor.root.after(0, monitor.show_about)),
            pystray.MenuItem("Salir", on_exit),
        ]
        icon.menu = pystray.Menu(*items)

        def _run():
            try:
                icon.run()
            except Exception:
                logging.exception("Hilo del tray falló")

        if hasattr(icon, "run_detached"):
            try:
                icon.run_detached()
                return
            except Exception:
                pass

        threading.Thread(target=_run, daemon=True).start()

    except Exception:
        logging.exception("start_tray falló")

# ══════════════════════════════════════════════════════════
#  PUNTO DE ENTRADA
# ══════════════════════════════════════════════════════════
_MUTEX_NAME = "Local\\XiuaGpuBarMonitorMutex"
_EVENT_NAME = "Local\\XiuaGpuBarCloseEvent"

def _kernel32():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype      = ctypes.c_void_p
    k32.CreateMutexW.argtypes     = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    k32.CreateEventW.restype      = ctypes.c_void_p
    k32.CreateEventW.argtypes     = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p]
    k32.SetEvent.argtypes         = [ctypes.c_void_p]
    k32.ResetEvent.argtypes       = [ctypes.c_void_p]
    k32.CloseHandle.argtypes      = [ctypes.c_void_p]
    k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    return k32

def _tomar_mutex(k32):
    """Intenta crear el mutex. Devuelve (handle, ya_existia)."""
    h = k32.CreateMutexW(None, False, _MUTEX_NAME)
    return h, ctypes.get_last_error() == 183           # ERROR_ALREADY_EXISTS

def _es_otra_copia(p, propios):
    """True si el proceso p es otra copia de este dash (script .pyw o gpu.exe de GPUView)."""
    if p.pid in propios:
        return False
    try:
        nombre = (p.info.get("name") or "").lower()
        cmd    = " ".join(p.info.get("cmdline") or []).lower()
        exe    = (p.info.get("exe") or "").lower()
    except Exception:
        return False
    # Script: solo interpretes de Python (para no tocar un editor que tenga gpu.pyw abierto)
    if ("run_gpuviewx" in cmd or "gpu.pyw" in cmd) and nombre in ("python.exe", "pythonw.exe", "py.exe", "pyw.exe"):
        return True
    # Ejecutable: GPUViewX.exe, o el antiguo gpu.exe dentro de una carpeta GPUView*
    return nombre == "gpuviewx.exe" or (nombre == "gpu.exe" and "gpuview" in exe)

def _cerrar_otras_copias():
    """
    Cierra a la fuerza cualquier otra copia del dash (versiones antiguas que no
    escuchan la orden de cierre, o copias colgadas). Nunca toca este proceso ni
    sus padres/hijos (el .exe de PyInstaller tiene un proceso lanzador).
    """
    cerradas = 0
    try:
        yo = psutil.Process()
        propios = {yo.pid}
        propios.update(p.pid for p in yo.parents())
        propios.update(p.pid for p in yo.children(recursive=True))
        for p in psutil.process_iter(["pid", "name", "cmdline", "exe"]):
            if _es_otra_copia(p, propios):
                try:
                    logging.info("Cerrando otra copia del dash (pid %s)", p.pid)
                    p.terminate()
                    cerradas += 1
                except Exception:
                    logging.exception("No se pudo cerrar el pid %s", p.pid)
        if cerradas:
            time.sleep(0.4)
    except Exception:
        logging.exception("_cerrar_otras_copias falló")
    return cerradas

def _single_instance():
    """
    Solo puede haber un dash. Si al abrirlo ya hay otro, SE CIERRA EL ANTERIOR y
    esta copia lo reemplaza: primero se le pide cerrarse (evento) y, si no
    responde o es una version antigua, se termina su proceso.
    Devuelve False solo si no se logro liberar el mutex.
    """
    try:
        k32 = _kernel32()
        h, existe = _tomar_mutex(k32)
        ev = k32.CreateEventW(None, False, False, _EVENT_NAME)   # auto-reset
        if existe:
            logging.info("Ya hay un dash abierto: se cierra el anterior y este lo reemplaza.")
            k32.SetEvent(ev)                                     # orden de cierre amistosa
            k32.CloseHandle(h)
            h = None
            for _ in range(40):                                  # hasta 4 s
                time.sleep(0.1)
                h, existe = _tomar_mutex(k32)
                if not existe:
                    break
                k32.CloseHandle(h)
                h = None
            if h is None:                                        # no respondio: forzar
                _cerrar_otras_copias()
                for _ in range(20):
                    time.sleep(0.1)
                    h, existe = _tomar_mutex(k32)
                    if not existe:
                        break
                    k32.CloseHandle(h)
                    h = None
            if h is None:
                return False
        else:
            _cerrar_otras_copias()                               # copias antiguas sin mutex
        k32.ResetEvent(ev)                                       # que no nos cierre a nosotros
        globals()["_MUTEX_HANDLE"] = h                           # mantener el mutex vivo
        globals()["_CLOSE_EVENT"]  = ev
    except Exception:
        logging.exception("_single_instance falló")
    return True

def _escuchar_cierre(monitor):
    """Hilo: si otra copia nueva avisa por el evento, este dash se cierra limpiamente."""
    ev = globals().get("_CLOSE_EVENT")
    if not ev:
        return
    def _cerrar():
        logging.info("Otra copia del dash pidió el relevo: cerrando esta.")
        try:
            if tray_icon:
                tray_icon.stop()
        except Exception:
            pass
        monitor.stop()
    def _bucle():
        try:
            k32 = _kernel32()
            while not monitor._stop:
                if k32.WaitForSingleObject(ev, 500) == 0:        # WAIT_OBJECT_0
                    monitor.root.after(0, _cerrar)
                    return
        except Exception:
            logging.exception("_escuchar_cierre falló")
    threading.Thread(target=_bucle, daemon=True).start()

def main():
    if not _single_instance():
        logging.warning("No se pudo reemplazar la copia anterior: esta instancia se cierra.")
        return
    try:
        root    = tk.Tk()
        monitor = MonitorBar(root)
        _escuchar_cierre(monitor)
        threading.Thread(target=start_tray, args=(monitor,), daemon=True).start()
        root.mainloop()
    except Exception:
        logging.exception("Error fatal en main")
    finally:
        logging.info("Aplicación terminando")

if __name__ == "__main__":
    main()
