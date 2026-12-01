"""Reentrant costbook writer lock, shared by file-backed worker processes."""
import os
import threading
import time

from platform_compat import fcntl  # fcntl on POSIX, an msvcrt-backed stand-in on Windows


class CostbookLock:
    def __init__(self, recover=lambda: None):
        self.thread_lock = threading.RLock()
        self.state = threading.local()
        self.recover = recover

    def __enter__(self):
        self.thread_lock.acquire()
        depth = getattr(self.state, 'depth', 0)
        if depth:
            self.state.depth = depth + 1
            return self
        descriptor = None
        try:
            if fcntl is not None:
                import company_library as lib
                root = lib.root()
                root.mkdir(parents=True, exist_ok=True)
                descriptor = os.open(root / '.costbook.lock', os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0), 0o600)
                deadline = time.monotonic() + 10
                while True:
                    try:
                        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            raise lib.LibraryError(409, 'cost library is busy; retry after the current edit finishes')
                        time.sleep(.02)
            self.state.descriptor = descriptor
            self.state.depth = 1
            self.recover()
            return self
        except BaseException:
            self.state.depth = 0
            self.state.descriptor = None
            if descriptor is not None:
                os.close(descriptor)
            self.thread_lock.release()
            raise

    def __exit__(self, *error):
        try:
            self.state.depth -= 1
            if not self.state.depth and self.state.descriptor is not None:
                try:
                    fcntl.flock(self.state.descriptor, fcntl.LOCK_UN)
                finally:
                    os.close(self.state.descriptor)
                    self.state.descriptor = None
        finally:
            self.thread_lock.release()
