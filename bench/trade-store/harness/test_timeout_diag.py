import os, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import readbench

d = Path(tempfile.mkdtemp())
readbench.DATA = d
HERE = str(Path(readbench.__file__).resolve().parent)
STUBS = (
    f"import sys, time, faulthandler, atexit; sys.path.insert(0, {HERE!r}); import readbench; "
    "readbench.HANG_DUMP_LEAD_S = 3; "
    "readbench.remount = lambda ds: None; readbench.wait_for_disks_to_settle = lambda ds: False; "
    "readbench.disk_bytes = lambda ds: 0; "
)


def stub_child(query_body: str, after: str = "", keep_cancel: bool = True) -> str:
    """Run the real readbench.child() with the disk/ZFS I/O stubbed out and HANG_DUMP_LEAD_S shortened."""
    no_cancel = "" if keep_cancel else (
        "import types; readbench.faulthandler = types.SimpleNamespace("
        "dump_traceback_later=faulthandler.dump_traceback_later, cancel_dump_traceback_later=lambda: None); "
    )
    return (
        STUBS
        + f"readbench.make_query = lambda *a: (lambda: {query_body}); "
        + f"{no_cancel}"
        + "readbench.child('x', 'cols3', 'pa_mem', '2026-10-26'); "
        + f"{after}"
    )


os.environ.update(DISKS="sda", DATASET="none/none")

t = time.time()
rec = readbench.run_child(Path("x/2026-10-26.Z256k.c0.parquet"), "cols3", "pa_mem", "2026-10-26", "hdd-1M", 1,
                          [sys.executable, "-c", stub_child("time.sleep(30)")], timeout_s=5)
assert rec["timeout"] is True and time.time() - t < 10
assert rec["wall"] is None and "flush_s" not in rec, rec
txt = (d / "logs" / "timeout-hdd-1M-r1-2026-10-26-Z256k-cols3-pa_mem.txt").read_text()
assert "most recent call first" in txt and ("time.sleep" in txt or "<string>" in txt), txt
print("hang case OK:", txt.splitlines()[0])

rec = readbench.run_child(Path("x/2026-10-26.Z256k.c0.parquet"), "cols3", "pa_mem", "2026-10-26", "hdd-1M", 0,
                          [sys.executable, "-c", stub_child("0", "time.sleep(4)")], timeout_s=5)
assert rec["timeout"] is False and rec["error"] is None, rec
assert rec["result"] == 0 and rec["disk"] == 0 and rec["wall"] is not None and "flush_s" not in rec, rec


def child_stderr(keep_cancel: bool) -> str:
    env = {**os.environ, "CHILD_TIMEOUT_S": "5"}
    out = subprocess.run([sys.executable, "-c", stub_child("0", "time.sleep(4)", keep_cancel)],
                         capture_output=True, text=True, env=env, check=True)
    return out.stderr


assert child_stderr(keep_cancel=True) == ""
assert "most recent call first" in child_stderr(keep_cancel=False), "control: an uncancelled dump must show"
print("cancel case OK")


def one_child_stdout(main_call: str) -> str:
    code = (
        STUBS
        + "readbench.make_query = lambda *a: (lambda: 7); "
        + "atexit.register(lambda: print('INTERPRETER_SHUTDOWN', flush=True)); "
        + main_call
    )
    env = {**os.environ, "CHILD_TIMEOUT_S": "60"}
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, check=True).stdout


out = one_child_stdout("readbench.main(['readbench.py', '--one', 'x', 'cols3', 'pa_mem', '2026-10-26'])")
lines = out.splitlines()
assert lines[-1].startswith("PEAK_RSS_KIB ") and '"result": 7' in lines[-2], out
assert "INTERPRETER_SHUTDOWN" not in out, out
control = one_child_stdout("readbench.child('x', 'cols3', 'pa_mem', '2026-10-26')")
assert control.splitlines()[-1] == "INTERPRETER_SHUTDOWN", "control: a plain return runs interpreter shutdown"
print("os._exit case OK")
