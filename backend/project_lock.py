"""Reentrant project write lock, with a SQL transaction when storage is enabled.

Hold this across every read-modify-write of model.json, decisions.json or
project.json. Lock order: project_write_lock, then main._ANN_LOCK, then
store._LOCK. File mode uses a process-local lock. Collaboration mode also holds
the Postgres project row across reads, changes and commit. Other workspace state
still requires one process until Phase 5 exits (docs/COLLABORATION_PLAN.md).
"""
import threading
import weakref

_GUARD = threading.Lock()
# Weak values: a project's lock lives while anyone holds or awaits it, then goes. A plain dict
# kept one lock per project id ever named (any request path) for the life of the process. Two
# callers always share one lock: the second finds the first's while the first still holds it.
_LOCKS: "weakref.WeakValueDictionary[str, threading.RLock]" = weakref.WeakValueDictionary()
_DATABASE_LOCKS: "weakref.WeakValueDictionary[str, _DatabaseProjectLock]" = weakref.WeakValueDictionary()


class _DatabaseProjectLock:
    def __init__(self, project_id, local):
        self.project_id = project_id
        self.local = local
        self.state = threading.local()

    def __enter__(self):
        from collab.team_gate import team
        project_transaction = team("project").project_transaction

        self.local.acquire()
        manager = project_transaction(self.project_id)
        try:
            manager.__enter__()
        except BaseException:
            self.local.release()
            raise
        if not hasattr(self.state, "stack"):
            self.state.stack = []
        self.state.stack.append(manager)
        return self

    def __exit__(self, *exception):
        try:
            return self.state.stack.pop().__exit__(*exception)
        finally:
            self.local.release()


def project_write_lock(project_id: str) -> threading.RLock:
    from collab.config import enabled

    with _GUARD:
        lk = _LOCKS.get(project_id)
        if lk is None:
            lk = _LOCKS[project_id] = threading.RLock()
        if not enabled():
            return lk
        database_lock = _DATABASE_LOCKS.get(project_id)
        if database_lock is None:
            database_lock = _DATABASE_LOCKS[project_id] = _DatabaseProjectLock(project_id, lk)
        return database_lock
