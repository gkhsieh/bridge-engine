import sys
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response

from .api.routes_constraints import router as constraints_router
from .api.routes_game import router as game_router
from .api.routes_opening_lead import router as opening_lead_router
from .api.routes_simulation import router as simulation_router
from .api.routes_update import router as update_router

app = FastAPI(title="Bridge Engine")
app.include_router(game_router)
app.include_router(constraints_router)
app.include_router(opening_lead_router)
app.include_router(simulation_router)
app.include_router(update_router)


class NoCacheStaticFiles(StaticFiles):
    """Without this, the browser's own heuristic caching can serve a stale
    index.html/JS/CSS file after an edit without even asking the server --
    there's no Cache-Control header at all by default, so a plain reload
    (not a hard refresh) can silently keep showing old frontend code. This
    is a local single-user dev tool, so cost-free correctness (always
    revalidate) matters far more than shaving a request; "no-cache" (not
    "no-store") still lets the browser reuse its copy once revalidated via
    the ETag/Last-Modified StaticFiles already sets."""

    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


# When frozen into the desktop .exe (see bridge_engine.spec), the source
# tree doesn't exist on disk -- PyInstaller extracts bundled data next to
# the executable/into a temp dir instead, exposed as sys._MEIPASS. Falls
# back to the normal source-relative path otherwise (dev server, tests).
if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    _FRONTEND_DIR = Path(sys._MEIPASS) / "frontend"
else:
    _FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
if (_FRONTEND_DIR / "static").is_dir():
    app.mount("/static", NoCacheStaticFiles(directory=_FRONTEND_DIR / "static"), name="static")
if (_FRONTEND_DIR / "index.html").is_file():
    app.mount("/", NoCacheStaticFiles(directory=_FRONTEND_DIR, html=True), name="frontend")
