"""Import formats decided 2026-11-21: decimal commas read only when a whole column is written that way (never guessed
per value), and iPhone HEIC photos converted on read when the converter is installed, with a plain error when not."""
import io
import sys
from pathlib import Path

import pytest

import company_library as lib
import costbook
import costbook_imports


def _prices(preview):
    return {c["after"]["name"]: c["after"]["unit_cost"] for c in preview["diff"]}


# ── decimal commas ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_column_written_in_decimal_commas_reads_them_as_decimal_points():
    data = "Name;Unit;Price\nFictional tile;SF;12,5\nFictional membrane;ROLL;1.234,50\nFictional grout;BAG;\"$3,25\"\n".encode()
    preview = costbook.preview("items", data, "eu.csv")
    assert not preview["row_errors"]
    assert _prices(preview) == {"Fictional tile": 12.5, "Fictional membrane": 1234.5, "Fictional grout": 3.25}
    assert any("Decimal commas read as decimal points" in w and "Price" in w for w in preview["warnings"])


def test_a_mixed_column_is_never_guessed_and_keeps_asking():
    data = "Name;Price\nFictional tile;12,5\nFictional base;12.50\n".encode()
    preview = costbook.preview("items", data, "mixed.csv")
    assert [e["row"] for e in preview["row_errors"]] == [2], "12,5 beside 12.50: the column states no convention"
    assert not any("Decimal commas" in w for w in preview["warnings"])


def test_a_thousands_comma_is_never_read_as_a_decimal():
    data = "Name;Price\nFictional tile;12,5\nFictional membrane;\"12,500\"\n".encode()
    preview = costbook.preview("items", data, "ambiguous.csv")
    # "12,500" may be twelve thousand five hundred or twelve and a half: the column is not converted
    assert [e["row"] for e in preview["row_errors"]] == [2]
    assert _prices(preview)["Fictional membrane"] == 12500


def test_decimal_commas_keep_the_unit_written_with_the_price():
    data = "Name;Price\nFictional tile;12,5 /SF\nFictional base;1,62 /LF\n".encode()
    preview = costbook.preview("items", data, "units.csv")
    rows = {c["after"]["name"]: (c["after"]["unit"], c["after"]["unit_cost"]) for c in preview["diff"]}
    assert rows == {"Fictional tile": ("sf", 12.5), "Fictional base": ("lf", 1.62)}


# ── HEIC photos: the operating system's own decoder, never a bundled one ─────────────────────────────────────────────

HEIC_HEADER = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic"
PHOTO = Path(__file__).parent / "fixtures" / "cost_imports" / "tile_quote_photo.png"


def _jpeg():
    from PIL import Image
    buf = io.BytesIO()
    Image.open(PHOTO).convert("RGB").save(buf, "JPEG", quality=92)
    return buf.getvalue()


def test_heic_is_offered_and_a_non_heic_file_is_refused_as_such():
    assert ".heic" in costbook.summary()["import_formats"]
    with pytest.raises(lib.LibraryError, match="isn't a HEIC photo"):
        costbook.preview("items", b"\x89PNG not really", "quote.heic")


def test_macos_converts_heic_with_sips_as_an_argument_list(monkeypatch):
    import subprocess
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        Path(command[command.index("--out") + 1]).write_bytes(_jpeg())
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/sips" if name == "sips" else None)
    monkeypatch.setattr(subprocess, "run", fake_run)
    jpeg = costbook_imports.heic_to_jpeg(HEIC_HEADER + b"\x00" * 64)
    assert jpeg[:2] == b"\xff\xd8"
    (command, kwargs), = calls
    assert command[:4] == ["/usr/bin/sips", "-s", "format", "jpeg"] and command[4].endswith("photo.heic")
    assert kwargs["shell"] is False and kwargs["timeout"] == costbook_imports.HEIC_TIMEOUT_S
    assert not Path(command[4]).parent.exists(), "temp files are removed"


@pytest.mark.parametrize("platform", ["linux", "win32"])
def test_no_os_decoder_says_how_to_send_a_jpeg(monkeypatch, platform):
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr("shutil.which", lambda name: None)   # no sips, no PowerShell
    with pytest.raises(lib.LibraryError) as error:
        costbook.preview("items", HEIC_HEADER + b"\x00" * 64, "quote.heic")
    assert "Most Compatible" in error.value.message and "Save as JPEG" in error.value.message


def test_a_windows_decoder_without_the_heif_extension_fails_plainly(monkeypatch):
    import subprocess
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr("shutil.which", lambda name: "C:/Windows/powershell.exe" if name.startswith("powershell") else None)
    seen = []

    def no_codec(command, **kwargs):
        seen.append(command)
        assert Path(command[command.index("-File") + 1]).read_text().startswith("param($source, $target)")
        return subprocess.CompletedProcess(command, 1)   # WIC has no HEIF codec installed

    monkeypatch.setattr(subprocess, "run", no_codec)
    with pytest.raises(lib.LibraryError, match="Send it as a JPEG"):
        costbook_imports.heic_to_jpeg(HEIC_HEADER + b"\x00" * 64)
    assert seen and "-NoProfile" in seen[0]


def test_a_heic_photo_converted_by_the_os_is_read_like_any_photo(monkeypatch):
    pytest.importorskip("rapidocr_onnxruntime")
    monkeypatch.setattr(costbook_imports, "heic_to_jpeg", lambda data: _jpeg())
    opts = costbook_imports.options(HEIC_HEADER + b"\x00" * 64, "quote.heic", max_bytes=costbook.MAX_BYTES)
    assert opts["source"] == "image" and opts["sheet"].startswith("Scanned text")
