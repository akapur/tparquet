"""Cross-language acceptance: vectors written by one implementation, read by the others.

A vector directory holds `files/<name>.parquet` and `expected/<name>.jsonl`, the canonical
rows of `testdata/README.md`. Rust (`testdata/`, `gen-testdata`) writes its own; this script
writes the Python and Rust CLI ones and holds the Python reader. `run.sh` puts them together.

    vectors.py write-python OUT SRC...       every SRC/files/*.parquet transcoded to PCODEC, and
                                             written with the auto and base policies in row
                                             groups of ROW_GROUP rows
    vectors.py write-cli CLI OUT SRC...      every SRC vector rewritten by `tparquet encode`
                                             with the auto, pcodec and base policies
    vectors.py check-python DIR              read DIR with tparquet

A vector written under a policy is named `<name>__<policy>`.

Every check prints `<n> vectors match`, or names the first differing line and exits 1.
"""

from __future__ import annotations

import pathlib
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator

# rows per row group of the vectors written under a policy: most vectors get several
ROW_GROUP = 250


class Mismatch(Exception):
    pass


def vectors(src: pathlib.Path) -> Iterator[tuple[str, pathlib.Path, pathlib.Path]]:
    """(name, file, expected) of every vector in `src`; a file without expected rows fails."""
    files = sorted((src / "files").glob("*.parquet"))
    if not files:
        raise Mismatch(f"no files/*.parquet in {src}")
    for f in files:
        expected = src / "expected" / f"{f.stem}.jsonl"
        if not expected.is_file():
            raise Mismatch(f"{f.stem}: no expected/{f.stem}.jsonl")
        yield f.stem, f, expected


def compare(name: str, got: str, want: str) -> None:
    a, b = got.splitlines(), want.splitlines()
    for i in range(max(len(a), len(b))):
        if a[i : i + 1] != b[i : i + 1]:
            raise Mismatch(f"{name}: line {i + 1} differs from expected/{name}.jsonl")


def check(src: pathlib.Path, read: Callable[[pathlib.Path], str]) -> int:
    """Compares every vector of `src` as `read` reads it; the number of vectors."""
    n = 0
    for name, f, expected in vectors(src):
        compare(name, read(f), expected.read_text(encoding="utf-8"))
        n += 1
    return n


def joined(lines: Iterator[str]) -> str:
    return "".join(line + "\n" for line in lines)


def python_reader() -> Callable[[pathlib.Path], str]:
    import tparquet as ppc
    from tparquet import canonical

    return lambda f: joined(canonical.lines(ppc.read_table(f)))


def fresh(out: pathlib.Path) -> None:
    for sub in ("files", "expected"):
        shutil.rmtree(out / sub, ignore_errors=True)
        (out / sub).mkdir(parents=True)


def keep(out: pathlib.Path, name: str, expected: pathlib.Path) -> pathlib.Path:
    """The path of vector `name` in `out`, whose expected rows (those of its source) are copied."""
    shutil.copy(expected, out / "expected" / f"{name}.jsonl")
    return out / "files" / f"{name}.parquet"


def write_python(out: pathlib.Path, sources: list[pathlib.Path]) -> int:
    """Every vector transcoded by the Python package with the Pcodec policy, and read and
    written again with the Auto and Base policies in row groups of ROW_GROUP rows; the rows
    stay those of the source, so its expected rows are copied."""
    import tparquet as ppc

    fresh(out)
    n = 0
    for src in sources:
        for name, f, expected in vectors(src):
            ppc.transcode(f, keep(out, name, expected), target="pcodec", policy="pcodec")
            table = ppc.read_table(f)
            for policy in ("auto", "base"):
                path = keep(out, f"{name}__{policy}", expected)
                ppc.write_table(table, path, policy=policy, row_group_size=ROW_GROUP)
            n += 3
    return n


def write_cli(cli: str, out: pathlib.Path, sources: list[pathlib.Path]) -> int:
    """Every vector rewritten by the Rust CLI (`tparquet encode`) with each policy."""
    fresh(out)
    n = 0
    for src in sources:
        for name, f, expected in vectors(src):
            for policy in ("auto", "pcodec", "base"):
                path = keep(out, f"{name}__{policy}", expected)
                done = subprocess.run([cli, "encode", f, path, "--policy", policy], capture_output=True, text=True)
                if done.returncode != 0:
                    raise Mismatch(f"{name}: tparquet encode --policy {policy}: {done.stderr.strip()}")
                n += 1
    return n


def main(argv: list[str]) -> int:
    try:
        match argv:
            case ["write-python", out, *srcs] if srcs:
                print(f"{write_python(pathlib.Path(out), [pathlib.Path(s) for s in srcs])} vectors written")
            case ["write-cli", cli, out, *srcs] if srcs:
                print(f"{write_cli(cli, pathlib.Path(out), [pathlib.Path(s) for s in srcs])} vectors written")
            case ["check-python", src]:
                print(f"{check(pathlib.Path(src), python_reader())} vectors match")
            case _:
                print(__doc__, file=sys.stderr)
                return 2
    except Mismatch as e:
        print(f"vectors.py: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
