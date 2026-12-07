"""Lanzador de GPUViewX (sin consola). Sirve para ejecutar desde el código fuente
y como punto de entrada de PyInstaller."""
import os
import sys

_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "src")
if os.path.isdir(_SRC) and _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from gpuviewx.app import main

if __name__ == "__main__":
    main()
