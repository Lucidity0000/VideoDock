"""Optional Google Drive desktop OAuth and durable resumable file uploads.

Uses Google's REST API and stdlib only. Tokens/session URLs are private local
state, protected by Windows DPAPI, and never placed in settings backups.
"""

from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import os
import re
import secrets
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlencode, urlparse
from urllib.request import Request, urlopen

from .dependencies import data_directory
from .processes import Cancelled

API = "https://www.googleapis.com/drive/v3"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
TOKEN = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/drive.file"
CHUNK = 1024 * 1024
UPLOAD_TIMEOUT = 120
MAX_RECOVERIES = 3


class DriveRequestError(ValueError):
    def __init__(self, status):
        self.status = status
        super().__init__(f"Google Drive request failed (HTTP {status}). Check your account, folder access, quota and connection; retry the upload.")


class DriveConnectionError(OSError):
    pass


def _recoverable(error):
    return (isinstance(error, DriveConnectionError) or
            isinstance(error, DriveRequestError) and (error.status == 429 or 500 <= error.status < 600))


def _backoff(cancel, failures):
    if cancel.wait(2 ** (failures - 1)):
        raise Cancelled()


def _retry_network(action, cancel):
    for failures in range(MAX_RECOVERIES + 1):
        _cancel(cancel)
        try:
            return action()
        except (DriveConnectionError, DriveRequestError) as exc:
            if not _recoverable(exc) or failures == MAX_RECOVERIES:
                raise
            _backoff(cancel, failures + 1)


def token_path():
    return data_directory() / "private" / "google-drive.token"


def _protect(data, decrypt=False):
    if os.name != "nt":
        return data
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_byte))]

    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte)))
    target = Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    name = "CryptUnprotectData" if decrypt else "CryptProtectData"
    function = getattr(crypt, name)
    function.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                         ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    function.restype = wintypes.BOOL
    if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise OSError("Could not access Windows-protected Google Drive credentials.")
    try:
        return ctypes.string_at(target.data, target.length)
    finally:
        kernel.LocalFree(target.data)


def _save_private(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with temporary.open("wb") as stream:
        if os.name != "nt":
            os.chmod(temporary, 0o600)
        stream.write(_protect(json.dumps(value).encode("utf-8")))
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def _read_private(path):
    return json.loads(_protect(path.read_bytes(), decrypt=True))


def disconnect():
    token_path().unlink(missing_ok=True)


def validate_config(config):
    if not isinstance(config, dict) or not config.get("enabled"):
        raise ValueError("Enable and connect Google Drive before adding cloud jobs.")
    if config.get("mode") not in {"backup", "destination"}:
        raise ValueError("Choose Google Drive destination or backup mode.")
    if not config.get("client_file"):
        raise ValueError("Select a Google desktop OAuth client JSON file.")
    folder = config.get("folder_id", "").strip()
    if folder and not re.fullmatch(r"[\w-]{1,200}", folder, re.ASCII):
        raise ValueError("Enter a Drive folder ID, rather than a sharing URL.")
    return {key: config[key] for key in ("enabled", "mode", "client_file", "folder_id", "account_id") if key in config}


def _request(url, *, token="", method="GET", body=None, headers=None, accepted=(), timeout=30):
    headers = dict(headers or {})
    if token:
        headers["Authorization"] = "Bearer " + token
    if isinstance(body, dict):
        body = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=UTF-8"
    request = Request(url, data=body, headers=headers, method=method)
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.status, response.headers, response.read()
    except HTTPError as exc:
        if exc.code in accepted:
            return exc.code, exc.headers, exc.read()
        # Avoid logging credentials, authorization codes or resumable URLs.
        raise DriveRequestError(exc.code) from None
    except (OSError, URLError):
        raise DriveConnectionError("Google Drive connection timed out or was interrupted. Retry failed uploads to resume.") from None


def _json_request(url, **kwargs):
    _, _, body = _request(url, **kwargs)
    return json.loads(body) if body else {}


def _transfer_request(url, **kwargs):
    try:
        return _request(url, **kwargs)
    except (OSError, URLError):
        raise DriveConnectionError("Google Drive connection was interrupted.") from None


def _token_request(values):
    return _json_request(TOKEN, method="POST", body=urlencode(values).encode("ascii"),
                         headers={"Content-Type": "application/x-www-form-urlencoded"})


def _client(path):
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    installed = data.get("installed", {})
    if not installed.get("client_id") or not installed.get("client_secret"):
        raise ValueError("Choose OAuth client credentials created for a Desktop app.")
    return {key: installed[key] for key in ("client_id", "client_secret")}


def _cancel(cancel):
    if cancel.is_set():
        raise Cancelled()


def authorize(config, cancel, emit):
    config = validate_config(config)
    client = _client(config["client_file"])
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(32)
    answer = {}

    class Callback(BaseHTTPRequestHandler):
        def do_GET(self):
            values = parse_qs(urlparse(self.path).query)
            valid = urlparse(self.path).path == "/oauth2/callback" and secrets.compare_digest(values.get("state", [""])[0], state)
            if valid:
                answer.update({key: values.get(key, [""])[0] for key in ("code", "error")})
            self.send_response(200 if valid else 400)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"VideoDock: return to the app to finish connecting." if valid else b"Invalid authorization response.")

        def log_message(self, *_):
            pass

    with HTTPServer(("127.0.0.1", 0), Callback) as server:
        server.timeout = 0.25
        redirect = f"http://127.0.0.1:{server.server_port}/oauth2/callback"
        url = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
            "client_id": client["client_id"], "redirect_uri": redirect, "response_type": "code",
            "scope": SCOPE, "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
            "access_type": "offline", "prompt": "consent",
        })
        emit({"type": "drive_auth_url", "url": url})
        deadline = time.monotonic() + 300
        while not answer and time.monotonic() < deadline:
            _cancel(cancel)
            server.handle_request()
    _cancel(cancel)
    if not answer.get("code"):
        raise ValueError("Google Drive sign-in was declined or timed out. Connect again when ready.")
    token = _token_request({**client, "code": answer["code"], "code_verifier": verifier,
                            "redirect_uri": redirect, "grant_type": "authorization_code"})
    if not token.get("refresh_token") or not token.get("access_token"):
        raise ValueError("Google did not provide offline access. Reconnect and grant access.")
    token.update(client=client, expires_at=time.time() + token.get("expires_in", 3600) - 60)
    user = _json_request(API + "/about?fields=user(permissionId)", token=token["access_token"])["user"]
    token["account_id"] = user["permissionId"]
    config["account_id"] = token["account_id"]
    config["folder_id"] = ensure_folder(config.get("folder_id", ""), token["access_token"])
    _cancel(cancel)
    _save_private(token_path(), token)
    emit({"type": "drive_connected", "config": config})
    return config


