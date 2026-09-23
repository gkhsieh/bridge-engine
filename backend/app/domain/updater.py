"""Checks GitHub Releases for a newer build than this one, and can
download + launch that release's installer so the desktop app can update
itself in place.

Kept dependency-free (urllib.request only, no requests/httpx) since this
is the only place in the whole app that needs network access at all --
everything else runs fully offline against sampled/solved data."""
import json
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Optional

from backend.app.config import APP_VERSION

GITHUB_REPO = "gkhsieh/bridge-engine"
_RELEASES_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
_REQUEST_TIMEOUT = 5.0
_DOWNLOAD_TIMEOUT = 120.0


class UpdateError(Exception):
    """Raised only for the install step (downloading/launching a specific,
    already-confirmed installer) -- check_for_update() deliberately never
    raises, see its own docstring."""


@dataclass(frozen=True)
class UpdateInfo:
    update_available: bool
    latest_version: Optional[str] = None
    download_url: Optional[str] = None
    release_url: Optional[str] = None


def _parse_version(v: str) -> tuple:
    """Parses "v1.2.3" or "1.2.3" into (1, 2, 3) for tuple comparison --
    plain string comparison would sort "1.10.0" before "1.9.0". Anything
    that doesn't look like a version (no digits at all) sorts as (0,), so
    it never looks newer than a real APP_VERSION."""
    digits = re.findall(r"\d+", v)
    return tuple(int(d) for d in digits) if digits else (0,)


def check_for_update() -> UpdateInfo:
    """Returns whether a newer GitHub release exists than this build's own
    APP_VERSION, by checking the repo's "latest" release. Never raises for
    ordinary no-internet/GitHub-unreachable/malformed-response cases --
    just reports no update available -- since this runs unprompted on
    every launch and a flaky network shouldn't surface as an error the
    user has to deal with."""
    try:
        req = urllib.request.Request(
            _RELEASES_API_URL,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "BridgeEngine-UpdateCheck"},
        )
        with urllib.request.urlopen(req, timeout=_REQUEST_TIMEOUT) as resp:
            data = json.loads(resp.read())
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return UpdateInfo(update_available=False)

    tag = data.get("tag_name") or ""
    if _parse_version(tag) <= _parse_version(APP_VERSION):
        return UpdateInfo(update_available=False)

    installer_asset = next(
        (a for a in data.get("assets", []) if str(a.get("name", "")).lower().endswith(".exe")), None
    )
    if installer_asset is None:
        return UpdateInfo(update_available=False)

    return UpdateInfo(
        update_available=True,
        latest_version=tag.lstrip("vV"),
        download_url=installer_asset["browser_download_url"],
        release_url=data.get("html_url"),
    )


def download_installer(download_url: str) -> str:
    """Downloads the installer .exe to a temp file and returns its path.
    Raises UpdateError (not a raw exception) on any failure -- unlike
    check_for_update, this only runs after the user has explicitly clicked
    "Update", so a failure here needs to be reported, not silently
    swallowed."""
    filename = download_url.rsplit("/", 1)[-1] or "BridgeEngine-Setup.exe"
    installer_path = os.path.join(tempfile.gettempdir(), filename)
    try:
        req = urllib.request.Request(download_url, headers={"User-Agent": "BridgeEngine-UpdateCheck"})
        with urllib.request.urlopen(req, timeout=_DOWNLOAD_TIMEOUT) as resp, open(installer_path, "wb") as f:
            f.write(resp.read())
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise UpdateError(f"couldn't download the update: {e}")
    return installer_path


def launch_installer(installer_path: str) -> None:
    """Launches the installer as an independent, unelevated process --
    Windows itself shows the UAC prompt for the installer (PrivilegesRequired
    =admin in installer.iss), same as if the user had double-clicked it by
    hand. Does NOT wait for it or exit this process -- the caller (the API
    route) owns the "let the response reach the frontend, then exit" timing,
    since this process's own running exe/DLLs need to be released before
    the installer can overwrite them, but that shouldn't happen before the
    frontend even hears back that the installer launched."""
    try:
        subprocess.Popen([installer_path], close_fds=True)
    except OSError as e:
        raise UpdateError(f"couldn't launch the installer: {e}")
