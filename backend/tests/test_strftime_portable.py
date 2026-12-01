"""No glibc-only strftime flags in backend code: "%-d" / "%-m" (no zero padding) raise ValueError ("Invalid format string")
on Windows, so a Windows desktop crashed where Linux printed a date (CI 2026-11-21, local-crossplatform on windows-latest:
26 failures from the mail corpus, and the canvas export stamp and job alerts would have failed the same way).
Build an unpadded day or month from .day / .month instead.

Strings and f-string format specs are read through the tokenizer, so comments never count; "%%" is an escaped percent and
a percentage written after a number ("a 10%-waste job") is prose, not a directive."""
import io
import re
import tokenize
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
DASH_FLAG = re.compile(r"(?<![%\d])%-[A-Za-z]")
STRINGS = {tokenize.STRING} | {getattr(tokenize, n) for n in ("FSTRING_MIDDLE",) if hasattr(tokenize, n)}


def dash_flags(text: str) -> list[int]:
    lines = []
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type in STRINGS and DASH_FLAG.search(tok.string):
            lines.append(tok.start[0])
    return lines


def test_no_backend_code_uses_a_glibc_only_strftime_flag():
    found = []
    for path in sorted(BACKEND.rglob("*.py")):
        if "node_modules" in path.parts or ".venv" in path.parts or path == Path(__file__).resolve():
            continue   # this file names the flag on purpose
        found += [f"{path.relative_to(BACKEND)}:{n}" for n in dash_flags(path.read_text(encoding="utf-8"))]
    assert found == [], f"Windows refuses %-<letter>; use .day / .month: {found}"


def test_the_guard_sees_what_it_should():
    assert dash_flags('x = d.strftime("%B %-d, %Y")\n') == [1]
    assert dash_flags('x = f"{d:%-m/%-d}"\n') == [1]
    assert dash_flags('x = "a 10%-waste job and 57%%-recall"  # %-d in a comment\n') == []
