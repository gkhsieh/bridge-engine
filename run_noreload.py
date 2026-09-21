"""Single-process dev server (no --reload), for ad hoc/Playwright testing
where uvicorn's reload child-process can leave a stale worker on Windows.

Run: .venv\\Scripts\\python.exe run_noreload.py
"""
import uvicorn

from backend.app.config import HOST, PORT


def main() -> None:
    print(f"Starting Bridge Engine at http://{HOST}:{PORT} (Ctrl+C to stop)")
    uvicorn.run("backend.app.main:app", host=HOST, port=PORT, reload=False)


if __name__ == "__main__":
    main()
