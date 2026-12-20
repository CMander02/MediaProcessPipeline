"""Keep Nagisa and its DyNet weights out of non-Japanese Qwen alignments."""

from __future__ import annotations

import builtins
import sys
from importlib.machinery import PathFinder, SourceFileLoader
from importlib.metadata import PackageNotFoundError, version
from threading import Lock
from types import SimpleNamespace

_ALIGNER = "qwen_asr.inference.qwen3_forced_aligner"
_lock = Lock()


def _tag_japanese(text):
    import nagisa

    return nagisa.tagging(text)


def _aligner_import(name, globals=None, locals=None, fromlist=(), level=0):
    # qwen-asr 0.0.6 imports nagisa eagerly but only uses tagging() in
    # tokenize_japanese. Leave Python's normal import lock and cache in charge.
    if name == "nagisa" and level == 0 and not fromlist:
        return SimpleNamespace(tagging=_tag_japanese)
    return builtins.__import__(name, globals, locals, fromlist, level)


class _AlignerLoader(SourceFileLoader):
    @classmethod
    def find_spec(cls, fullname, path=None, target=None):
        if fullname != _ALIGNER:
            return None
        spec = PathFinder.find_spec(fullname, path, target)
        if spec and type(spec.loader) is SourceFileLoader:
            spec.loader = cls(fullname, spec.loader.path)
        return spec

    def exec_module(self, module):
        # Scope the override to this source module. Other threads can still
        # import the real nagisa. Never install a placeholder in sys.modules.
        local_builtins = dict(vars(builtins), __import__=_aligner_import)
        module.__builtins__ = local_builtins
        try:
            super().exec_module(module)
        finally:
            local_builtins["__import__"] = builtins.__import__
            module.__builtins__ = vars(builtins)


def import_forced_aligner():
    """Use native imports for unknown versions, custom loaders and warm calls."""
    with _lock:
        defer = _ALIGNER not in sys.modules and "nagisa" not in sys.modules
        try:
            defer = defer and PathFinder in sys.meta_path and version("qwen-asr") == "0.0.6"
        except PackageNotFoundError:
            defer = False
        if defer:
            sys.meta_path.insert(sys.meta_path.index(PathFinder), _AlignerLoader)
        try:
            from qwen_asr import Qwen3ForcedAligner

            return Qwen3ForcedAligner
        finally:
            if defer:
                sys.meta_path.remove(_AlignerLoader)
