from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .api.routes_constraints import router as constraints_router
from .api.routes_game import router as game_router

app = FastAPI(title="Bridge Engine")
app.include_router(game_router)
app.include_router(constraints_router)

_FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
if (_FRONTEND_DIR / "static").is_dir():
    app.mount("/static", StaticFiles(directory=_FRONTEND_DIR / "static"), name="static")
if (_FRONTEND_DIR / "index.html").is_file():
    app.mount("/", StaticFiles(directory=_FRONTEND_DIR, html=True), name="frontend")
