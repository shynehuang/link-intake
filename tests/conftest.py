import pytest


@pytest.fixture(autouse=True)
def sandbox(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("LINK_INTAKE_HOME", str(tmp_path / "cli"))
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
