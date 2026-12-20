"""Only the first supported model load fans out independent dependencies."""

import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.services import transformers_imports as imports  # noqa: E402
from app.services.recognition import qwen_imports  # noqa: E402


@pytest.fixture
def packages(monkeypatch):
    versions = {
        "transformers": "4.57.6", "torch": "2.8.0+cu128",
        "qwen-asr": "0.0.6", "scikit-learn": "1.9.0",
    }

    def version(name):
        if name not in versions:
            raise imports.PackageNotFoundError(name)
        return versions[name]

    monkeypatch.setattr(imports, "sys", SimpleNamespace(platform="win32", modules={}))
    monkeypatch.setattr(imports, "version", version)
    monkeypatch.setattr(imports, "find_spec", lambda name: object())
    return versions


@pytest.mark.parametrize("aligner", [True, False])
def test_dependencies_overlap_and_join_before_model_load(monkeypatch, packages, aligner):
    names = {"torch._dynamo", "sklearn.metrics"}
    barrier = threading.Barrier(len(names) + 1, timeout=5)
    workers = []

    def load(name):
        workers.append((name, threading.current_thread()))
        barrier.wait()

    monkeypatch.setattr(imports, "import_module", load)
    with imports.parallel_transformers_imports(aligner=aligner):
        barrier.wait()
    assert {name for name, _ in workers} == names
    assert all(not thread.is_alive() for _, thread in workers)


def test_skip_optional_missing_and_already_loaded_packages(monkeypatch, packages):
    packages.pop("scikit-learn")
    assert imports._dependencies(False) == ["torch._dynamo"]
    imports.sys.modules["torch._dynamo"] = object()
    assert not imports._dependencies(True)
    imports.sys.modules["qwen_asr"] = object()
    assert not imports._dependencies(True)
    imports.sys.modules["transformers"] = object()
    monkeypatch.setattr(imports, "ThreadPoolExecutor", lambda **kw: pytest.fail("warm load"))
    with imports.parallel_transformers_imports():
        pass


@pytest.mark.parametrize(
    "change", ["linux", "darwin", "torch", "transformers", "qwen-asr", "missing"],
)
def test_unknown_import_graph_keeps_native_order(packages, change):
    if change in {"linux", "darwin"}:
        imports.sys.platform = change
    elif change == "missing":
        packages.pop("qwen-asr")
    else:
        packages[change] = "99.0"
    assert not imports._dependencies(True)


def test_dependency_errors_are_not_hidden(monkeypatch, packages):
    def broken(name):
        raise ImportError(name)

    monkeypatch.setattr(imports, "import_module", broken)
    with pytest.raises(ImportError, match="torch._dynamo"):
        with imports.parallel_transformers_imports():
            pass
    with pytest.raises(ValueError, match="model import"):
        with imports.parallel_transformers_imports():
            raise ValueError("model import")


def test_start_aligner_import_returns_before_module_load_and_skips_repeats(monkeypatch):
    from app.services.recognition import alignment

    started, finish = threading.Event(), threading.Event()

    def load():
        started.set()
        assert finish.wait(5)
        return "torch", "aligner"

    monkeypatch.setattr(alignment, "sys", SimpleNamespace(platform="linux", modules={}))
    monkeypatch.setattr(alignment, "_import_aligner", load)
    assert alignment.start_aligner_import() is None
    alignment.sys.platform = "win32"
    job = alignment.start_aligner_import()
    try:
        assert started.wait(5)
        assert not job.done()
    finally:
        finish.set()
    assert job.result(timeout=5) == ("torch", "aligner")
    alignment.sys.modules["qwen_asr"] = object()
    assert alignment.start_aligner_import() is None


@pytest.fixture
def qwen_package(tmp_path, monkeypatch):
    # Exercise normal Python package loading without importing torch or DyNet.
    names = ("qwen_asr", "qwen_asr.inference", qwen_imports._ALIGNER, "nagisa")
    old = {key: sys.modules.pop(key) for key in names if key in sys.modules}
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(qwen_imports, "version", lambda name: "0.0.6")
    folder = tmp_path / "qwen_asr" / "inference"
    folder.mkdir(parents=True)
    (folder.parent / "__init__.py").write_text(
        "from .inference.qwen3_forced_aligner import Qwen3ForcedAligner\n"
    )
    (folder / "__init__.py").touch()
    (folder / "qwen3_forced_aligner.py").write_text(
        "import nagisa\n"
        "from collections import Counter\n"
        "def Qwen3ForcedAligner(text, language):\n"
        "    return nagisa.tagging(text) if language == 'ja' else Counter(text)\n"
    )
    (tmp_path / "nagisa.py").write_text(
        "def tagging(text):\n    return (text, tagging)\n"
    )
    hooks = sys.meta_path.copy()
    try:
        yield folder
    finally:
        for name in names:
            sys.modules.pop(name, None)
        sys.modules.update(old)
        assert sys.meta_path == hooks


def test_only_japanese_alignment_imports_nagisa(qwen_package):
    with ThreadPoolExecutor(max_workers=4) as pool:
        instances = list(pool.map(lambda _: qwen_imports.import_forced_aligner(), range(8)))
        align = instances[0]
        assert all(instance is align for instance in instances)
        assert align("汉字", "zh") == {"汉": 1, "字": 1}
        assert align("A", "en") == {"A": 1}
        assert "nagisa" not in sys.modules
        results = list(pool.map(lambda _: align("今日は", "ja"), range(8)))
        assert results == [("今日は", sys.modules["nagisa"].tagging)] * 8


def test_aligner_native_import_for_unknown_package_version(qwen_package, monkeypatch):
    monkeypatch.setattr(qwen_imports, "version", lambda name: "1.0.0")
    qwen_imports.import_forced_aligner()
    assert "nagisa" in sys.modules


def test_import_error_restores_hooks_without_fake_module(qwen_package):
    (qwen_package / "qwen3_forced_aligner.py").write_text(
        "import nagisa\nraise ImportError('broken upstream')\n"
    )
    with pytest.raises(ImportError, match="broken upstream"):
        qwen_imports.import_forced_aligner()
    assert "nagisa" not in sys.modules
