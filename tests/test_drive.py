import hashlib
import json
import threading
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import urlopen

import pytest

from videodock import drive
from videodock.processes import Cancelled


def configuration():
    return {"enabled": True, "mode": "backup", "client_file": "client.json", "folder_id": "folder", "account_id": "account"}


def test_private_credentials_roundtrip_account_pin_and_refresh(tmp_path, monkeypatch):
    path = drive.token_path()
    token = {"access_token": "private-access", "refresh_token": "private-refresh", "expires_at": 0,
             "account_id": "account", "client": {"client_id": "id", "client_secret": "secret"}}
    drive._save_private(path, token)
    assert drive._read_private(path) == token
    calls = []
    monkeypatch.setattr(drive, "_token_request", lambda values: calls.append(values) or {"access_token": "fresh", "expires_in": 3600})
    assert drive.access_token(configuration()) == "fresh"
    assert len(calls) == 1 and drive.access_token(configuration()) == "fresh"
    assert len(calls) == 1
    with pytest.raises(ValueError, match="different Drive account"):
        drive.access_token({**configuration(), "account_id": "other"})
    drive.disconnect()
    assert not path.exists()


@pytest.mark.parametrize("url", ["http://www.googleapis.com/upload", "https://evil.test/upload", "file:///private", "https://name@www.googleapis.com/upload"])
def test_upload_sessions_reject_other_endpoints(url):
    with pytest.raises(ValueError):
        drive._session_url(url)


def test_resumable_upload_reuses_server_offset_and_id_after_interruption(tmp_path, monkeypatch):
    media = tmp_path / "影片.mp4"
    media.write_bytes(b"test" * 180000)
    sidecar = tmp_path / "字幕.srt"
    sidecar.write_text("Traditional 中文", encoding="utf-8")
    job = {"id": "testjob", "output": str(media), "media_path": str(media), "caption_paths": [str(sidecar)], "tracks": []}
    monkeypatch.setattr(drive, "CHUNK", 256 * 1024)
    monkeypatch.setattr(drive, "access_token", lambda config: "token")
    monkeypatch.setattr(drive, "ensure_folder", lambda folder, token: folder)
    remote, sessions, attempts, puts = {}, {}, [], []
    interrupt = [drive.MAX_RECOVERIES + 1]
    monkeypatch.setattr(drive, "_backoff", lambda *args: None)

    def transport(url, *, method="GET", body=None, headers=None, **kwargs):
        headers = headers or {}
        if "generateIds" in url:
            identifier = str(len(attempts) + 1)
            attempts.append(identifier)
            return 200, {}, json.dumps({"ids": [identifier]}).encode()
        if url.startswith(drive.API + "/files/"):
            identifier = url.split("/files/")[1].split("?")[0]
            return (200, {}, json.dumps(remote[identifier]).encode()) if identifier in remote else (404, {}, b"{}")
        if method == "POST":
            identifier = body["id"]
            session = "https://www.googleapis.com/upload/session/" + identifier
            sessions[session] = {"data": bytearray(), "meta": body}
            return 200, {"Location": session}, b""
        current = sessions[url]
        data = current["data"]
        content_range = headers["Content-Range"]
        if content_range.startswith("bytes */"):
            return 308, {"Range": f"bytes=0-{len(data) - 1}"} if data else {}, b""
        start = int(content_range.split()[1].split("-")[0])
        total = int(content_range.rsplit("/", 1)[1])
        assert start == len(data)
        if start > 0 and interrupt[0]:
            interrupt[0] -= 1
            raise OSError("simulated connection interruption")
        puts.append((url, start))
        data.extend(body)
        if len(data) < total:
            return 308, {"Range": f"bytes=0-{len(data) - 1}"}, b""
        meta = current["meta"]
        receipt = {"id": meta["id"], "name": meta["name"], "size": str(len(data)),
                   "md5Checksum": hashlib.md5(data, usedforsecurity=False).hexdigest()}
        remote[meta["id"]] = receipt
        return 200, {}, json.dumps(receipt).encode()

    monkeypatch.setattr(drive, "_request", transport)
    events = []
    with pytest.raises(ValueError, match="automatic retries"):
        drive.upload(job, configuration(), threading.Event(), events.append)
    assert len(attempts) == 1
    drive.upload(job, configuration(), threading.Event(), events.append)
    assert len(attempts) == 2 and len(remote) == 2  # media plus subtitle, with no duplicate media upload
    assert bytes(sessions["https://www.googleapis.com/upload/session/1"]["data"]) == media.read_bytes()
    assert puts[1][1] == 256 * 1024
    assert events[-1]["type"] == "drive_completed" and len(events[-1]["files"]) == 2
    before = list(puts)
    drive.upload(job, configuration(), threading.Event(), events.append)
    assert puts == before and len(attempts) == 2
    media.write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed"):
        drive.upload(job, configuration(), threading.Event(), events.append)


