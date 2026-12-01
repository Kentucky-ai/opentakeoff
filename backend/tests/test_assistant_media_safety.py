"""No provider calls: source hints and a bounded local transcription worker."""
import json
import subprocess

import pytest

import transcribe


def test_local_transcription_deadline_is_a_recoverable_error(monkeypatch, tmp_path):
    audio = tmp_path / "clip.webm"
    audio.write_bytes(b"fictional audio")
    monkeypatch.setattr(transcribe, "is_available", lambda: True)
    def timeout(cmd, **kwargs):
        assert kwargs["timeout"] == 60
        raise subprocess.TimeoutExpired(cmd, 60)
    monkeypatch.setattr(transcribe.subprocess, "run", timeout)
    with pytest.raises(RuntimeError, match="transcription timed out; try a shorter recording"):
        transcribe.transcribe(audio, timeout=60)


def test_local_transcription_success_keeps_existing_behavior(monkeypatch, tmp_path):
    audio = tmp_path / "clip.m4a"
    audio.write_bytes(b"fictional audio")
    monkeypatch.setattr(transcribe, "is_available", lambda: True)
    def complete(cmd, **kwargs):
        from pathlib import Path
        assert kwargs["timeout"] is None, "uploaded site walks retain their existing worker behavior"
        output = Path(cmd[cmd.index("--output-dir") + 1]) / "out.txt"
        output.write_text("Room two has LVT-1")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
    monkeypatch.setattr(transcribe.subprocess, "run", complete)
    assert transcribe.transcribe(audio) == "Room two has LVT-1"


def test_transcription_route_keeps_local_work_off_the_event_loop(monkeypatch):
    import asyncio
    import io
    import threading
    from pathlib import Path
    from starlette.datastructures import UploadFile
    import main

    paths = []
    main_thread = threading.get_ident()
    monkeypatch.setattr(transcribe, "is_available", lambda: True)
    def local_worker(path, *, timeout):
        assert threading.get_ident() != main_thread
        assert timeout == 60
        paths.append(path)
        assert Path(path).read_bytes() == b"fictional audio"
        return "Room two has LVT-1"
    monkeypatch.setattr(transcribe, "transcribe", local_worker)
    out = asyncio.run(main.transcribe_audio(UploadFile(io.BytesIO(b"fictional audio"), filename="clip.m4a"), None))
    assert out == {"text": "Room two has LVT-1"}
    assert not Path(paths[0]).exists(), "the recording is removed after the bounded worker finishes"
