"""The translation sync (scripts/i18n_sync.py, core in scripts/i18n_mt.py): lock and change detection, placeholder safety,
masking, the machine never overwriting a reviewed translation, export/import round trip, and a dry run that touches no
network. The engine is a fake here; the real one (Argos Translate on CTranslate2) is exercised by the i18n-sync workflow."""
import json
import sys
import urllib.request
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import i18n_mt as mt  # noqa: E402
import i18n_sync  # noqa: E402


class FakeEngine:
    """Upper-cases "Save" and keeps sentinels; `drop` loses a sentinel of any piece containing the given word."""

    name = "fake"

    def __init__(self, drop=None):
        self.calls, self.drop = [], drop

    def supports(self, lang):
        return True

    def translate(self, lang, texts):
        self.calls.append(list(texts))
        out = []
        for t in texts:
            if self.drop and self.drop in t:
                for _fmt, rx in mt.SENTINEL_STYLES:     # whatever the sentinel style
                    t = rx.sub("", t, count=1)
            out.append("«" + t.replace("Save", "SAVE") + "»")
        return out


@pytest.fixture()
def locales(tmp_path):
    d = tmp_path / "locales"
    d.mkdir()
    en = ["Save", "Saved {{name}} to your library.", "Open <0>Settings</0>, then <1/>.", "Only %(who)s can do this.", "Cancel"]
    (d / "en.json").write_text(json.dumps({k: k for k in en}), encoding="utf-8")
    (d / "de.json").write_text(json.dumps({"Cancel": "Abbrechen", "Gone from English": "Weg"}), encoding="utf-8")
    return d


def test_placeholders_and_markup_are_checked():
    assert mt.problems("Saved {{name}}.", "Gespeichert {{name}}.") == []
    assert mt.problems("Saved {{name}}.", "Gespeichert.") == ["placeholders differ (lost {{name}})"]
    assert mt.problems("Saved.", "Gespeichert {{x}}.")[0].startswith("placeholders differ (added")
    assert mt.problems("Only %(who)s can.", "Nur % (wer) s kann.")
    assert mt.problems("Item {0} of {1}", "Element {0} von {1}") == []
    assert mt.problems("Item {0} of {1}", "Element {0}")
    assert mt.problems("Open <0>Settings</0>", "<0>Einstellungen öffnen") == ["markup differs"]
    assert mt.problems("<0>a</0> and <1>b</1>", "<0>a<1></0>b</1>")[0].startswith("broken markup")
    assert mt.problems("<b>Bold</b> text", "<b>Fett</b> Text") == []
    assert mt.problems("{{v1}} sheet{{v2}}", "Blatt") == []          # the extractor's English-grammar values may go


def test_mask_and_unmask_keep_placeholders_tags_and_product_names():
    g = mt.Glossary.load(i18n_sync.GLOSSARY)
    m = mt.mask("Open <0>Settings</0> in OpenTakeoff for {{count}}% of the takeoff", g, "de")
    assert "<0>" not in m.text and "{{count}}" not in m.text and "OpenTakeoff" not in m.text and "takeoff" not in m.text
    assert "X1X" in m.text
    back = mt.unmask(m.text, m)
    assert back == "Open <0>Settings</0> in OpenTakeoff for {{count}}% of the Mengenermittlung"
    # a model's spacing around a tag is put back as the English had it
    assert mt.unmask(m.text.replace(" X2X", "X2X ").replace("X1X ", "X1X  "), m).startswith("Open <0>Settings</0>")
    # a lost or repeated sentinel is a failure, never a guess
    assert mt.unmask(m.text.replace("X1X", ""), m) is None
    assert mt.unmask(m.text + " X1X", m) is None
    # leading symbols stay out of the model; a placeholder the model glued to a word gets the English's space back
    lead = mt.mask("⚠ derives <0/>", g, "de")
    assert lead.prefix == "⚠ " and mt.unmask(lead.text, lead) == "⚠ derives <0/>"
    spaced = mt.mask("Taken as {{taken}} now", g, "de")
    assert mt.unmask("Als X1Xgenommen", spaced) == "Als {{taken}} genommen"
    assert mt.unmask("X1Xとして", mt.mask("Taken as {{taken}} now", g, "ja")) == "{{taken}}として"
    # a Cyrillic look-alike from a Russian model still counts
    assert mt.unmask(m.text.replace("X1X", "Х1Х"), m).startswith("Open <0>")


