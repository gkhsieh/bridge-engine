"""Dev entry point: starts the backend and opens it in your browser.

Run: .venv\\Scripts\\python.exe run.py
"""
import threading
import webbrowser

import uvicorn

from backend.app.config import HOST, PORT


def main() -> None:
    url = f"http://{HOST}:{PORT}"
    threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    print(f"Starting Bridge Engine at {url} (Ctrl+C to stop)")
    # reload=True: the server restarts itself whenever a backend .py file
    # changes, so a stale process can't silently keep serving old code.
    uvicorn.run("backend.app.main:app", host=HOST, port=PORT, reload=True)


if __name__ == "__main__":
    main()
