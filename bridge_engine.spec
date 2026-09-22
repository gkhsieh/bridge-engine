# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build spec for the standalone desktop app.

Build: .venv\\Scripts\\python.exe -m PyInstaller bridge_engine.spec --noconfirm
Output: dist\\BridgeEngine\\ (a folder -- run BridgeEngine.exe inside it).
A "one-dir" build, not "one-file": starts faster (no self-extraction on
every launch) and is the conventional shape for a Windows desktop app
release (zip the whole folder as the release asset), at the cost of
shipping a folder instead of a single file.
"""
import os

from PyInstaller.utils.hooks import get_package_paths

# endplay ships a native DDS solver DLL loaded via ctypes at runtime
# (endplay/_dds/__init__.py resolves it as a path relative to that
# module's own __file__) -- PyInstaller's static import analysis can't
# see that dynamic ctypes load, so it has to be added explicitly.
_, _endplay_dir = get_package_paths("endplay")
_dds_dll = os.path.join(_endplay_dir, "_dds", "dds.dll")

a = Analysis(
    ["desktop_app.py"],
    pathex=[],
    binaries=[(_dds_dll, "endplay/_dds")],
    # frontend/ is served by backend/app/main.py from a path resolved
    # relative to its own __file__ (or sys._MEIPASS when frozen -- see
    # the frozen-mode branch there) -- bundled at the same "frontend"
    # path so that resolution finds it either way.
    datas=[("frontend", "frontend")],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    # Forces endplay._dds to be extracted as a real .py file on disk next
    # to the DLL above, instead of compiled into the bundled archive --
    # guarantees os.path.dirname(__file__) in that module still resolves
    # to a real directory containing dds.dll at runtime.
    module_collection_mode={"endplay._dds": "py"},
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="BridgeEngine",
    console=False,
    # Sets both the .exe file's own Explorer icon and (on Windows, absent
    # any toolkit-level override -- confirmed pywebview's own `icon`
    # param on start() is GTK/QT-only, a no-op here) the running window's
    # taskbar/title-bar icon, since that defaults to the host .exe's icon.
    icon="frontend/static/icon.ico",
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    name="BridgeEngine",
)
