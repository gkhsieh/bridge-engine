# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build spec for the standalone desktop app.

Windows build: .venv\\Scripts\\python.exe -m PyInstaller bridge_engine.spec --noconfirm
  Output: dist\\BridgeEngine\\ (a folder -- run BridgeEngine.exe inside it).
  A "one-dir" build, not "one-file": starts faster (no self-extraction on
  every launch) and is the conventional shape for a Windows desktop app
  release (zip the whole folder as the release asset), at the cost of
  shipping a folder instead of a single file.

macOS build: python -m PyInstaller bridge_engine.spec --noconfirm (run natively
  on macOS -- PyInstaller doesn't cross-compile; see .github/workflows/build-mac.yml,
  which also generates frontend/static/icon.icns from icon.png before this runs).
  Output: dist/BridgeEngine.app, a proper app bundle via BUNDLE() below.
"""
import os
import sys

from PyInstaller.utils.hooks import get_package_paths

# endplay ships a native DDS solver library loaded via ctypes at runtime
# (endplay/_dds/__init__.py resolves it as a path relative to that module's
# own __file__) -- PyInstaller's static import analysis can't see that
# dynamic ctypes load, so it has to be added explicitly. The filename isn't
# the same across platforms -- confirmed directly: endplay's Windows wheel
# ships "dds.dll", its macOS wheel ships "libdds.dylib", each baked into
# that wheel's own __init__.py at build time (not one shared file with
# platform branching) -- so instead of hardcoding a name, find whatever
# single non-.py file is actually in that directory.
_, _endplay_dir = get_package_paths("endplay")
_dds_dir = os.path.join(_endplay_dir, "_dds")
_dds_binaries = [
    f for f in os.listdir(_dds_dir)
    if os.path.isfile(os.path.join(_dds_dir, f)) and not f.endswith((".py", ".pyc"))
]
if len(_dds_binaries) != 1:
    raise RuntimeError(f"Expected exactly one DDS binary in {_dds_dir}, found {_dds_binaries}")
_dds_dll = os.path.join(_dds_dir, _dds_binaries[0])

# icon.ico is Windows-only; macOS needs a .icns, generated at build time
# (see build-mac.yml) since PyInstaller/EXE()/BUNDLE() don't convert it
# themselves. Fall back to no icon if it's missing rather than failing the
# build over cosmetics.
if sys.platform == "darwin":
    _icon = "frontend/static/icon.icns"
    if not os.path.exists(_icon):
        _icon = None
else:
    _icon = "frontend/static/icon.ico"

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
    icon=_icon,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    name="BridgeEngine",
)

if sys.platform == "darwin":
    # Wraps the one-dir COLLECT() output into a real double-clickable
    # BridgeEngine.app instead of a bare Unix folder -- macOS has no
    # equivalent of running a loose .exe from a folder as a "real" app.
    app = BUNDLE(
        coll,
        name="BridgeEngine.app",
        icon=_icon,
        bundle_identifier="com.giannihsieh.bridgeengine",
    )
