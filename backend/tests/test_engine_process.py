"""The shared geometry subprocess must drain, finish and be reaped before success."""
import time

import pytest
from fastapi import HTTPException

import main


def engine(tmp_path, monkeypatch, script):
    node = main._node_bin()
    assert node, "repository checks require Node for the production geometry engine"
    path = tmp_path / "fixture.mjs"
    path.write_text(script)
    monkeypatch.setattr(main, "_ENGINE_CLI", path)
    return node


def test_stderr_larger_than_pipe_capacity_cannot_deadlock_a_completed_result(tmp_path, monkeypatch):
    node = engine(tmp_path, monkeypatch, '''
process.stderr.write("x".repeat(512 * 1024), () => {
  process.stdout.write(JSON.stringify({done: {status: "ok", area_sf: 12}}) + "\\n", () => process.exit(0));
});
''')
    assert main._engine_conversation(node, "fixture", {}, lambda *_: None, timeout_s=5) == {"status": "ok", "area_sf": 12}


@pytest.mark.parametrize("script", [
    'process.stdout.write(JSON.stringify({done: {status: "ok"}}) + "\\n"); setInterval(() => {}, 1000);',
    'process.stdout.write(JSON.stringify({done: {status: "ok"}}) + "\\n", () => process.exit(7));',
    'process.stdout.write("malformed protocol\\n"); setInterval(() => {}, 1000);',
])
def test_hung_or_failed_child_cannot_return_success_or_leave_a_wait_unbounded(tmp_path, monkeypatch, script):
    node = engine(tmp_path, monkeypatch, script)
    before = time.monotonic()
    with pytest.raises(HTTPException) as error:
        main._engine_conversation(node, "fixture", {}, lambda *_: None, timeout_s=.5)
    assert error.value.status_code == 502
    assert time.monotonic() - before < 3