def test_machine_translation_retries_once_then_falls_back_to_english():
    g = mt.Glossary()
    flaky = FakeEngine()
    flaky.translate = lambda lang, texts, _orig=flaky.translate: _orig(lang, [mt.SENTINEL_STYLES[0][1].sub("", t) for t in texts])
    assert mt.machine_translate(flaky, "de", ["Saved {{name}} to your library."], g) == ["«SAVEd {{name}} to your library.»"]
    eng = FakeEngine(drop="library")
    out = mt.machine_translate(eng, "de", ["Saved {{name}} to your library.", "Save"], g)
    assert out[0] is None and out[1] == "«SAVE»"
    assert len(eng.calls) == 2                       # one retry of the failure, in the other sentinel style


def test_lock_detects_a_changed_english_source(tmp_path):
    lock = mt.Lock(tmp_path / "de.json")
    key = "msg" + mt.PLURAL_SEP + "msgs"
    lock.set(key, "%(n)s sheet / %(n)s sheets", mt.REVIEWED)
    assert mt.status(key, "%(n)s sheet / %(n)s sheets", ["a", "b"], lock) == "ok"
    assert mt.status(key, "%(n)s page / %(n)s pages", ["a", "b"], lock) == "changed"
    lock.save()
    again = mt.Lock(tmp_path / "de.json")
    assert again.get(key)["by"] == mt.REVIEWED and mt.status(key, "%(n)s page / %(n)s pages", ["a", "b"], again) == "changed"
    assert mt.status("Save", "Save", "", again) == "missing"
    again.set("Save", "Save", mt.FAILED)
    assert mt.status("Save", "Save", None, again) == "failed"
    assert mt.pending({"Save": "Save"}, {}, again, for_machine=True) == []
    assert mt.pending({"Save": "Save"}, {}, again, for_machine=False) == ["Save"]


def test_sync_fills_pending_keeps_reviewed_and_prunes(locales):
    eng = FakeEngine(drop="library")
    rep = i18n_sync.sync(["de"], engine=eng, locales=locales, out=lambda *_: None)
    assert rep["de"] == {"pending": 4, "translated": 3, "failed": 1}
    table = json.loads((locales / "de.json").read_text(encoding="utf-8"))
    assert table["Cancel"] == "Abbrechen"                                   # reviewed: untouched
    assert "Gone from English" not in table                                 # keys en.json lacks are removed
    assert table["Save"] == "«SAVE»"
    assert table["Open <0>Settings</0>, then <1/>."].count("<0>") == 1
    assert table["Only %(who)s can do this."] == "«Only %(who)s can do this.»"
    assert "Saved {{name}} to your library." not in table                   # failed: the English shows
    lock = mt.Lock(locales / ".i18n-lock" / "de.json")
    assert lock.by("Cancel") == mt.REVIEWED and lock.by("Save") == mt.MACHINE and lock.by("Saved {{name}} to your library.") == mt.FAILED
    # a second run has nothing to do (the failure is not retried until its English changes)
    eng2 = FakeEngine()
    assert i18n_sync.sync(["de"], engine=eng2, locales=locales, out=lambda *_: None)["de"]["pending"] == 0 and eng2.calls == []


def test_dry_run_lists_and_touches_no_network(locales, monkeypatch):
    def no_network(*a, **k):
        raise AssertionError("network used in a dry run")
    monkeypatch.setattr(urllib.request, "urlopen", no_network)
    monkeypatch.setattr(mt.ArgosEngine, "_load", no_network)
    monkeypatch.setattr(mt.ArgosEngine, "fetch", no_network)
    lines = []
    before = (locales / "de.json").read_text(encoding="utf-8")
    rep = i18n_sync.sync(["de"], dry_run=True, locales=locales, out=lines.append)
    assert rep["de"]["pending"] == 4 and lines[0] == "de: 4 pending"
    assert (locales / "de.json").read_text(encoding="utf-8") == before and not (locales / ".i18n-lock").exists()
    assert i18n_sync.main(["--dry-run", "--lang", "de"]) == 0                # the real catalogue, the CLI path


