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
    uvicorn.run("backend.app.main:app", host=HOST, port=PORT)


if __name__ == "__main__":
    main()
