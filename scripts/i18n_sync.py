#!/usr/bin/env python3
"""Keep the app's languages (frontend/src/locales/<code>.json) in step with the English (en.json).

    python scripts/i18n_sync.py --status                      per language: translated, pending, machine vs reviewed
    python scripts/i18n_sync.py [--lang de,ja] [--limit N]    machine-translate what is pending (offline, Argos Translate)
    python scripts/i18n_sync.py --dry-run [--lang de]         list what would be translated; loads no model, no network
    python scripts/i18n_sync.py --export-missing de out.json [--limit 500] [--offset 0] [--include-machine]
                                                              write a batch for a person or an agent to translate
    python scripts/i18n_sync.py --import de in.json [--mark reviewed|machine]
                                                              check a filled batch and merge it (bad entries are refused)
    python scripts/i18n_sync.py --fetch-models [--lang …]     download the pinned models into $I18N_MT_CACHE

What is pending: a key the language lacks (or has empty), or one whose English changed since it was translated. Each
language's lock file (locales/.i18n-lock/<code>.json) records the hash of the English and who translated it: "reviewed"
(imported, or already in the file), "machine" or "failed" (the engine could not keep its placeholders: English shows).
The engine never overwrites a reviewed translation unless its English changed. Keys no longer in en.json are removed.
Core logic: scripts/i18n_mt.py (shared with the Kentucky AI platform). Glossary: docs/i18n-glossary.json.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import i18n_mt as mt  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
LOCALES = ROOT / "frontend" / "src" / "locales"
GLOSSARY = ROOT / "docs" / "i18n-glossary.json"
BATCH = 100
PLURAL_FORM = re.compile(r"^(.+)_(zero|one|two|few|many|other)$", re.S)   # i18next's plural suffixes
NAMES = {"es": "Spanish", "fr": "French", "pt-BR": "Brazilian Portuguese", "hi": "Hindi", "ru": "Russian", "de": "German",
         "pl": "Polish", "vi": "Vietnamese", "zh-Hans": "Simplified Chinese", "ja": "Japanese", "ko": "Korean", "it": "Italian",
         "nl": "Dutch", "ms": "Malay", "ta": "Tamil"}


class Catalogue:
    """One language of the app: its table, the English keys and the lock."""

    def __init__(self, code: str, locales: Path = LOCALES):
        self.code, self.locales = code, locales
        self.path = locales / f"{code}.json"
        self.english = json.loads((locales / "en.json").read_text(encoding="utf-8"))
        self.sources = {k: k for k in self.english}                     # natural keys: the key is the English
        self.table = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        for k in self.table:                                            # a plural form ("sheets_many") beside its noun
            self.add_plural_form(k)
        self.lock = mt.Lock(locales / ".i18n-lock" / f"{code}.json")
        self._dirty = False

    def add_plural_form(self, key: str) -> bool:
        """A language's own plural form of a noun the app counts ("<key>_few", "<key>_many": lib/vocabulary.js plural hands
        i18next the count). It is a source of its own, its English the noun's (a changed noun makes it pending again)."""
        m = PLURAL_FORM.match(key)
        if not m or m.group(1) not in self.english:
            return False
        self.sources[key] = self.english[m.group(1)]
        return True

    def tidy(self) -> tuple[int, int]:
        """Drop keys en.json no longer has; record translations made before the lock as reviewed."""
        stale = [k for k in self.table if k not in self.sources]
        for k in stale:
            del self.table[k]
        pruned = self.lock.prune(self.sources)
        adopted = mt.adopt(self.sources, self.table, self.lock)
        self._dirty |= bool(stale or pruned or adopted)
        return len(stale), adopted

    def put(self, key: str, text: str | None, by: str) -> None:
        if text is None:
            self.table.pop(key, None)
        else:
            self.table[key] = text
        self.lock.set(key, self.sources[key], by)
        self._dirty = True

    def save(self) -> None:
        if not self._dirty:
            return
        order = list(self.table)                    # existing order kept; new keys follow in en.json's order
        self.path.write_text(json.dumps({k: self.table[k] for k in order}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        self.lock.save()
        self._dirty = False


def languages(locales: Path = LOCALES) -> list[str]:
    return sorted(p.stem for p in locales.glob("*.json") if p.stem != "en")


def pick(arg: str | None, locales: Path = LOCALES) -> list[str]:
    have = languages(locales)
    if not arg or arg == "all":
        return have
    want = [c.strip() for c in arg.split(",") if c.strip()]
    bad = [c for c in want if c not in have]
    if bad:
        raise SystemExit(f"no locale file for {', '.join(bad)} (have {', '.join(have)})")
    return want


def make_engine(name: str):
    if name == "argos":
        return mt.ArgosEngine()
    raise SystemExit(f"unknown engine {name!r}")


def sync(codes: list[str], *, dry_run=False, limit=None, budget=None, engine=None, locales: Path = LOCALES, out=print) -> dict:
    """Machine-translate what is pending. Returns {code: {"pending", "translated", "failed"}}."""
    glossary = mt.Glossary.load(GLOSSARY)
    deadline = mt.Deadline(budget)
    report = {}
    for code in codes:
        cat = Catalogue(code, locales)
        cat.tidy()
        keys = mt.pending(cat.sources, cat.table, cat.lock, for_machine=True)
        todo = keys[:limit] if limit else keys
        report[code] = {"pending": len(keys), "translated": 0, "failed": 0}
        if dry_run:
            out(f"{code}: {len(keys)} pending" + (f", would translate {len(todo)}" if limit else ""))
            for k in todo[:10]:
                out(f"  {json.dumps(k, ensure_ascii=False)[:110]}")
            continue
        cat.save()
        if not todo:
            out(f"{code}: nothing pending")
            continue
        if engine is None:
            engine = make_engine("argos")
        if hasattr(engine, "supports") and not engine.supports(code):
            out(f"{code}: no offline model; {len(todo)} pending stay English (export them for a translator)")
            continue
        t0 = time.monotonic()
        for i in range(0, len(todo), BATCH):
            if deadline.passed():
                out(f"{code}: time budget reached; {len(todo) - i} left for the next run")
                break
            chunk = todo[i:i + BATCH]
            results = mt.machine_translate(engine, code, [cat.sources[k] for k in chunk], glossary)
            for k, text in zip(chunk, results):
                cat.put(k, text, mt.MACHINE if text is not None else mt.FAILED)
                report[code]["translated" if text is not None else "failed"] += 1
            cat.save()
        r = report[code]
        out(f"{code}: {r['translated']} machine-translated, {r['failed']} left in English ({time.monotonic() - t0:.0f}s)")
    return report


def status(codes: list[str], locales: Path = LOCALES, out=print) -> dict:
    rep = {}
    for code in codes:
        cat = Catalogue(code, locales)
        cat.tidy()
        st = [mt.status(k, s, cat.table.get(k), cat.lock) for k, s in cat.sources.items()]
        by = cat.lock.counts()
        rep[code] = {"total": len(st), "translated": st.count("ok"), "pending": len(st) - st.count("ok"),
                     "reviewed": by.get(mt.REVIEWED, 0), "machine": by.get(mt.MACHINE, 0), "failed": by.get(mt.FAILED, 0)}
        r = rep[code]
        out(f"{code}: {r['translated']}/{r['total']} translated ({r['reviewed']} reviewed, {r['machine']} machine), "
            f"{r['pending']} pending, {r['failed']} the machine could not do")
    return rep


def export_missing(code: str, dest: Path, *, limit=None, offset=0, include_machine=False, locales: Path = LOCALES) -> int:
    cat = Catalogue(code, locales)
    cat.tidy()
    keys = mt.pending(cat.sources, cat.table, cat.lock, for_machine=False)
    if include_machine:
        seen = set(keys)
        keys += [k for k in cat.sources if k not in seen and cat.lock.by(k) == mt.MACHINE]
    keys = keys[offset:offset + limit] if limit else keys[offset:]
    batch = mt.export_batch(code, NAMES.get(code, code), cat.sources, cat.table, keys, mt.Glossary.load(GLOSSARY))
    Path(dest).write_text(json.dumps(batch, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return len(keys)


def import_batch(code: str, src: Path, *, mark=mt.REVIEWED, locales: Path = LOCALES) -> mt.ImportResult:
    cat = Catalogue(code, locales)
    cat.tidy()
    data = json.loads(Path(src).read_text(encoding="utf-8"))
    if data.get("_lang") and data["_lang"] != code:
        raise SystemExit(f"{src} is a batch for {data['_lang']}, not {code}")
    items = mt.read_batch(data)
    for k in items:
        cat.add_plural_form(k)
    res = mt.validate_batch(items, cat.sources)
    for k, v in res.accepted.items():
        cat.put(k, v, mark)
    cat.save()
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lang", help="comma-separated codes, or all (default)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--budget-minutes", type=float, help="stop translating after this long (the rest waits for the next run)")
    ap.add_argument("--engine", default="argos")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--fetch-models", action="store_true")
    ap.add_argument("--export-missing", nargs=2, metavar=("LANG", "OUT_JSON"))
    ap.add_argument("--include-machine", action="store_true", help="with --export-missing: machine translations too, for review")
    ap.add_argument("--import", dest="import_", nargs=2, metavar=("LANG", "IN_JSON"))
    ap.add_argument("--mark", choices=[mt.REVIEWED, mt.MACHINE], default=mt.REVIEWED)
    a = ap.parse_args(argv)
    if a.export_missing:
        code, dest = a.export_missing
        pick(code)
        n = export_missing(code, Path(dest), limit=a.limit, offset=a.offset, include_machine=a.include_machine)
        print(f"{code}: {n} string(s) written to {dest}")
        return 0
    if a.import_:
        code, src = a.import_
        pick(code)
        res = import_batch(code, Path(src), mark=a.mark)
        print(f"{code}: {len(res.accepted)} merged, {res.skipped} empty (skipped), {len(res.rejected)} refused")
        for k, why in res.rejected[:50]:
            print(f"  refused {json.dumps(k, ensure_ascii=False)[:100]}: {why}", file=sys.stderr)
        return 1 if res.rejected else 0
    codes = pick(a.lang)
    if a.status:
        status(codes)
        return 0
    if a.fetch_models:
        eng = mt.ArgosEngine()
        for c in codes:
            if eng.supports(c):
                print(f"{c}: {eng.fetch(c)}")
        return 0
    sync(codes, dry_run=a.dry_run, limit=a.limit, budget=a.budget_minutes, engine=None if a.dry_run else make_engine(a.engine))
    return 0


if __name__ == "__main__":
    sys.exit(main())
