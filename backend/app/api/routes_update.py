"""Desktop self-update: checks GitHub Releases for a newer build than this
one, and can download + launch its installer, then exit so the installer
can overwrite this process's own running exe/DLLs (which Windows refuses
to do while they're in use) -- Inno Setup's own [Run] section relaunches
the updated app automatically once install finishes (see installer.iss),
so nothing here needs to."""
import os
import threading

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.app.config import APP_VERSION
from backend.app.domain.updater import (
    UpdateError,
    check_for_update,
    download_installer,
    launch_installer,
)

router = APIRouter(prefix="/api/update", tags=["update"])


class InstallUpdateRequest(BaseModel):
    download_url: str


@router.get("/check")
def check() -> dict:
    info = check_for_update()
    return {
        "current_version": APP_VERSION,
        "update_available": info.update_available,
        "latest_version": info.latest_version,
        "download_url": info.download_url,
        "release_url": info.release_url,
    }


@router.post("/install")
def install(request: InstallUpdateRequest) -> dict:
    try:
        installer_path = download_installer(request.download_url)
        launch_installer(installer_path)
    except UpdateError as e:
        raise HTTPException(status_code=502, detail=str(e))

    # Gives this response a moment to actually reach the frontend (and the
    # frontend a moment to show its "restarting..." state) before the whole
    # process exits -- uvicorn and the pywebview window both run in this
    # same process (see desktop_app.py), and the installer that was just
    # launched can't overwrite this app's own exe/DLLs until this process
    # releases them by exiting.
    threading.Timer(1.0, lambda: os._exit(0)).start()
    return {"status": "launched"}
