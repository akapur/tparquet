"""How the wheel's Arrow is built, where it decides read speed (measured 2026-12-01, P2's G3).

Ubuntu's GCC predefines _FORTIFY_SOURCE=3, which turns every memcpy of Arrow's string kernels
into a checked call: the dictionary-to-dense cast of a day's ticker column took 2.1 s against
0.67 s for the stock wheel (built by manylinux's GCC, which has no such default). build.sh
undefines it. Both allocators are built in: mimalloc (first in Arrow's list, so the default,
as in the stock wheel) is faster below about 8 threads, jemalloc above
(ARROW_DEFAULT_MEMORY_POOL=jemalloc)."""

from __future__ import annotations

import os
import subprocess
import sys

import pyarrow as pa


def test_fortify_source_is_off() -> None:
    assert "-D_FORTIFY_SOURCE=0" in pa.cpp_build_info.compiler_flags


def test_mimalloc_and_jemalloc_are_built_in() -> None:
    assert pa.mimalloc_memory_pool().backend_name == "mimalloc"
    assert pa.jemalloc_memory_pool().backend_name == "jemalloc"


def _default_backend(env_value: str | None) -> str:
    env = {k: v for k, v in os.environ.items() if k != "ARROW_DEFAULT_MEMORY_POOL"}
    if env_value is not None:
        env["ARROW_DEFAULT_MEMORY_POOL"] = env_value
    code = "import pyarrow as pa; print(pa.default_memory_pool().backend_name)"
    result = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


def test_default_pool_is_mimalloc() -> None:
    assert _default_backend(None) == "mimalloc"


def test_env_selects_jemalloc() -> None:
    assert _default_backend("jemalloc") == "jemalloc"
