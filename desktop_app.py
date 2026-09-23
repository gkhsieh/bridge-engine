"""Desktop launcher: runs the FastAPI backend on a background thread and
opens it in a native app window (via pywebview) instead of a browser tab.
This is the entry point PyInstaller builds into the standalone .exe --
see bridge_engine.spec for that.

Run directly for testing: .venv\\Scripts\\python.exe desktop_app.py
Build the .exe: .venv\\Scripts\\python.exe -m PyInstaller bridge_engine.spec --noconfirm
                (output: dist\\BridgeEngine.exe)
"""
import threading
import time
import urllib.request

import uvicorn
import webview

from backend.app.config import APP_VERSION, HOST, PORT
from backend.app.main import app


def _run_server() -> None:
    # Passed the real `app` object, not the "backend.app.main:app" string
    # form -- that string form makes uvicorn re-import the module by name
    # at startup, which works fine normally but silently fails once frozen
    # by PyInstaller: nothing in this file *statically* imports
    # backend.app.main (only this string referenced it), so PyInstaller's
    # import-graph analysis never saw a reason to bundle it, and the whole
    # app came up dead with "Could not import module backend.app.main"
    # confirmed directly in the frozen .exe's own error output. Importing
    # it for real above both fixes that (it's now a traceable static
    # import) and sidesteps the re-import step entirely.
    #
    # install_signal_handlers=False: uvicorn's default Server.run() tries
    # to register SIGINT/SIGTERM handlers, which Python only allows from
    # the main thread -- this runs on a background thread instead (the
    # main thread is reserved for webview.start(), which pywebview
    # requires on Windows), so that would otherwise crash immediately.
    config = uvicorn.Config(app, host=HOST, port=PORT, reload=False, log_level="warning")
    config.install_signal_handlers = False
    server = uvicorn.Server(config)
    server.run()


def _wait_until_ready(url: str, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            urllib.request.urlopen(url, timeout=0.5)
            return
        except Exception:
            time.sleep(0.1)
    raise RuntimeError(f"server didn't come up at {url} within {timeout}s")


def main() -> None:
    # daemon=True: the server thread never needs an explicit shutdown --
    # closing the app window ends webview.start() below, and the process
    # exiting then kills this thread along with it.
    threading.Thread(target=_run_server, daemon=True).start()
    url = f"http://{HOST}:{PORT}"
    _wait_until_ready(url)
    webview.create_window(f"Bridge Engine v{APP_VERSION}", url, width=1400, height=1000, min_size=(900, 700))
    webview.start()


if __name__ == "__main__":
    main()
