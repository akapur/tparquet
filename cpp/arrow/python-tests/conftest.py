"""Shared helpers of the pyarrow fork's tests: the conformance vectors in testdata/ and the
canonical JSON writer (canonical.py, beside this file)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import canonical

ROOT = Path(__file__).resolve().parents[3]
TESTDATA = ROOT / "testdata"


def manifest() -> list[dict[str, Any]]:
    """Every file entry of testdata/files/manifest.json."""
    return json.loads((TESTDATA / "files" / "manifest.json").read_text())["files"]


def pcodec_files() -> list[dict[str, Any]]:
    """The entries of the files with at least one PCODEC column."""
    return [f for f in manifest() if any("PCODEC" in c["codecs"] for c in f["columns"])]