def access_token(config):
    try:
        token = _read_private(token_path())
    except (OSError, ValueError):
        raise ValueError("Connect Google Drive in Settings before uploading.") from None
    if not config.get("account_id") or token.get("account_id") != config["account_id"]:
        raise ValueError("This job belongs to a different Drive account. Reconnect its original account before retrying.")
    if token.get("expires_at", 0) <= time.time():
        fresh = _token_request({**token["client"], "refresh_token": token["refresh_token"], "grant_type": "refresh_token"})
        token.update(fresh, expires_at=time.time() + fresh.get("expires_in", 3600) - 60)
        _save_private(token_path(), token)
    return token["access_token"]


def ensure_folder(folder, token):
    if not folder:
        query = urlencode({"q": "trashed=false and mimeType='application/vnd.google-apps.folder' and appProperties has { key='videodock' and value='root' }",
                           "fields": "files(id)", "pageSize": 1})
        folders = _json_request(API + "/files?" + query, token=token).get("files", [])
        if folders:
            folder = folders[0]["id"]
        else:
            folder = _json_request(API + "/files?fields=id", token=token, method="POST", body={
                "name": "VideoDock", "mimeType": "application/vnd.google-apps.folder", "appProperties": {"videodock": "root"}})["id"]
    info = _json_request(API + "/files/" + quote(folder, safe="") + "?fields=id,mimeType,trashed,capabilities(canAddChildren)&supportsAllDrives=true", token=token)
    if info.get("trashed") or info.get("mimeType") != "application/vnd.google-apps.folder" or not info.get("capabilities", {}).get("canAddChildren"):
        raise ValueError("Choose an accessible Drive folder that allows adding files.")
    return folder


def upload_files(job):
    paths = [job.get("output"), job.get("media_path"), *job.get("caption_paths", []), job.get("cues_path")]
    for track in job.get("tracks", []):
        paths.extend(track.get("export_paths", []))
        paths.append(track.get("cues_path"))
    unique = {}
    for value in paths:
        if value:
            path = Path(value).resolve()
            if path.is_file():
                unique[str(path).casefold() if os.name == "nt" else str(path)] = path
            else:
                raise ValueError("A completed output or subtitle file is missing. Restore it before retrying the upload.")
    if not job.get("output") or not Path(job["output"]).is_file():
        raise ValueError("Completed output is missing. Restore the local file before retrying its upload.")
    return list(unique.values())


def _session_url(value):
    parsed = urlparse(value)
    if parsed.scheme != "https" or parsed.hostname not in {"www.googleapis.com", "content.googleapis.com"} or parsed.username:
        raise ValueError("Google returned an unsupported upload endpoint.")
    return value


