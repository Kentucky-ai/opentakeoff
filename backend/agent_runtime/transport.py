"""A trusted coordinator may bind an in-process backend transport for evaluations."""
from contextlib import contextmanager
from contextvars import ContextVar

_FACTORY = ContextVar("agent_backend_client_factory", default=None)


def client_factory():
    return _FACTORY.get()


@contextmanager
def backend_transport(factory):
    token = _FACTORY.set(factory)
    try:
        yield
    finally:
        _FACTORY.reset(token)
