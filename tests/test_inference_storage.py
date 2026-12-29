import io

import pytest

from tools.dedupe_inference import dedupe
from tools.fetch_inference_runtime import install_file


def write(path, data=b"original"):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(data)
    return path


def test_native_sharing_and_subsequent_cuda_update(tmp_path):
    name = "nvidia/cublas/bin/cublas64_12.dll"
    source = write(tmp_path / ".venv-inference/Lib/site-packages" / name)
    frozen = write(tmp_path / "vendor/inference/_internal" / name)
    bundled = write(tmp_path / "vendor/cuda12" / source.name)
    assert dedupe(tmp_path) == (2, 16)
    assert not source.samefile(frozen)
    assert dedupe(tmp_path, apply=True) == (2, 16)
    assert source.samefile(frozen) and source.samefile(bundled)
    assert dedupe(tmp_path, apply=True) == (0, 0)
    install_file(io.BytesIO(b"new DLL"), bundled)
    assert bundled.read_bytes() == b"new DLL"
    assert source.read_bytes() == frozen.read_bytes() == b"original"
    assert list(bundled.parent.iterdir()) == [bundled]


def test_native_sharing_skips_different_content_and_data_files(tmp_path):
    for name, content in [("engine.dll", b"modified"), ("config.json", b"original")]:
        write(tmp_path / ".venv-inference/Lib/site-packages" / name)
        write(tmp_path / "vendor/inference/_internal" / name, content)
    assert dedupe(tmp_path, apply=True) == (0, 0)


def test_native_sharing_keeps_original_on_replace_failure(tmp_path, monkeypatch):
    write(tmp_path / ".venv-inference/Lib/site-packages/module.pyd")
    target = write(tmp_path / "vendor/inference/_internal/module.pyd")

    def busy(*args):
        raise PermissionError("busy")

    monkeypatch.setattr("tools.dedupe_inference.os.replace", busy)
    assert dedupe(tmp_path, apply=True) == (0, 0)
    with pytest.raises(PermissionError):
        install_file(io.BytesIO(b"replacement"), target)
    assert target.read_bytes() == b"original"
    assert list(target.parent.iterdir()) == [target]
    assert target.stat().st_nlink == 1