def _upload_remote(file, record, state, path, config, folder, job_id, cancel, progress):
    """Recover ambiguous writes using the server's offset, never our sent count."""
    size = file.stat().st_size
    fields = "id,name,size,md5Checksum,webViewLink"
    metadata_url = API + "/files/" + quote(record["id"], safe="") + "?fields=" + fields + "&supportsAllDrives=true"
    session = record.get("session")
    offset, failures = 0, 0
    probe = bool(session)
    check_remote = True
    while True:
        _cancel(cancel)
        try:
            if check_remote:
                status, _, body = _transfer_request(metadata_url, token=access_token(config), accepted=(404,))
                if status == 200:
                    return json.loads(body)
                check_remote = False
            if not session:
                _, headers, _ = _transfer_request(UPLOAD + "?uploadType=resumable&supportsAllDrives=true&fields=" + fields,
                    token=access_token(config), method="POST", body={"id": record["id"], "name": file.name, "parents": [folder],
                        "appProperties": {"videodock_job": job_id}},
                    headers={"X-Upload-Content-Type": mimetypes.guess_type(file.name)[0] or "application/octet-stream",
                             "X-Upload-Content-Length": str(size)}, timeout=UPLOAD_TIMEOUT)
                session = _session_url(headers["Location"])
                record["session"] = session
                _save_private(path, state)
                offset, probe = 0, False
            if not 0 <= offset <= size:
                raise ValueError("Google returned an invalid upload offset.")
            if probe:
                block, content_range = b"", f"bytes */{size}"
            else:
                with file.open("rb") as stream:
                    stream.seek(offset)
                    block = stream.read(CHUNK)
                content_range = f"bytes {offset}-{offset + len(block) - 1}/{size}" if block else f"bytes */{size}"
            status, headers, body = _transfer_request(_session_url(session), token=access_token(config), method="PUT", body=block,
                headers={"Content-Range": content_range, "Content-Type": "application/octet-stream"},
                accepted=(308, 404, 410), timeout=UPLOAD_TIMEOUT)
            if status in (200, 201):
                progress(size)
                return json.loads(body)
            if status in (404, 410):
                session = None
                record.pop("session", None)
                _save_private(path, state)
                raise DriveConnectionError("The Drive upload session expired. Retry to start a new session with the same file ID.")
            received = headers.get("Range", "")
            if received and not re.fullmatch(r"bytes=0-\d+", received):
                raise ValueError("Google returned an invalid upload offset.")
            next_offset = int(received.rsplit("-", 1)[-1]) + 1 if received else 0
            if not 0 <= next_offset <= size:
                raise ValueError("Google returned an invalid upload offset.")
            if not probe and next_offset <= offset:
                raise DriveConnectionError("Upload made no progress. Retry to resume the saved session.")
            offset, probe = next_offset, False
            progress(offset)
        except (DriveConnectionError, DriveRequestError) as exc:
            if not _recoverable(exc) or failures >= MAX_RECOVERIES:
                if _recoverable(exc):
                    raise ValueError("Google Drive connection timed out or was interrupted after automatic retries. "
                                     "Local files and upload progress are retained; use Retry failed uploads to resume.") from None
                raise
            failures += 1
            _backoff(cancel, failures)
            # A timed-out PUT may already be stored, including the final chunk.
            probe = bool(session)
            check_remote = not session


def upload(job, config, cancel, emit):
    _cancel(cancel)
    config = validate_config(config)
    token = _retry_network(lambda: access_token(config), cancel)
    folder = _retry_network(lambda: ensure_folder(config.get("folder_id", ""), token), cancel)
    path = data_directory() / "private" / ("drive-upload-" + job["id"] + ".state")
    state = _read_private(path) if path.exists() else {"folder": folder, "account": config["account_id"], "files": {}}
    if state.get("folder") != folder or state.get("account") != config["account_id"]:
        raise ValueError("Saved upload destination changed. Reconnect the job's original account/folder.")
    files = upload_files(job)
    total = sum(file.stat().st_size for file in files)
    complete = 0
    receipts = []
    for file in files:
        _cancel(cancel)
        stat = file.stat()
        signature = [stat.st_size, stat.st_mtime_ns]
        key = str(file)
        record = state["files"].get(key, {})
        if record and record.get("signature") != signature:
            raise ValueError("A local upload file changed. Keep the original file or create a new download job.")
        digest = hashlib.md5(usedforsecurity=False)
        with file.open("rb") as stream:
            while block := stream.read(CHUNK):
                _cancel(cancel)
                digest.update(block)
        checksum = digest.hexdigest()
        token = _retry_network(lambda: access_token(config), cancel)
        if not record:
            identifier = _retry_network(lambda token=token: _json_request(API + "/files/generateIds?count=1&space=drive", token=token), cancel)["ids"][0]
            record = {"id": identifier, "signature": signature}
            state["files"][key] = record
            _save_private(path, state)
        remote = _upload_remote(file, record, state, path, config, folder, job["id"], cancel,
                                lambda offset, complete=complete: emit({"type": "drive_progress", "bytes": complete + offset, "total": total}))
        if (int(remote.get("size", -1)) != stat.st_size or remote.get("md5Checksum") != checksum
                or [file.stat().st_size, file.stat().st_mtime_ns] != signature):
            raise ValueError("Google Drive file verification failed. Local files are retained for review.")
        record["receipt"] = remote
        record.pop("session", None)
        _save_private(path, state)
        receipts.append({"path": str(file), **remote})
        complete += stat.st_size
    emit({"type": "drive_completed", "files": receipts, "folder_id": folder})
