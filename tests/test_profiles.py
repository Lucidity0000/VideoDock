from videodock import dependencies


def test_windows_profile_reuses_existing_queue(tmp_path, monkeypatch):
    monkeypatch.setattr(dependencies.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("ZIDO_DATA_DIR")
    monkeypatch.delenv("VIDEODOCK_DATA_DIR", raising=False)
    fresh = tmp_path / "Zido"
    legacy = tmp_path / "VideoDock"
    assert dependencies.data_directory() == fresh
    assert dependencies.database_path(fresh) == fresh / "zido.sqlite3"
    legacy.mkdir()
    old_queue = legacy / "videodock.sqlite3"
    old_queue.touch()
    assert dependencies.data_directory() == legacy
    assert dependencies.database_path(legacy) == old_queue
    assert not fresh.exists()
    fresh.mkdir()
    assert dependencies.data_directory() == fresh


def test_profile_override_precedence(tmp_path, monkeypatch):
    monkeypatch.delenv("ZIDO_DATA_DIR")
    monkeypatch.setenv("VIDEODOCK_DATA_DIR", str(tmp_path / "previous"))
    assert dependencies.data_directory() == tmp_path / "previous"
    monkeypatch.setenv("ZIDO_DATA_DIR", str(tmp_path / "current"))
    assert dependencies.data_directory() == tmp_path / "current"
