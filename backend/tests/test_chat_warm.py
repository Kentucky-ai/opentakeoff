"""The chat stack is loaded when the server starts and a project's turn context when it is opened, not on the first
question (live 2026-10-29: ~5 s of our code before a new session's first model call)."""
import chat_warm


def test_off_in_tests_and_scripts(monkeypatch):
    monkeypatch.setenv("OTP_CHAT_WARM", "0")
    assert not chat_warm.enabled()
    assert not chat_warm.warm_project("proj-a")


def test_a_project_is_warmed_at_most_once_per_interval(monkeypatch):
    monkeypatch.setenv("OTP_CHAT_WARM", "1")
    ran = []
    monkeypatch.setattr(chat_warm, "_warm_project", lambda pid: ran.append(pid))
    class Inline:
        def __init__(self, target, args, **_):
            self.target, self.args = target, args
        def start(self):
            self.target(*self.args)
    monkeypatch.setattr(chat_warm.threading, "Thread", Inline)
    chat_warm._PROJECT_AT.clear()
    assert chat_warm.warm_project("proj-a")
    assert not chat_warm.warm_project("proj-a")          # opened again within the interval: nothing re-read
    assert not chat_warm.warm_project("../escape")
    assert ran == ["proj-a"]


def test_the_process_warm_up_loads_every_listed_module_and_the_question_vocabulary():
    out = chat_warm.warm_process()
    assert out["missing"] == []
    from project_record import concepts
    assert concepts._index.cache_info().currsize == 1
