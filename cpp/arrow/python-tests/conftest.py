"""Shared helpers of the pyarrow fork's tests: the conformance vectors in testdata/ and the
canonical JSON writer of the Python package, loaded by file path so that the fork venv does
not need the tparquet package (whose import loads its Rust extension)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
TESTDATA = ROOT / "testdata"


def _load_canonical() -> ModuleType:
    path = ROOT / "python" / "src" / "tparquet" / "canonical.py"
    spec = importlib.util.spec_from_file_location("tparquet_canonical", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


canonical = _load_canonical()


def manifest() -> list[dict[str, Any]]:
    """Every file entry of testdata/files/manifest.json."""
    return json.loads((TESTDATA / "files" / "manifest.json").read_text())["files"]


def pcodec_files() -> list[dict[str, Any]]:
    """The entries of the files with at least one PCODEC column."""
    return [f for f in manifest() if any("PCODEC" in c["codecs"] for c in f["columns"])]
