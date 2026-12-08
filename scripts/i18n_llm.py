#!/usr/bin/env python3
"""LLM translation and review for the app's languages, on top of scripts/i18n_sync.py's batches and checks.

    DEEPSEEK_API_KEY=… python scripts/i18n_llm.py translate nl [--all] [--limit N]   fill pending (or --all: redo machine ones)
    DEEPSEEK_API_KEY=… python scripts/i18n_llm.py review ja [--limit N]             check every translation, fix what is wrong
    DEEPSEEK_API_KEY=… python scripts/i18n_llm.py glossary nl,ms,ta                 add the glossary words for new languages
    DEEPSEEK_API_KEY=… python scripts/i18n_llm.py fill nl batch.json [out.json]     fill an --export-missing batch (any repo's,
                                                                                    plurals included), for --import

Every value goes through i18n_mt.problems (placeholders, numbered tags, entities, URLs) before it is kept; a value that
fails is asked for once more with the error, then left out (the English shows). Translations are written as "machine";
the review pass marks each string it checked as "reviewed" (an agent, as the lock defines it). Strings are sent in the
order of en.json, which keeps a screen's strings together, so short labels ("Count", "Scale") get their context.
Only the English UI text is sent; no user data.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import i18n_mt as mt  # noqa: E402
import i18n_sync as sync  # noqa: E402

API = os.environ.get("I18N_LLM_URL", "https://api.deepseek.com/chat/completions")
MODEL = os.environ.get("I18N_LLM_MODEL", "deepseek-v4-pro")
BATCH = 60
WORKERS = int(os.environ.get("I18N_LLM_WORKERS", "12"))
USAGE = {"in": 0, "out": 0, "cached": 0, "calls": 0}
_lock = threading.Lock()

CONTEXT = ("You translate the user interface of OpenTakeoff, desktop software that construction estimators (general "
           "contractors, subcontractors, quantity surveyors) use to measure quantities from PDF drawings (areas, lengths, "
           "counts), price them and send bids. Use the vocabulary a professional estimator in that country uses, the "
           "way polished commercial software in that language reads: natural, concise, consistent. Buttons and menu "
           "items stay short. Never translate placeholders ({{name}}, %(name)s, %s, {0}, {name}), numbered tags (<0>…</0>, "
           "<1/>), HTML tags, entities or URLs: copy them exactly, moving them only where the grammar needs. Keyboard "
           "keys (Ctrl, Shift, Esc, Enter) and units of measure abbreviations (ft, in, m, SF, LF, EA, CY) stay as they are.")


def call(messages, *, retries=7) -> dict:
    body = json.dumps({"model": MODEL, "messages": messages, "response_format": {"type": "json_object"}, "thinking": {"type": "disabled"},
                       "temperature": 0.2, "max_tokens": 8000}).encode()
    for attempt in range(retries):
        req = urllib.request.Request(API, body, {"Authorization": f"Bearer {os.environ['DEEPSEEK_API_KEY']}",
                                                 "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                d = json.loads(r.read())
            u = d.get("usage") or {}
            with _lock:
                USAGE["in"] += u.get("prompt_tokens", 0)
                USAGE["out"] += u.get("completion_tokens", 0)
                USAGE["cached"] += u.get("prompt_cache_hit_tokens", 0)
                USAGE["calls"] += 1
            return json.loads(d["choices"][0]["message"]["content"])
        except (OSError, json.JSONDecodeError, KeyError, IndexError) as e:
            if attempt == retries - 1:
                print(f"  call failed: {e}", file=sys.stderr)
                return {}
            busy = isinstance(e, urllib.error.HTTPError) and e.code in (429, 500, 502, 503)
            time.sleep(min(60, (8 if busy else 2) * 2 ** attempt))   # rate-limited: back off harder
    return {}


def system_prompt(code: str, glossary: mt.Glossary) -> str:
    name = sync.NAMES.get(code, code)
    terms = glossary.for_lang(code)
    return (f"{CONTEXT}\n\nTarget language: {name} ({code}). Register: {mt.by_lang(glossary.register, code) or 'formal, polite'}\n"
            f"Keep these names in English: {', '.join(glossary.keep)}.\n"
            f"Use these words for these terms (singular, plural): {json.dumps(terms, ensure_ascii=False)}")


def check(src: str, tr) -> str:
    if not isinstance(tr, str) or not tr.strip():
        return "empty"
    return "; ".join(mt.problems(src, tr))


REF = {}   # the reviewed Spanish and French, sent beside the English: they settle which sense a short label means


def load_ref():
    for c in ("es", "fr"):
        REF[c] = json.loads((sync.LOCALES / f"{c}.json").read_text(encoding="utf-8"))


def ref(key):
    r = {c: REF[c].get(key) for c in ("es", "fr") if REF[c].get(key)}
    return {"en": key, **r} if r else key


def translate_batch(code, glossary, keys):
    sysm = system_prompt(code, glossary)
    items = {str(i): k for i, k in enumerate(keys)}
    asked = {i: ref(k) for i, k in items.items()}
    out = call([{"role": "system", "content": sysm},
                {"role": "user", "content": "Translate the English of each item (where an item also gives the "
                 "reviewed Spanish and French, they show which sense is meant; translate the English, not them). Reply "
                 "with a JSON object with the same keys (the numbers) and the translations as values.\n"
                 + json.dumps(asked, ensure_ascii=False)}])
    got, bad = {}, {}
    for i, k in items.items():
        err = check(k, out.get(i))
        if err:
            bad[i] = (k, out.get(i), err)
        else:
            got[k] = out[i]
    if bad:   # once more, with what was wrong
        fix = call([{"role": "system", "content": sysm},
                    {"role": "user", "content": "These translations broke a rule (placeholders/tags must be copied exactly) "
                     "or were missing. Reply with a JSON object: same keys, corrected translations.\n" + json.dumps(
                         {i: {"english": k, "previous": p, "problem": e} for i, (k, p, e) in bad.items()}, ensure_ascii=False)}])
        for i, (k, _, _) in bad.items():
            if not check(k, fix.get(i)):
                got[k] = fix[i]
    return got


def review_batch(code, glossary, pairs):
    sysm = system_prompt(code, glossary)
    items = {str(i): {"en": k, "tr": v} for i, (k, v) in enumerate(pairs)}
    out = call([{"role": "system", "content": sysm},
                {"role": "user", "content": "You are reviewing translations made by someone else. For each item check: "
                 "meaning matches the English in this software's context; construction/estimating terminology; the glossary; "
                 "the register; grammar and spelling; nothing left in English that should be translated; buttons short. "
                 "Reply with a JSON object containing ONLY the items that need a change, as {number: corrected "
                 "translation}. Reply {} if all are good.\n" + json.dumps(items, ensure_ascii=False)}])
    fixed = {}
    for i, v in out.items():
        if i in items and not check(items[i]["en"], v) and v != items[i]["tr"]:
            fixed[items[i]["en"]] = v
    return fixed


def chunks(seq, n):
    return [seq[i:i + n] for i in range(0, len(seq), n)]


def run_translate(code, redo_machine, limit):
    cat = sync.Catalogue(code)
    cat.tidy()
    keys = mt.pending(cat.sources, cat.table, cat.lock, for_machine=False)
    if redo_machine:
        seen = set(keys)
        keys += [k for k in cat.sources if k not in seen and cat.lock.by(k) in (mt.MACHINE, mt.FAILED)]
    keys = [k for k in cat.sources if k in set(keys)]          # en.json order
    if limit:
        keys = keys[:limit]
    glossary = mt.Glossary.load(sync.GLOSSARY)
    load_ref()
    print(f"{code}: translating {len(keys)} string(s) with {MODEL}")
    done = {}
    with ThreadPoolExecutor(WORKERS) as ex:
        for n, got in enumerate(ex.map(lambda b: translate_batch(code, glossary, b), chunks(keys, BATCH)), 1):
            done.update(got)
            if n % 20 == 0:
                print(f"  {len(done)}/{len(keys)}", flush=True)
    cat = sync.Catalogue(code)
    cat.tidy()
    for k, v in done.items():
        cat.put(k, v, mt.MACHINE)
    cat.save()
    print(f"{code}: {len(done)} kept, {len(keys) - len(done)} left English")


def run_review(code, limit):
    cat = sync.Catalogue(code)
    cat.tidy()
    pairs = [(k, cat.table[k]) for k in cat.sources if isinstance(cat.table.get(k), str) and cat.table[k].strip()]
    if limit:
        pairs = pairs[:limit]
    glossary = mt.Glossary.load(sync.GLOSSARY)
    print(f"{code}: reviewing {len(pairs)} string(s) with {MODEL}")
    fixed = {}
    with ThreadPoolExecutor(WORKERS) as ex:
        for got in ex.map(lambda b: review_batch(code, glossary, b), chunks(pairs, BATCH)):
            fixed.update(got)
    cat = sync.Catalogue(code)
    cat.tidy()
    for k, v in pairs:
        cat.put(k, fixed.get(k, v), mt.REVIEWED)
    cat.save()
    Path(f"/tmp/i18n-review-{code}.json").write_text(json.dumps(
        {k: [dict(pairs)[k], v] for k, v in fixed.items()}, ensure_ascii=False, indent=1))
    print(f"{code}: {len(fixed)} corrected of {len(pairs)} (list: /tmp/i18n-review-{code}.json)")


def run_glossary(codes):
    """Ask for each term's word in the new languages and add it to docs/i18n-glossary.json, keeping the file's own layout
    (each term's new words on one more line at the end of its entry)."""
    path = sync.GLOSSARY
    text = path.read_text(encoding="utf-8")
    g = json.loads(text)
    want = {term: {"plural": t.get("plural"), "note": t.get("note"), "es": t.get("es"), "de": t.get("de")}
            for term, t in g["terms"].items()}
    add = {term: [] for term in g["terms"]}
    for code in codes:
        out = call([{"role": "system", "content": CONTEXT},
                    {"role": "user", "content": f"For {sync.NAMES.get(code, code)} ({code}), give the standard word a "
                     "construction estimator uses for each term, as [singular, plural]. Spanish and German shown for "
                     "reference. Reply with a JSON object {term: [singular, plural]}.\n" + json.dumps(want, ensure_ascii=False)}])
        for term in g["terms"]:
            v = out.get(term)
            if code not in g["terms"][term] and isinstance(v, list) and len(v) == 2 and all(isinstance(x, str) and x for x in v):
                add[term].append(f"{json.dumps(code)}: {json.dumps(v, ensure_ascii=False)}")
        print(code, {t: out.get(t) for t in g["terms"]})
    start = text.index('"terms": {')
    for term, parts in add.items():
        if not parts:
            continue
        at = text.index(f"  {json.dumps(term, ensure_ascii=False)}: {{", start)
        end = text.index("]}", at)
        text = text[:end] + "],\n   " + ", ".join(parts) + "}" + text[end + 2:]
    json.loads(text)
    path.write_text(text, encoding="utf-8")


def batch_prompt(data) -> str:
    code = data.get("_lang", "")
    return (f"{CONTEXT}\n\nTarget language: { {k.lower(): v for k, v in sync.NAMES.items()}.get(code.lower(), code)} ({code}). Register: {data.get('_register') or 'formal, polite'}\n"
            f"Keep these names in English: {', '.join(data.get('_keep_english') or [])}.\n"
            f"Use these words for these terms (singular, plural): {json.dumps(data.get('_glossary') or {}, ensure_ascii=False)}\n"
            f"Notes from the catalogue: {data.get('_instructions', '')}")


def fill_plurals(sysm, items, n, rule):
    """items: {singular: plural English}; returns {singular: [n forms]} that keep their placeholders."""
    keys = list(items)
    asked = {str(i): {"one": k, "other": items[k]} for i, k in enumerate(keys)}
    out = call([{"role": "system", "content": sysm},
                {"role": "user", "content": f"Each item is an English message with a singular and a plural form. Give "
                 f"exactly {n} translated form(s) per item, in the order of this gettext plural rule: {rule}. Reply with "
                 "a JSON object {number: [forms]}.\n" + json.dumps(asked, ensure_ascii=False)}])
    got = {}
    for i, k in enumerate(keys):
        forms = out.get(str(i))
        if isinstance(forms, list) and len(forms) == n and all(isinstance(f, str) and f.strip() for f in forms):
            if all(any(not mt.problems(e, f) for e in (k, items[k])) for f in forms):
                got[k] = forms
    return got


def run_fill(code, src, dst):
    import re
    data = json.loads(Path(src).read_text(encoding="utf-8"))
    data["_lang"] = data.get("_lang") or code
    sysm = batch_prompt(data)
    strings = list((data.get("strings") or {}).keys())
    plurals = data.get("plurals") or {}
    m = re.search(r"fill all (\d+) forms \(([^)]*)\)", data.get("_instructions", ""))
    n = int(m.group(1)) if m else 2
    rule = m.group(2) if m else "nplurals=2; plural=(n != 1);"
    print(f"{code}: filling {len(strings)} string(s) and {len(plurals)} plural(s) with {MODEL}")

    def tb(keys):
        items = {str(i): k for i, k in enumerate(keys)}
        out = call([{"role": "system", "content": sysm},
                    {"role": "user", "content": "Translate each value. Reply with a JSON object with the same keys (the "
                     "numbers) and the translations as values.\n" + json.dumps(items, ensure_ascii=False)}])
        got, bad = {}, {}
        for i, k in items.items():
            err = check(k, out.get(i))
            (bad.__setitem__(i, (k, out.get(i), err)) if err else got.__setitem__(k, out[i]))
        if bad:
            fix = call([{"role": "system", "content": sysm},
                        {"role": "user", "content": "These translations broke a rule (placeholders/tags must be copied "
                         "exactly) or were missing. Reply with a JSON object: same keys, corrected translations.\n" + json.dumps(
                             {i: {"english": k, "previous": p, "problem": e} for i, (k, p, e) in bad.items()}, ensure_ascii=False)}])
            for i, (k, _, _) in bad.items():
                if not check(k, fix.get(i)):
                    got[k] = fix[i]
        return got

    done = {}
    with ThreadPoolExecutor(WORKERS) as ex:
        for got in ex.map(tb, chunks(strings, BATCH)):
            done.update(got)
        for _ in range(2):   # once more for any the first answer missed
            pl = [(k, v) for k, v in plurals.items() if not all(v.get("forms") or [""])]
            for got in ex.map(lambda b: fill_plurals(sysm, {k: v["plural"] for k, v in b}, n, rule), chunks(pl, 30)):
                for k, forms in got.items():
                    plurals[k]["forms"] = forms
    data["strings"] = {k: done.get(k, "") for k in strings}
    if plurals:
        data["plurals"] = plurals
    Path(dst).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{code}: {len(done)}/{len(strings)} strings, {sum(1 for v in plurals.values() if all(v['forms']))}/{len(plurals)} plurals -> {dst}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["translate", "review", "glossary", "fill"])
    ap.add_argument("langs")
    ap.add_argument("files", nargs="*", help="fill: the batch, and where to write it (default: over it)")
    ap.add_argument("--all", action="store_true", help="translate: redo machine translations too")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    codes = a.langs.split(",")
    t0 = time.time()
    if a.action == "glossary":
        run_glossary(codes)
    if a.action == "fill":
        run_fill(codes[0], a.files[0], a.files[-1])
    for code in codes if a.action in ("translate", "review") else []:
        sync.pick(code)
        (run_translate(code, a.all, a.limit) if a.action == "translate" else run_review(code, a.limit))
    print(f"usage: {USAGE} in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
