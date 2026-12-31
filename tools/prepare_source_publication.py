"""Stage an allowlisted, credential-checked source snapshot for GitHub publication."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIRECTORIES = ("videodock", "tests", "tools", "packaging", ".github")
ROOT_FILES = (
    ".gitignore", "LICENSE", "README.md", "THIRD_PARTY_NOTICES.md", "CREDITS.md",
    "CITATION.cff", "CHANGELOG.md", "DISTRIBUTION.md", "RELEASE_VALIDATION.md",
    "pyproject.toml", "requirements.txt", "requirements-core.txt", "requirements-dev.txt", "requirements-inference.txt",
    "requirements-inference.lock.txt", "zido.py", "run_videodock.py", "run_videodock_cli.py",
    "setup.ps1", "start.ps1", "docs/guide.md", "docs/captions.md", "docs/development.md", "docs/downloads.png",
    "docs/components.png", "packaging/dependencies.lock.json", "packaging/inference-runtime.lock.json",
    "tools/llama_system_cuda.c",
    "videodock/model_catalog.json", "videodock/component_catalog.json", "videodock/locales/zh-Hant.json",
)
# JSON is explicit above. A settings backup or OAuth client can have any filename.
EXTENSIONS = {".py", ".spec", ".iss", ".ps1", ".svg", ".yml", ".yaml"}
SECRETS = re.compile(
    r"-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----|"
    r"\b(?:GOCSPX-[\w-]{20,}|ya29\.[\w.-]{20,})|"
    r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|sk-proj-[A-Za-z0-9_-]{30,})\b"
)


def source_files():
    files = [ROOT / name for name in ROOT_FILES]
    for name in DIRECTORIES:
        files.extend(path for path in (ROOT / name).rglob("*")
                     if path.is_file() and path.suffix in EXTENSIONS and "__pycache__" not in path.parts)
    return sorted(set(files))


def publication_bytes(path: Path) -> bytes:
    relative = path.relative_to(ROOT)
    if path.resolve(strict=True) != path:
        raise SystemExit(f"Linked path is not allowed in source snapshots: {relative}")
    if relative.as_posix() in ("docs/downloads.png", "docs/components.png"):
        data = path.read_bytes()
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise SystemExit(f"Expected a PNG screenshot: {relative}")
        return data
    text = path.read_text(encoding="utf-8")
    if SECRETS.search(text):
        raise SystemExit(f"Potential credential found in {relative}; publication stopped.")
    return text.encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if ROOT / ".test-artifacts" not in output.parents:
        raise SystemExit("Publication staging must remain inside the workspace .test-artifacts folder.")
    if output.exists() and any(output.iterdir()):
        raise SystemExit("Choose an empty publication folder to avoid including stale files.")
    files = [(path.relative_to(ROOT), publication_bytes(path)) for path in source_files()]
    output.mkdir(parents=True, exist_ok=True)
    records = []
    for relative, data in files:
        destination = output / "source" / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
        records.append({"file": relative.as_posix(), "bytes": len(data),
                        "sha256": hashlib.sha256(data).hexdigest(),
                        "git_blob_sha": hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()})
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    with zipfile.ZipFile(output / f"Zido-{version}-source.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for record in records:
            archive.write(output / "source" / record["file"], "Zido/" + record["file"])
    (output / "manifest.json").write_text(json.dumps(records, indent=2), encoding="utf-8")
    print(f"Staged {len(records)} source files ({sum(row['bytes'] for row in records):,} bytes); "
          "no executables, environments, model weights, databases, user media or cached outputs.")


if __name__ == "__main__":
    main()
