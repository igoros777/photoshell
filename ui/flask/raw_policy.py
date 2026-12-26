"""The server's handle on scripts/lib/raw_protect.py (Protect RAW originals), loaded once."""

import importlib.util
import os

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "scripts", "lib", "raw_protect.py")
_lib = None


def lib():
    global _lib
    if _lib is None:
        spec = importlib.util.spec_from_file_location("photoshell_raw_protect", _PATH)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _lib = mod
    return _lib
