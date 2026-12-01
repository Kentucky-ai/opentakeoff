"""Jev is removed from the app (owner, 2026-11-21: "I told you to remove Jev it shouldn't exist"): its hatch read, its
shadow check, its settings, its OTP_JEV_* environment, its model route and its tests are gone. The plan readers that
shared its helpers read a sheet's words and lines through plan_words.py.

"jev" may appear nowhere in the app's own text: backend/, frontend/src, mcp/, desktop/ (case-insensitive, not inside
a longer word, so jev_hatch, OTP_JEV_KEY and jev-shadow all count). Only CHANGELOG lines, which record history, are
allowed."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORD = re.compile(r"(?<![A-Za-z])jev(?![A-Za-z])", re.I)
SKIP_DIRS = {"node_modules", ".git", "__pycache__", "target", ".venv", "dist", "build", "static"}
BINARY = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".icns", ".pdf", ".gz", ".zip", ".woff", ".woff2", ".ttf",
          ".otf", ".onnx", ".bin", ".sqlite3", ".db", ".heic", ".tif", ".tiff", ".dwg", ".dxf", ".xlsx", ".docx"}


TOPS = ("backend", "frontend/src", "mcp", "desktop")


def _files():
    """The tracked files (caches and virtualenvs are not the app); every file when there is no git checkout."""
    import subprocess
    try:
        out = subprocess.run(["git", "ls-files", "-z", *TOPS], cwd=ROOT, capture_output=True, check=True, timeout=60).stdout
        return [ROOT / p for p in out.decode().split("\0") if p]
    except (OSError, subprocess.SubprocessError):
        return [f for top in TOPS for f in (ROOT / top).rglob("*")]


def _text_files():
    for f in _files():
        if not f.is_file() or f.suffix.lower() in BINARY or SKIP_DIRS & set(f.relative_to(ROOT).parts):
            continue
        if f == pathlib.Path(__file__).resolve():
            continue              # this file names what it forbids
        try:
            yield f, f.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue              # not text


def test_jev_appears_nowhere_in_the_app():
    hits = []
    for f, text in _text_files():
        changelog = f.name.upper().startswith("CHANGELOG")
        for n, line in enumerate(text.splitlines(), 1):
            if WORD.search(line) and not changelog:
                hits.append(f"{f.relative_to(ROOT)}:{n}: {line.strip()[:120]}")
    assert hits == []


def test_the_removed_modules_and_settings_are_gone():
    import importlib.util

    import settings
    for name in ("jev_check", "jev_hatch"):
        assert importlib.util.find_spec(name) is None
    assert not [k for k in settings.DEFAULTS if WORD.search(k)]
