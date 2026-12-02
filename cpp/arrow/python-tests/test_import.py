"""The wheel's bundled Arrow libraries find each other without LD_LIBRARY_PATH: each carries a
$ORIGIN RUNPATH (build.sh python sets ARROW_RPATH_ORIGIN), so libarrow_dataset.so finds
libparquet.so and libarrow_acero.so next to it."""

from __future__ import annotations

import os
import subprocess
import sys


def test_modules_import_without_ld_library_path() -> None:
    env = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}
    code = "import pyarrow.dataset, pyarrow.acero, pyarrow.parquet, pyarrow.compute"
    result = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
