"""Check the source bundle without using Git, network access or user data."""

import ast
import hashlib
import json
import re
import sys
import zipfile

import pytest

from tools import prepare_source_publication as publication
from tools.build_portable import WORKER_MODULES


def test_snapshot_includes_optional_cuda_launcher():
    launcher = publication.ROOT / "tools/llama_system_cuda.c"
    assert launcher.is_file() and launcher in publication.source_files()


def test_portable_worker_includes_its_local_imports():
    package = publication.ROOT / "videodock"
    for module in WORKER_MODULES:
        tree = ast.parse((package / f"{module}.py").read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 1:
                names = [node.module] if node.module else [alias.name for alias in node.names]
                for name in names:
                    if (package / f"{name}.py").is_file():
                        assert name in WORKER_MODULES, f"{module} imports unpackaged worker module {name}"


def test_documentation_links_resolve_in_snapshot():
    files = {path.relative_to(publication.ROOT).as_posix() for path in publication.source_files()}
    for name in files:
        if not name.endswith(".md"):
            continue
        path = publication.ROOT / name
        for link in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
            if "://" in link:
                continue
            target, _, anchor = link.partition("#")
            destination = (path.parent / target).resolve() if target else path
            assert destination.relative_to(publication.ROOT).as_posix() in files, (name, link)
            if anchor:
                headings = re.findall(r"^#+ (.+)$", destination.read_text(encoding="utf-8"), re.MULTILINE)
                slugs = {re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headings}
                assert anchor in slugs, (name, link)


def test_snapshot_contents_and_hashes(tmp_path, monkeypatch):
    monkeypatch.setattr(publication, "ROOT", tmp_path)
    monkeypatch.setattr(publication, "ROOT_FILES", ("docs/downloads.png", "pyproject.toml"))
    for folder in ("docs", "tools", "outputs"):
        (tmp_path / folder).mkdir()
    screenshot = b"\x89PNG\r\n\x1a\n\xff"
    (tmp_path / "docs/downloads.png").write_bytes(screenshot)
    (tmp_path / "pyproject.toml").write_bytes(b'[project]\r\nversion = "1.0"\r\n')
    (tmp_path / "tools/example.py").write_bytes(b"# example\r\n")
    for private in ("docs/personal.png", "tools/account.json", "tools/app.sqlite3", "outputs/file.py"):
        (tmp_path / private).write_bytes(b"private")
    output = tmp_path / ".test-artifacts" / "snapshot"
    monkeypatch.setattr(sys, "argv", ["prepare_source_publication.py", "--output", str(output)])
    publication.main()
    records = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    expected = {"docs/downloads.png", "pyproject.toml", "tools/example.py"}
    assert {entry["file"] for entry in records} == expected
    with zipfile.ZipFile(output / "VideoDock-1.0-source.zip") as archive:
        assert set(archive.namelist()) == {"VideoDock/" + name for name in expected}
        assert archive.read("VideoDock/docs/downloads.png") == screenshot
        assert archive.read("VideoDock/tools/example.py") == b"# example\n"
        for entry in records:
            data = archive.read("VideoDock/" + entry["file"])
            assert hashlib.sha256(data).hexdigest() == entry["sha256"]
    with pytest.raises(SystemExit, match="empty publication folder"):
        publication.main()


def test_credential_check_precedes_all_output(tmp_path, monkeypatch):
    monkeypatch.setattr(publication, "ROOT", tmp_path)
    monkeypatch.setattr(publication, "ROOT_FILES", ("a.txt", "b.txt"))
    (tmp_path / "a.txt").write_text("safe")
    (tmp_path / "b.txt").write_text("GOCSPX-" + "x" * 24)
    output = tmp_path / ".test-artifacts" / "snapshot"
    monkeypatch.setattr(sys, "argv", ["prepare_source_publication.py", "--output", str(output)])
    with pytest.raises(SystemExit, match="Potential credential"):
        publication.main()
    assert not output.exists()