def test_oauth_loopback_pkce_state_and_private_token(tmp_path, monkeypatch):
    client = tmp_path / "client.json"
    client.write_text(json.dumps({"installed": {"client_id": "client", "client_secret": "secret"}}))
    config = {**configuration(), "client_file": str(client), "folder_id": ""}
    flow, events, threads = {}, [], []

    def emit(event):
        events.append(event)
        if event["type"] != "drive_auth_url":
            return
        params = parse_qs(urlparse(event["url"]).query)
        flow.update(params)
        def callback():
            url = params["redirect_uri"][0]
            from urllib.error import HTTPError
            with pytest.raises(HTTPError):
                urlopen(url + "?" + urlencode({"state": "wrong", "code": "bad"}), timeout=10)
            with urlopen(url + "?" + urlencode({"state": params["state"][0], "code": "authorized"}), timeout=10) as response:
                assert response.status == 200
        thread = threading.Thread(target=callback)
        threads.append(thread)
        thread.start()

    def exchange(values):
        assert values["code"] == "authorized"
        challenge = drive.base64.urlsafe_b64encode(hashlib.sha256(values["code_verifier"].encode()).digest()).rstrip(b"=").decode()
        assert challenge == flow["code_challenge"][0]
        return {"access_token": "access", "refresh_token": "refresh", "expires_in": 3600}

    monkeypatch.setattr(drive, "_token_request", exchange)
    monkeypatch.setattr(drive, "_json_request", lambda *a, **k: {"user": {"permissionId": "account"}})
    monkeypatch.setattr(drive, "ensure_folder", lambda *a: "created-folder")
    result = drive.authorize(config, threading.Event(), emit)
    for thread in threads:
        thread.join(10)
    assert result["folder_id"] == "created-folder"
    assert events[-1]["type"] == "drive_connected"
    assert flow["scope"] == [drive.SCOPE] and flow["code_challenge_method"] == ["S256"]
    assert drive._read_private(drive.token_path())["refresh_token"] == "refresh"


def test_cancelled_upload_never_starts_network(tmp_path, monkeypatch):
    cancel = threading.Event()
    cancel.set()
    media = tmp_path / "file.mp4"
    media.write_bytes(b"media")
    monkeypatch.setattr(drive, "access_token", lambda *_: "token")
    monkeypatch.setattr(drive, "ensure_folder", lambda *_: "folder")
    monkeypatch.setattr(drive, "_request", lambda *a, **k: pytest.fail("No upload request expected"))
    with pytest.raises(Cancelled):
        drive.upload({"id": "cancel", "output": str(media)}, configuration(), cancel, lambda *_: None)


def test_upload_requires_completed_local_output(tmp_path):
    media = tmp_path / "kept.mp4"
    media.write_bytes(b"kept")
    with pytest.raises(ValueError, match="missing"):
        drive.upload_files({"output": str(tmp_path / "missing.mp4"), "media_path": str(media)})
    assert media.read_bytes() == b"kept"
