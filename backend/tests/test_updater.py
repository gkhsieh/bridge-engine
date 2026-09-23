import json
import urllib.error

import pytest

from backend.app.config import APP_VERSION
from backend.app.domain import updater


class _FakeResponse:
    """Minimal stand-in for what urllib.request.urlopen returns -- used as
    a context manager, .read() gives back raw bytes."""

    def __init__(self, payload: bytes):
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._payload


def _release_json(tag_name: str, asset_name: str = "BridgeEngine-Setup-9.9.9.exe") -> bytes:
    return json.dumps(
        {
            "tag_name": tag_name,
            "html_url": "https://github.com/gkhsieh/bridge-engine/releases/tag/" + tag_name,
            "assets": [{"name": asset_name, "browser_download_url": f"https://example.test/{asset_name}"}],
        }
    ).encode()


def test_parse_version_compares_numerically_not_lexicographically():
    # Plain string comparison would put "1.10.0" before "1.9.0" -- this
    # must not.
    assert updater._parse_version("v1.10.0") > updater._parse_version("v1.9.0")
    assert updater._parse_version("1.0.0") == updater._parse_version("v1.0.0")
    assert updater._parse_version("not-a-version") == (0,)


def test_check_for_update_reports_none_when_already_current(monkeypatch):
    monkeypatch.setattr(
        updater.urllib.request, "urlopen", lambda *a, **k: _FakeResponse(_release_json(f"v{APP_VERSION}"))
    )
    info = updater.check_for_update()
    assert info.update_available is False


def test_check_for_update_reports_none_when_behind_current(monkeypatch):
    # A tag "older" than APP_VERSION (e.g. this build is a locally-run dev
    # copy ahead of the last real release) must never look like an update.
    monkeypatch.setattr(updater.urllib.request, "urlopen", lambda *a, **k: _FakeResponse(_release_json("v0.0.1")))
    info = updater.check_for_update()
    assert info.update_available is False


def test_check_for_update_finds_a_newer_release(monkeypatch):
    monkeypatch.setattr(
        updater.urllib.request,
        "urlopen",
        lambda *a, **k: _FakeResponse(_release_json("v99.0.0", "BridgeEngine-Setup-99.0.0.exe")),
    )
    info = updater.check_for_update()
    assert info.update_available is True
    assert info.latest_version == "99.0.0"
    assert info.download_url == "https://example.test/BridgeEngine-Setup-99.0.0.exe"
    assert info.release_url == "https://github.com/gkhsieh/bridge-engine/releases/tag/v99.0.0"


def test_check_for_update_ignores_a_release_with_no_installer_asset(monkeypatch):
    payload = json.dumps({"tag_name": "v99.0.0", "html_url": "...", "assets": []}).encode()
    monkeypatch.setattr(updater.urllib.request, "urlopen", lambda *a, **k: _FakeResponse(payload))
    info = updater.check_for_update()
    assert info.update_available is False


@pytest.mark.parametrize(
    "raiser",
    [
        lambda *a, **k: (_ for _ in ()).throw(urllib.error.URLError("no network")),
        lambda *a, **k: (_ for _ in ()).throw(TimeoutError()),
        lambda *a, **k: (_ for _ in ()).throw(ValueError("bad json")),
    ],
)
def test_check_for_update_never_raises_on_network_or_parse_failure(monkeypatch, raiser):
    monkeypatch.setattr(updater.urllib.request, "urlopen", raiser)
    info = updater.check_for_update()
    assert info.update_available is False


def test_download_installer_writes_the_response_body_to_a_temp_file(monkeypatch, tmp_path):
    monkeypatch.setattr(updater.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(updater.urllib.request, "urlopen", lambda *a, **k: _FakeResponse(b"fake installer bytes"))
    path = updater.download_installer("https://example.test/BridgeEngine-Setup-1.2.3.exe")
    assert path.endswith("BridgeEngine-Setup-1.2.3.exe")
    with open(path, "rb") as f:
        assert f.read() == b"fake installer bytes"


def test_download_installer_raises_update_error_on_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(updater.tempfile, "gettempdir", lambda: str(tmp_path))

    def _raise(*a, **k):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(updater.urllib.request, "urlopen", _raise)
    with pytest.raises(updater.UpdateError):
        updater.download_installer("https://example.test/BridgeEngine-Setup-1.2.3.exe")


def test_launch_installer_raises_update_error_if_it_cant_start(monkeypatch):
    def _raise(*a, **k):
        raise OSError("no such file")

    monkeypatch.setattr(updater.subprocess, "Popen", _raise)
    with pytest.raises(updater.UpdateError):
        updater.launch_installer("C:\\does\\not\\exist.exe")


def test_launch_installer_starts_the_installer_process(monkeypatch):
    calls = []
    monkeypatch.setattr(updater.subprocess, "Popen", lambda args, **k: calls.append(args))
    updater.launch_installer("C:\\fake\\BridgeEngine-Setup-1.2.3.exe")
    assert calls == [["C:\\fake\\BridgeEngine-Setup-1.2.3.exe"]]
