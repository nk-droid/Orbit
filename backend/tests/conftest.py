import pytest


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    """Every test uses temporary storage, so app start-up never touches the dev database."""
    monkeypatch.setenv("ORBIT_DB_PATH", str(tmp_path / "orbit.sqlite3"))
    monkeypatch.setenv("ORBIT_BROWSER_DIR", str(tmp_path / "browser-sessions"))
    monkeypatch.setenv("ORBIT_DOCUMENTS_DIR", str(tmp_path / "documents"))
    monkeypatch.setenv("ORBIT_WORKFLOW_TICK_SECONDS", "0")  # tests advance runs explicitly
