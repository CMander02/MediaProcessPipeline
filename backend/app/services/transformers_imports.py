"""Overlap independent imports during the first Windows Transformers task."""

from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from importlib import import_module
from importlib.metadata import PackageNotFoundError, version
from importlib.util import find_spec
from typing import Iterator


def _dependencies(aligner: bool) -> list[str]:
    if sys.platform != "win32" or "transformers" in sys.modules:
        return []
    if aligner and "qwen_asr" in sys.modules:
        return []
    # Keep this specific to the measured import graph. Other versions use
    # their own normal import order, including optional dependency checks.
    try:
        if version("transformers") != "4.57.6" or not version("torch").startswith("2.8."):
            return []
        if aligner and version("qwen-asr") != "0.0.6":
            return []
    except PackageNotFoundError:
        return []
    names = ["torch._dynamo"]  # transformers.masking_utils
    if find_spec("sklearn") is not None:
        try:
            version("scikit-learn")
        except PackageNotFoundError:
            pass
        else:
            names.append("sklearn.metrics")  # generation.candidate_generator
    return [name for name in names if name not in sys.modules]


@contextmanager
def parallel_transformers_imports(*, aligner: bool = False) -> Iterator[None]:
    """Call after importing torch. Python's module locks join each import on use."""
    names = _dependencies(aligner)
    if not names:
        yield
        return
    with ThreadPoolExecutor(max_workers=len(names), thread_name_prefix="hf-import") as pool:
        jobs = [pool.submit(import_module, name) for name in names]
        yield
        for job in jobs:
            job.result()
