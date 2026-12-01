"""Page workers end with the app that started them (child_guard.die_with_parent, which plumbing's own copy of this fix
duplicated: one implementation, the pool initializer page_workers._init_worker).

Live 2026-11-21: an app killed mid-read (SIGKILL / the OOM killer / a crash) left its spawn pool workers waiting on the
pool's queue for good; 134 of them from stopped apps held 12 GB and the OOM killer took down a neighbouring service."""
import os
import signal
import subprocess
import sys
import textwrap
import time

import pytest

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PARENT = textwrap.dedent('''
    import os, sys, time
    sys.path.insert(0, {backend!r}); sys.path.insert(0, {here!r})
    if __name__ == "__main__":
        import page_workers
        print("PARENT", os.getpid(), flush=True)
        page_workers.run("slow_job:slow", [(i,) for i in range(4)], workers=3)
''')
SLOW = "import os, time\ndef slow(i):\n    print('WORKER', os.getpid(), flush=True)\n    time.sleep(600)\n    return i\n"


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:   # a zombie is gone for our purpose
        return open(f"/proc/{pid}/stat").read().split(") ")[1][0] != "Z"
    except OSError:
        return True


@pytest.mark.skipif(sys.platform != "linux", reason="reads /proc")
def test_workers_exit_when_the_app_that_started_them_is_killed(tmp_path):
    (tmp_path / "slow_job.py").write_text(SLOW)
    (tmp_path / "parent.py").write_text(PARENT.format(backend=BACKEND, here=str(tmp_path)))
    out = open(tmp_path / "out.txt", "w+")
    p = subprocess.Popen([sys.executable, str(tmp_path / "parent.py")], stdout=out, stderr=subprocess.STDOUT,
                         start_new_session=True)
    workers: list[int] = []
    try:
        for _ in range(300):
            time.sleep(0.1)
            out.seek(0)
            workers = [int(line.split()[1]) for line in out.read().splitlines() if line.startswith("WORKER")]
            if len(workers) >= 3:
                break
        assert len(workers) >= 3, open(tmp_path / "out.txt").read()[-2000:]
        p.send_signal(signal.SIGKILL)
        p.wait(10)
        deadline = time.time() + 10
        while time.time() < deadline and any(_alive(w) for w in workers):
            time.sleep(0.2)
        assert [w for w in workers if _alive(w)] == []
    finally:
        for w in workers:
            try:
                os.kill(w, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if p.poll() is None:
            p.kill()


def test_a_pool_still_returns_results_in_order():
    import page_workers
    assert page_workers.run("os.path:basename", [("/a/x",), ("/b/y",), ("/c/z",)], workers=2) == ["x", "y", "z"]
