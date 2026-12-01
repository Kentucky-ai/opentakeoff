"""Optional third-party packages, imported on first use.

psycopg is optional: the Postgres collaboration store is a multi-seat server feature the local app (OTP_LOCAL=1)
does not need. Modules that need such a package bind a ``lazy_module`` at import time instead of importing the package, so the module (and the
app) imports without the package; the real import happens on the first attribute access, i.e. only on a code
path that actually uses the feature, where a missing package raises the normal ImportError.

``except (pkg.Error, OSError)`` clauses evaluate ``pkg.Error`` only when an exception reaches them. For those,
``exceptions=`` names stand-in classes that are used when the package is absent: nothing can raise them, so
the clause is inert instead of turning a local OSError into an ImportError.
"""
from __future__ import annotations

import importlib
import threading
import types


class LazyModule(types.ModuleType):
    def __init__(self, name: str, exceptions: tuple[str, ...] = ()):
        super().__init__(name)
        self.__dict__["_lazy_target"] = None
        self.__dict__["_lazy_exceptions"] = exceptions
        self.__dict__["_lazy_lock"] = threading.Lock()

    def _load(self):
        target = self.__dict__["_lazy_target"]
        if target is None:
            with self.__dict__["_lazy_lock"]:
                target = self.__dict__["_lazy_target"]
                if target is None:
                    target = importlib.import_module(self.__name__)
                    self.__dict__["_lazy_target"] = target
        return target

    def __getattr__(self, attribute: str):
        try:
            return getattr(self._load(), attribute)
        except ImportError:
            if attribute in self.__dict__["_lazy_exceptions"]:
                stand_in = type(attribute, (Exception,), {"__module__": f"{self.__name__} (not installed)"})
                self.__dict__[attribute] = stand_in  # stable identity for repeated except clauses
                return stand_in
            raise

    def __setattr__(self, attribute: str, value) -> None:
        # monkeypatching a lazy module patches the real one, exactly as it did when it was imported eagerly
        setattr(self._load(), attribute, value)

    def __delattr__(self, attribute: str) -> None:
        delattr(self._load(), attribute)

    def __dir__(self):
        return dir(self._load())

    def __repr__(self) -> str:
        loaded = self.__dict__["_lazy_target"] is not None
        return f"<lazy module {self.__name__!r} ({'loaded' if loaded else 'not loaded'})>"


def lazy_module(name: str, *, exceptions: tuple[str, ...] = ()) -> LazyModule:
    return LazyModule(name, exceptions)


def available(name: str) -> bool:
    """Whether a package can be imported, without importing it."""
    import importlib.util
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def Jsonb(obj, dumps=None):
    """``psycopg.types.json.Jsonb``, resolved on first use (only Postgres-backed paths build one)."""
    from psycopg.types.json import Jsonb as _Jsonb
    return _Jsonb(obj) if dumps is None else _Jsonb(obj, dumps)
