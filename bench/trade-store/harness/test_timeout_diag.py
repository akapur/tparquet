import os, signal, subprocess, sys, tempfile, time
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


# A cpp reader's tpq_query is the child's own child. A timeout kills it too, so that no process keeps the copy
# open and the next child's remount does not fail as busy.
def alive(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1][0] != "Z"
    except FileNotFoundError:
        return False


def wait_dead(pid: int, within_s: float = 5.0) -> bool:
    deadline = time.time() + within_s
    while alive(pid) and time.time() < deadline:
        time.sleep(0.1)
    return not alive(pid)


hung = d / "hung_tpq_query"
hung.write_text(f"#!/bin/bash\necho $$ > {d}/tpq.pid\nexec sleep 30\n")
hung.chmod(0o755)
CPP_CHILD = STUBS + f"readbench.TPQ_QUERY = {str(hung)!r}; readbench.child('x', 'cols3', 'cpp', '2026-10-26')"
t = time.time()
rec = readbench.run_child(Path("x/2026-10-26.T256k.c0.parquet"), "cols3", "cpp", "2026-10-26", "hdd-1M", 2,
                          [sys.executable, "-c", CPP_CHILD], timeout_s=5)
assert rec["timeout"] is True and time.time() - t < 10, rec
assert wait_dead(int((d / "tpq.pid").read_text())), "a hung tpq_query outlived its child's timeout"
print("timeout kills tpq_query OK")

# Ctrl-C on the terminal reaches the parent's process group; the child and its tpq_query stop too.
(d / "tpq.pid").unlink()
PARENT = (
    f"import sys; sys.path.insert(0, {HERE!r}); import readbench; from pathlib import Path; "
    f"readbench.DATA = Path({str(d)!r}); "
    f"readbench.run_child(Path('x/2026-10-26.T256k.c0.parquet'), 'cols3', 'cpp', '2026-10-26', 'hdd-1M', 3, "
    f"[sys.executable, '-c', {CPP_CHILD!r}], timeout_s=60)"
)
parent = subprocess.Popen([sys.executable, "-c", PARENT], start_new_session=True, stderr=subprocess.PIPE, text=True)
deadline = time.time() + 10
while not ((d / "tpq.pid").exists() and (d / "tpq.pid").read_text().strip()) and time.time() < deadline:
    time.sleep(0.1)
os.killpg(parent.pid, signal.SIGINT)
_, err = parent.communicate(timeout=10)
assert parent.returncode != 0 and "KeyboardInterrupt" in err, (parent.returncode, err[-1000:])
assert wait_dead(int((d / "tpq.pid").read_text())), "tpq_query outlived a Ctrl-C of the parent"
print("Ctrl-C kills tpq_query OK")
