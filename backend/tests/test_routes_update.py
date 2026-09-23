"""Tests for the /api/update/* routes. Always mocks routes_update.threading
.Timer -- the real /install route schedules os._exit(0) a second after
responding (see routes_update.py's docstring for why), which would
otherwise kill the test process itself a moment after any test that hits
this endpoint runs."""
from fastapi.testclient import TestClient

from backend.app.api import routes_update
from backend.app.config import APP_VERSION
from backend.app.domain.updater import UpdateError, UpdateInfo
from backend.app.main import app

client = TestClient(app)


def test_check_reports_current_version_and_no_update(monkeypatch):
    monkeypatch.setattr(routes_update, "check_for_update", lambda: UpdateInfo(update_available=False))
    resp = client.get("/api/update/check")
    assert resp.status_code == 200
    body = resp.json()
    assert body["current_version"] == APP_VERSION
    assert body["update_available"] is False


def test_check_reports_an_available_update(monkeypatch):
    monkeypatch.setattr(
        routes_update,
        "check_for_update",
        lambda: UpdateInfo(
            update_available=True,
            latest_version="9.9.9",
            download_url="https://example.test/BridgeEngine-Setup-9.9.9.exe",
            release_url="https://example.test/releases/v9.9.9",
        ),
    )
    resp = client.get("/api/update/check")
    body = resp.json()
    assert body["update_available"] is True
    assert body["latest_version"] == "9.9.9"
    assert body["download_url"] == "https://example.test/BridgeEngine-Setup-9.9.9.exe"


def test_install_downloads_launches_and_schedules_exit(monkeypatch):
    calls = []
    monkeypatch.setattr(routes_update, "download_installer", lambda url: "/tmp/fake-installer.exe")
    monkeypatch.setattr(routes_update, "launch_installer", lambda path: calls.append(path))

    class _FakeTimer:
        def __init__(self, delay, fn):
            calls.append(("timer_scheduled", delay))

        def start(self):
            calls.append("timer_started")

    monkeypatch.setattr(routes_update.threading, "Timer", _FakeTimer)

    resp = client.post("/api/update/install", json={"download_url": "https://example.test/x.exe"})

    assert resp.status_code == 200
    assert resp.json() == {"status": "launched"}
    assert calls == ["/tmp/fake-installer.exe", ("timer_scheduled", 1.0), "timer_started"]


def test_install_reports_a_download_failure_without_scheduling_exit(monkeypatch):
    def _raise(url):
        raise UpdateError("couldn't download the update: no network")

    monkeypatch.setattr(routes_update, "download_installer", _raise)
    timer_calls = []
    monkeypatch.setattr(
        routes_update.threading, "Timer", lambda *a, **k: timer_calls.append(1) or type("T", (), {"start": lambda self: None})()
    )

    resp = client.post("/api/update/install", json={"download_url": "https://example.test/x.exe"})

    assert resp.status_code == 502
    assert "couldn't download the update" in resp.json()["detail"]
    assert timer_calls == []  # must not schedule an exit after a failed install


def test_install_requires_a_download_url():
    resp = client.post("/api/update/install", json={})
    assert resp.status_code == 422