def test_export_then_import_round_trip(locales, tmp_path):
    out = tmp_path / "batch.json"
    assert i18n_sync.export_missing("de", out, limit=2, locales=locales) == 2
    batch = json.loads(out.read_text(encoding="utf-8"))
    assert batch["_lang"] == "de" and list(batch["strings"]) == ["Save", "Saved {{name}} to your library."]
    assert batch["_glossary"]["takeoff"] == "Mengenermittlung" and "OpenTakeoff" in batch["_keep_english"]
    assert i18n_sync.export_missing("de", tmp_path / "b2.json", limit=2, offset=2, locales=locales) == 2
    batch["strings"] = {"Save": "Speichern", "Saved {{name}} to your library.": "{{name}} gespeichert.",
                        "Open <0>Settings</0>, then <1/>.": "<0>Einstellungen öffnen, dann <1/>.",   # broken: refused
                        "Not English": "Nein", "Only %(who)s can do this.": ""}
    out.write_text(json.dumps(batch), encoding="utf-8")
    res = i18n_sync.import_batch("de", out, locales=locales)
    assert set(res.accepted) == {"Save", "Saved {{name}} to your library."} and res.skipped == 1
    assert {k for k, _ in res.rejected} == {"Open <0>Settings</0>, then <1/>.", "Not English"}
    table = json.loads((locales / "de.json").read_text(encoding="utf-8"))
    assert table["Save"] == "Speichern" and "Open <0>Settings</0>, then <1/>." not in table
    lock = mt.Lock(locales / ".i18n-lock" / "de.json")
    assert lock.by("Save") == mt.REVIEWED
    # what was imported is no longer pending, and the machine leaves it alone
    left = tmp_path / "left.json"
    i18n_sync.export_missing("de", left, locales=locales)
    assert set(json.loads(left.read_text(encoding="utf-8"))["strings"]) == {"Open <0>Settings</0>, then <1/>.", "Only %(who)s can do this."}
    i18n_sync.sync(["de"], engine=FakeEngine(), locales=locales, out=lambda *_: None)
    assert json.loads((locales / "de.json").read_text(encoding="utf-8"))["Save"] == "Speichern"
    # machine translations can be exported again for review, carrying the machine's text
    rev = tmp_path / "review.json"
    i18n_sync.export_missing("de", rev, include_machine=True, locales=locales)
    assert json.loads(rev.read_text(encoding="utf-8"))["strings"]["Only %(who)s can do this."] == "«Only %(who)s can do this.»"
    # a batch for another language is refused
    other = tmp_path / "fr.json"
    other.write_text(json.dumps({"_lang": "fr", "strings": {}}), encoding="utf-8")
    with pytest.raises(SystemExit):
        i18n_sync.import_batch("de", other, locales=locales)


def test_every_app_language_has_a_model_and_a_glossary_entry():
    langs = i18n_sync.languages()
    g = json.loads(i18n_sync.GLOSSARY.read_text(encoding="utf-8"))
    offline = {"pt-BR", "hi", "ru", "de", "pl", "vi", "zh-Hans", "ja", "ko", "it", "es", "fr"}
    for code in langs:
        # every language has its register and terms; the offline models cover these twelve (Dutch, Malay and Tamil have none:
        # the sync skips them, i18n_sync.py, and they are translated by an agent or a person, scripts/i18n_llm.py)
        assert mt.by_lang(g["register"], code), code
        assert mt.by_lang(g["terms"]["takeoff"], code), code
    for code in offline:
        assert mt.ArgosEngine.supports(code), code
    assert offline <= set(langs)


def test_plural_forms_are_kept_and_imported(tmp_path):
    """A language's own plural forms of a noun the app counts ("sheets_many": lib/vocabulary.js plural hands i18next the
    count, W22) stay through a sync, are imported beside their key, and go when their key leaves en.json."""
    d = tmp_path / "locales"
    d.mkdir()
    (d / "en.json").write_text(json.dumps({"sheet": "sheet", "sheets": "sheets"}), encoding="utf-8")
    (d / "pl.json").write_text(json.dumps({"sheet": "arkusz", "sheets": "arkusze", "sheets_many": "arkuszy", "gone_many": "x"}),
                               encoding="utf-8")
    cat = i18n_sync.Catalogue("pl", d)
    cat.tidy()
    cat.save()
    table = json.loads((d / "pl.json").read_text(encoding="utf-8"))
    assert table["sheets_many"] == "arkuszy" and "gone_many" not in table
    batch = tmp_path / "b.json"
    batch.write_text(json.dumps({"_lang": "pl", "strings": {"sheets_few": "arkusze", "nothing_many": "y"}}), encoding="utf-8")
    res = i18n_sync.import_batch("pl", batch, locales=d)
    assert set(res.accepted) == {"sheets_few"} and {k for k, _ in res.rejected} == {"nothing_many"}
    table = json.loads((d / "pl.json").read_text(encoding="utf-8"))
    assert table["sheets_few"] == "arkusze" and table["sheets_many"] == "arkuszy"
    assert mt.Lock(d / ".i18n-lock" / "pl.json").by("sheets_few") == mt.REVIEWED
    # the noun leaves the app: its forms go with it
    (d / "en.json").write_text(json.dumps({"sheet": "sheet"}), encoding="utf-8")
    cat = i18n_sync.Catalogue("pl", d)
    cat.tidy()
    cat.save()
    assert set(json.loads((d / "pl.json").read_text(encoding="utf-8"))) == {"sheet"}
