"""Refresh explicit, binary-only Windows CPython 3.12 component pins. Never run at app startup."""

from __future__ import annotations

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen

from packaging.tags import sys_tags
from packaging.utils import canonicalize_name, parse_wheel_filename

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "videodock/component_catalog.json"
TAGS = {tag: i for i, tag in enumerate(sys_tags())}
SPEECH = """anyio av certifi click colorama ctranslate2 faster-whisper flatbuffers fsspec h11
hf-xet httpcore httpx huggingface-hub idna numpy onnxruntime packaging protobuf pyyaml sentencepiece
tokenizers tqdm typing-extensions""".split()
EXTRA = """accelerate annotated-doc audioread cffi charset-normalizer cloudpickle cython decorator dynet38
jinja2 joblib lazy-loader librosa llvmlite markdown-it-py markupsafe mdurl mpmath msgpack nagisa
narwhals networkx numba platformdirs pooch psutil pycparser pygments regex requests rich safetensors
scikit-learn scipy setuptools shellingham six soundfile soxr soynlp sympy threadpoolctl transformers
typer urllib3""".split()


def fetch(url):
    with urlopen(Request(url, headers={"User-Agent": "VideoDock-component-lock"}), timeout=45) as source:
        return source.read().decode("utf-8")


def wheel(pair):
    name, version = pair
    matches = []
    for file in json.loads(fetch(f"https://pypi.org/pypi/{name}/{version}/json"))["urls"]:
        if file["packagetype"] != "bdist_wheel" or file.get("yanked"):
            continue
        dist, resolved, _, tags = parse_wheel_filename(file["filename"])
        ranks = [TAGS[t] for t in tags if t in TAGS]
        if dist == name and str(resolved) == version and ranks:
            matches.append((min(ranks), file["filename"], file))
    if not matches:
        raise ValueError(f"No compatible Windows wheel for {name} {version}")
    file = min(matches)[-1]
    return name, {"filename": file["filename"], "url": file["url"], "size": file["size"],
                  "sha256": file["digests"]["sha256"]}


def torch_cuda():
    base = "https://download.pytorch.org/whl/cu130/torch/"
    listing = fetch(base)
    link, = re.findall(r'href="([^"]*/torch-2\.9\.1%2Bcu130-cp312-cp312-win_amd64\.whl#sha256=[0-9a-f]{64})"', listing)
    url, digest = link.split("#sha256=")
    with urlopen(Request(url, headers={"Range": "bytes=0-0"}), timeout=60) as source:
        size = int(source.headers["Content-Range"].split("/")[-1] if source.status == 206
                   else source.headers["Content-Length"])
    return {"filename": unquote(Path(urlsplit(url).path).name), "url": url, "size": size, "sha256": digest}


def main():
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or next(iter(TAGS)).platform != "win_amd64":
        raise SystemExit("Lock components with Windows x64 CPython 3.12.")
    versions = {}
    for name in ("requirements.txt", "requirements-inference.lock.txt"):
        for line in (ROOT / name).read_text(encoding="utf-8").splitlines():
            if "==" in line and ";" not in line:
                package, version = line.split("==")
                versions[canonicalize_name(package)] = version
    versions.update({"torch": "2.9.1", "flatbuffers": "25.12.19", "protobuf": "7.36.2"})
    names = SPEECH + EXTRA + ["transcribe-cpp", "transcribe-cpp-native", "torch"]
    with ThreadPoolExecutor(max_workers=6) as pool:
        assets = dict(pool.map(wheel, [(name, versions[name]) for name in names]))
    assets["torch-cuda"] = torch_cuda()
    release = json.loads(fetch("https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/b11457"))
    cpu, = (f for f in release["assets"] if f["name"] == "llama-b11457-bin-win-cpu-x64.zip")
    assets["llama-cpu"] = {"filename": cpu["name"], "url": cpu["browser_download_url"], "size": cpu["size"],
                           "sha256": cpu["digest"].removeprefix("sha256:")}
    for spec in json.loads((ROOT / "packaging/inference-runtime.lock.json").read_text(encoding="utf-8")):
        assets[spec["id"]] = {k: spec[k] for k in ("filename", "size", "sha256", "url")}
    for spec in assets.values():
        if not re.fullmatch("[0-9a-f]{64}", spec["sha256"]) or not spec["url"].startswith("https://"):
            raise ValueError(f"Invalid release metadata for {spec['filename']}")
    cuda = ["cuda12-runtime", "cuda12-cublas"]
    speech = ["transcribe-cpp", "transcribe-cpp-native"]
    groups = {
        "cpu": SPEECH, "nvidia": SPEECH + cuda,
        "index": ["llama-cpu"], "index-cuda": ["llama-cuda", "llama-cudart"],
        "qwen": speech, "qwen-cuda": speech + cuda + ["cuda12-nvrtc", "transcribe-cuda"],
        "transformers": EXTRA + ["torch"], "transformers-cuda": EXTRA + ["torch-cuda"],
    }
    LOCK.write_text(json.dumps({"groups": groups, "assets": dict(sorted(assets.items()))}, indent=2) + "\n",
                    encoding="utf-8", newline="\n")
    for group, keys in groups.items():
        print(group, len(keys), "assets,", sum(assets[k]["size"] for k in keys), "bytes")


if __name__ == "__main__":
    main()
