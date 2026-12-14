"""Translation sync core: lock files, placeholder safety, glossary, offline machine translation, export/import batches.

This file is kept identical in the OpenTakeoff app (scripts/i18n_mt.py) and the Kentucky AI platform
(label_studio/kentucky/i18n_mt.py); each repository wraps it with its own catalogue reader/writer (scripts/i18n_sync.py,
`manage.py ka_i18n sync`). Standard library only, except the machine-translation engine, which imports ctranslate2,
sentencepiece (and, for BPE models, sacremoses and argostranslate.apply_bpe) only when it actually translates.

Ideas shared by both repositories
---------------------------------
* A catalogue maps an English *key* to its translation. A plural entry's key is "singular\\x00plural" and its translation is
  a list of forms (one per gettext plural form of the language).
* The lock file of a language (`<locale dir>/.i18n-lock/<code>.json`) records, per key, a hash of the English source the
  translation was made from and who made it: "reviewed" (a person or agent, imported or adopted), "machine" (the offline
  engine) or "failed" (the engine could not keep the placeholders; the English shows). A key is *pending* when it has no
  translation, or the English it was translated from changed. The engine never overwrites a reviewed translation unless
  its English changed.
* Placeholders ({{x}}, %(x)s, %s, {0}, {name}), markup (<0>…</0>, <b>, <br/>), entities and URLs are masked with sentinel
  tokens before translation and restored after; product names stay English and glossary terms get the glossary's word.
  A translation that loses or duplicates a sentinel is retried once with another sentinel style, then left untranslated.
* The engine is offline: Argos Translate packages (OpenNMT/CTranslate2 models, many derived from OPUS-MT, CC-BY 4.0),
  run on the CPU in batches. Nothing is sent anywhere; the only network access is downloading a pinned model once.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import time
import urllib.request
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

PLURAL_SEP = "\x00"

# ── placeholders, markup and their checks ────────────────────────────────────────────────────────────────────────────────
# Order matters: the longer forms first ({{x}} before {x}, %(x)s before %s).
TOKEN_RE = re.compile(
    r"\{\{\s*[\w.]+\s*\}\}"                    # i18next {{name}}
    r"|%\(\w+\)[sdifr]"                        # Python %(name)s
    r"|%[sdif]"                                 # positional %s
    r"|\{\d+\}|\{[A-Za-z_][\w.]*\}"              # {0}, {name}
    r"|</?(?:\d+|(?:a|b|i|u|s|p|em|strong|small|span|code|kbd|br|hr|img|sup|sub|mark|abbr|ul|ol|li|div)(?![\w-]))"   # tags: <0>, </0>,
    r"(?:\s+[\w:-]+(?:=(?:\"[^\"]*\"|'[^']*'|[^\s<>]+))?)*\s*/?>"                                 # <1/>, <b>, <a href="…">, <br />
    r"|&(?:[A-Za-z]+|#\d+);"                    # entities
    r"|https?://[^\s<>\"']+"                    # URLs
)
_PH_KIND = re.compile(r"^(\{\{|%\(|%[sdif]$|\{)")
_TAG = re.compile(r"^<(/?)([A-Za-z0-9][\w:-]*)[^>]*?(/?)>$")
VOID_TAGS = {"br", "hr", "img", "input", "wbr", "meta", "link"}


def tokens(text: str) -> list[str]:
    """The protected tokens of a string, in order."""
    return TOKEN_RE.findall(text or "")


def _norm(tok: str) -> str:
    return re.sub(r"\s+", "", tok)


def placeholder_set(text: str) -> set[str]:
    return {_norm(t) for t in tokens(text) if _PH_KIND.match(t)}


def tag_list(text: str) -> list[str]:
    return sorted(_norm(t) for t in tokens(text) if t.startswith("<"))


def _nesting_problem(text: str) -> str | None:
    stack: list[str] = []
    for t in tokens(text):
        m = _TAG.match(t)
        if not m:
            continue
        closing, name, selfclose = m.group(1), m.group(2).lower(), m.group(3)
        if selfclose or name in VOID_TAGS:
            continue
        if closing:
            if not stack or stack[-1] != name:
                return f"</{name}> closes nothing open"
            stack.pop()
        else:
            stack.append(name)
    return f"<{stack[-1]}> is never closed" if stack else None


def default_optional(ph: str) -> bool:
    """A placeholder a translation may drop: the positional {{v1}}… values the app's extractor made are English grammar
    (a plural "s", "is"/"are") that another language may express differently."""
    return bool(re.fullmatch(r"\{\{\s*v\d+\s*\}\}", ph))


def problems(src: str, tr: str, optional=default_optional) -> list[str]:
    """What is wrong with translation `tr` of English `src`: placeholders added or lost, markup changed or broken."""
    out = []
    want, have = placeholder_set(src), placeholder_set(tr)
    added = sorted(have - want)
    lost = sorted(p for p in want - have if not optional(p))
    if added or lost:
        out.append("placeholders differ" + (f" (added {', '.join(added)})" if added else "") + (f" (lost {', '.join(lost)})" if lost else ""))
    if tag_list(src) != tag_list(tr):
        out.append("markup differs")
    elif (msg := _nesting_problem(tr)) and not _nesting_problem(src):
        out.append(f"broken markup: {msg}")
    return out


# ── lock files ───────────────────────────────────────────────────────────────────────────────────────────────────────────
REVIEWED, MACHINE, FAILED = "reviewed", "machine", "failed"


def source_hash(source: str) -> str:
    return hashlib.sha256(source.encode("utf-8")).hexdigest()[:12]


_CODE = {REVIEWED: "r", MACHINE: "m", FAILED: "f"}
_WHO = {v: k for k, v in _CODE.items()}


class Lock:
    """`<locale dir>/.i18n-lock/<code>.json`, kept small: {"version": 2, "entries": {hash of the key: "r" | "m" | "f"}}, with
    ":" + the hash of the English appended when the English is not the key itself (a plural entry). r = reviewed (a person or
    agent), m = machine, f = the machine failed (the English shows)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        self._raw: dict[str, str] = data.get("entries", {})

    @staticmethod
    def _id(key: str) -> str:
        return source_hash(key)

    def get(self, key: str) -> dict | None:
        """{"h": hash of the English it was made from, "by": reviewed | machine | failed}, or None."""
        v = self._raw.get(self._id(key))
        if v is None:
            return None
        who, _, h = v.partition(":")
        return {"h": h or source_hash(key), "by": _WHO.get(who, who)}

    def set(self, key: str, source: str, by: str) -> None:
        self._raw[self._id(key)] = _CODE[by] + ("" if source == key else ":" + source_hash(source))

    def drop(self, key: str) -> None:
        self._raw.pop(self._id(key), None)

    def prune(self, keys) -> int:
        keep = {self._id(k) for k in keys}
        gone = [k for k in self._raw if k not in keep]
        for k in gone:
            del self._raw[k]
        return len(gone)

    def by(self, key: str) -> str | None:
        e = self.get(key)
        return e["by"] if e else None

    def counts(self) -> Counter:
        return Counter(_WHO.get(v.partition(":")[0]) for v in self._raw.values())

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        body = {"version": 2, "note": "i18n sync lock: sha256(key)[:12] -> r (reviewed) | m (machine) | f (machine failed; English shows), "
                "plus :sha256(English)[:12] when the English is not the key", "entries": dict(sorted(self._raw.items()))}
        self.path.write_text(json.dumps(body, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")


def filled(value) -> bool:
    if isinstance(value, list):
        return bool(value) and all(isinstance(v, str) and v.strip() for v in value)
    return isinstance(value, str) and bool(value.strip())


def status(key: str, source: str, value, lock: Lock) -> str:
    """"ok", "missing", "changed" (its English changed since it was translated) or "failed" (the engine gave up on it)."""
    entry = lock.get(key)
    if entry and entry.get("h") != source_hash(source):
        return "changed"
    if not filled(value):
        return "failed" if entry and entry.get("by") == FAILED else "missing"
    return "ok"


def adopt(sources: dict[str, str], table: dict, lock: Lock) -> int:
    """Translations made before the lock existed (or edited by hand in the file) are recorded as reviewed."""
    n = 0
    for key, src in sources.items():
        if filled(table.get(key)) and lock.get(key) is None:
            lock.set(key, src, REVIEWED)
            n += 1
    return n


def pending(sources: dict[str, str], table: dict, lock: Lock, *, for_machine: bool) -> list[str]:
    """Keys to translate. The engine skips the ones it already failed on (until their English changes); an export includes
    them, since a person can do what the engine could not."""
    want = {"missing", "changed"} if for_machine else {"missing", "changed", "failed"}
    return [k for k, src in sources.items() if status(k, src, table.get(k), lock) in want]


def by_lang(table: dict, lang: str):
    """table[lang], matching "pt-BR" with "pt-br" and "zh-Hans" with "zh-hans"."""
    low = lang.lower()
    for k, v in table.items():
        if k.lower() == low:
            return v
    return None


# ── glossary ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class Glossary:
    keep: list[str] = field(default_factory=list)                 # product names: never translated
    terms: dict[str, dict] = field(default_factory=dict)          # english -> {"plural": …, "mt": bool, lang: [one, other]}
    register: dict[str, str] = field(default_factory=dict)        # lang -> note on the formal register

    @classmethod
    def load(cls, path: Path | None) -> "Glossary":
        if not path or not Path(path).exists():
            return cls()
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(keep=list(data.get("keep_english", [])), terms=dict(data.get("terms", {})), register=dict(data.get("register", {})))

    def for_lang(self, lang: str) -> dict[str, str]:
        """{English term: this language's word} (singular and plural), for an export's notes."""
        out = {}
        for en, t in self.terms.items():
            forms = by_lang(t, lang)
            if forms:
                out[en] = forms[0]
                if t.get("plural") and len(forms) > 1:
                    out[t["plural"]] = forms[1]
        return out

    def replacements(self, lang: str) -> list[tuple[re.Pattern, str, str]]:
        """(pattern, English, replacement) for the machine: product names, then the glossary terms marked "mt"."""
        out = []
        for name in sorted(self.keep, key=len, reverse=True):
            out.append((re.compile(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])"), name, name))
        for en, t in sorted(self.terms.items(), key=lambda kv: len(kv[0]), reverse=True):
            forms = by_lang(t, lang)
            if not t.get("mt") or not forms:
                continue
            if t.get("plural") and len(forms) > 1:
                out.append((re.compile(r"(?<![\w-])" + re.escape(t["plural"]) + r"(?![\w-])", re.I), t["plural"], forms[1]))
            out.append((re.compile(r"(?<![\w-])" + re.escape(en) + r"(?![\w-])", re.I), en, forms[0]))
        return out


# ── masking ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
SENTINEL_STYLES = [
    ("X{}X", re.compile(r"[XХΧ](\d+)[XХΧ]")),                    # Cyrillic/Greek look-alikes come back from some models
    ("[{}]", re.compile(r"\[\s*(\d+)\s*\]")),
]


_LEAD = re.compile(r"[^\w<{%&\[(\"'“‘¿¡$€£#@+\-.]*\s*")
# languages that write a placeholder against the next word ("{{name}}の", "{{name}}로"): their spacing is left to the model
NO_SPACE_LANGS = {"ja", "zh", "zh-hans", "ko"}


@dataclass
class Masked:
    text: str
    restore: dict[int, str]           # sentinel number -> what goes back
    gaps: dict[int, tuple]   # sentinel number -> (space before in the English, space after, word glued before, word glued after)
    style: int
    optional: set = field(default_factory=set)   # sentinels the translation may drop (the {{vN}} grammar values)
    prefix: str = ""                              # leading symbols ("⚠ ", "— ", "· ") kept out of the model and put back
    lang: str = ""


def mask(src: str, glossary: Glossary, lang: str, style: int = 0) -> Masked | None:
    """Replace placeholders, markup and glossary terms with numbered sentinels (a translation may drop the {{vN}} ones).
    None when the English already contains text that looks like this style's sentinels."""
    fmt, rx = SENTINEL_STYLES[style]
    if rx.search(src):
        return None
    lead = _LEAD.match(src).group(0)
    if lead == src:
        lead = ""
    src = src[len(lead):]
    restore: dict[int, str] = {}
    gaps: dict[int, tuple[bool, bool]] = {}
    spans: list[tuple[int, int, str]] = []
    for m in TOKEN_RE.finditer(src):
        spans.append((m.start(), m.end(), m.group(0)))
    taken = [(a, b) for a, b, _ in spans]
    for pattern, en, repl in glossary.replacements(lang):
        for m in pattern.finditer(src):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue
            word = repl
            if repl != en and m.group(0)[:1].isupper() and repl[:1].islower():
                word = repl[:1].upper() + repl[1:]
            spans.append((m.start(), m.end(), word))
            taken.append((m.start(), m.end()))
    spans.sort()
    out, pos, n, optional = [], 0, 0, set()
    for a, b, what in spans:
        out.append(src[pos:a])
        if what:
            n += 1
            restore[n] = what
            if default_optional(what):
                optional.add(n)
            gaps[n] = (a > 0 and src[a - 1].isspace(), b < len(src) and src[b].isspace(),
                       a > 0 and (src[a - 1].isalnum() or src[a - 1] == "_"), b < len(src) and (src[b].isalnum() or src[b] == "_"))
            pad_l = " " if a > 0 and not src[a - 1].isspace() else ""
            pad_r = " " if b < len(src) and not src[b].isspace() else ""
            out.append(pad_l + fmt.format(n) + pad_r)
        pos = b
    out.append(src[pos:])
    text = re.sub(r"[ \t]{2,}", " ", "".join(out))
    return Masked(text=text, restore=restore, gaps=gaps, style=style, optional=optional, prefix=lead, lang=lang)


def unmask(text: str, m: Masked) -> str | None:
    """Put the masked pieces back; None if a sentinel was lost, repeated or invented."""
    _fmt, rx = SENTINEL_STYLES[m.style]
    found = [int(x) for x in rx.findall(text)]
    if len(found) != len(set(found)) or not set(found) <= set(m.restore) or set(m.restore) - set(found) - m.optional:
        return None

    def put(match):
        n = int(match.group(1))
        return f"\x01{n}\x02"
    text = rx.sub(put, text)
    spaced = m.lang.lower() not in NO_SPACE_LANGS
    for n, what in m.restore.items():
        if n not in found:
            continue
        before, after, glued_before, glued_after = m.gaps[n]
        mark = f"\x01{n}\x02"
        # as the English had it: no space where it had none ("{{n}}%", "<0>Settings</0>"); and, in a language that separates
        # words, not glued to a word unless the English was ("{{taken}}genommen" → "{{taken}} genommen")
        text = re.sub(("" if before else r"[ \t]*") + mark + ("" if after else r"[ \t]*"), mark, text)
        if spaced and not glued_before:
            text = re.sub(r"(\w)" + mark, r"\1 " + mark, text)
        if spaced and not glued_after:
            text = re.sub(mark + r"(\w)", mark + r" \1", text)
        text = text.replace(mark, what)
    return m.prefix + text


# ── sentences ────────────────────────────────────────────────────────────────────────────────────────────────────────────
_SPLIT = re.compile(r"(?<=[.!?…])\s+(?=[\"“(\[A-ZХΧ0-9])")
JOIN_TIGHT = {"ja", "zh", "zh-hans"}   # sentences joined without a space


def split_sentences(text: str) -> list[list[str]]:
    """Lines, each a list of sentences (an NMT model translates one sentence at a time best)."""
    return [[s for s in _SPLIT.split(line) if s] or [""] for line in text.split("\n")]


def join_sentences(lines: list[list[str]], lang: str) -> str:
    sep = "" if lang.lower() in JOIN_TIGHT else " "
    return "\n".join(sep.join(s.strip() for s in sents) for sents in lines)


# ── the offline engine ───────────────────────────────────────────────────────────────────────────────────────────────────
ARGOS_BASE = "https://argos-net.com/v1/"
# Pinned Argos Translate packages (argospm index: github.com/argosopentech/argospm-index). App/platform code -> package.
# Packages 1.9 are derived from OPUS-MT (Helsinki-NLP, CC-BY 4.0); the others are Argos-trained.
ARGOS_MODELS = {
    "de": ("translate-en_de-1_3.argosmodel", "6cd847f0c06c9c66013e6b0932e07fd54a6d90894659c02bf6c5247b72fb25b1"),
    "es": ("translate-en_es-1_0.argosmodel", "d698d0ef87ad70d5d184b7fa6965905bf4368f09a2bb9ffb165a79bac96af0c4"),
    "fr": ("translate-en_fr-1_9.argosmodel", "3a65ed83364f4e7b06e30f9dd823db1934899ed3ce839e63f46dc7b09dc797b4"),
    "hi": ("translate-en_hi-1_1.argosmodel", "60470a003a9c7339db8c060ed8eafc7cf999ba90dfa5dceebd8d0a4f75f1d3f0"),
    "it": ("translate-en_it-1_0.argosmodel", "dde2180001a47904ecbbd688a41e35db8a040e4fd5b52e4f29b4bb499516ab32"),
    "ja": ("translate-en_ja-1_1.argosmodel", "16300cc4eaa85320520cabcf433b63d01be40ef6966251de72043a083408f716"),
    "ko": ("translate-en_ko-1_1.argosmodel", "e03d8e65e6d44525ec5808c3409fcf8728c76c2c76925372b6d3dc3278de17fc"),
    "pt-br": ("translate-en_pb-1_9.argosmodel", "1d1cd5e9540c6b38c258bed002a42d3b311b8a189acb74feaa311ef30d175c5b"),
    "pl": ("translate-en_pl-1_9.argosmodel", "85d865369326b6d8220876fbd7bc552fa5ec8b99e81161fab4a26f78187cedbc"),
    "ru": ("translate-en_ru-1_9.argosmodel", "591d743ae103752b88ffc38785c50421320f4eff93c8967e0d3d2e14d4e27811"),
    "vi": ("translate-en_vi-1_9.argosmodel", "86957101aa4099aa9a1a7492e41987d938d3cf0fdaf4fb684c0797a9d567dd16"),
    "zh-hans": ("translate-en_zh-1_9.argosmodel", "433e7c4f034d87fbe2353161e05f18646d7999452f801a4e1f0378522b9850ab"),
}


def cache_dir() -> Path:
    return Path(os.environ.get("I18N_MT_CACHE") or Path.home() / ".cache" / "i18n-mt").expanduser()


class ArgosEngine:
    """Argos Translate packages run directly on CTranslate2 (the package's own model and tokenizer; no stanza/torch)."""

    name = "argos"

    def __init__(self, cache: Path | None = None, beam_size: int = 4, threads: int | None = None):
        self.cache = Path(cache or cache_dir())
        self.beam_size = beam_size
        self.threads = threads or max(1, os.cpu_count() or 1)
        self._lang = None
        self._model = None

    @staticmethod
    def supports(lang: str) -> bool:
        return lang.lower() in ARGOS_MODELS

    def model_path(self, lang: str) -> Path:
        return self.cache / ARGOS_MODELS[lang.lower()][0]

    def fetch(self, lang: str) -> Path:
        """The pinned package, downloaded once (checked against its sha256)."""
        name, digest = ARGOS_MODELS[lang.lower()]
        path = self.cache / name
        if path.exists() and _sha256(path) == digest:
            return path
        self.cache.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        with urllib.request.urlopen(ARGOS_BASE + name, timeout=600) as r, open(tmp, "wb") as f:   # noqa: S310 - pinned https URL
            while chunk := r.read(1 << 20):
                f.write(chunk)
        if _sha256(tmp) != digest:
            tmp.unlink()
            raise RuntimeError(f"{name}: checksum mismatch")
        tmp.replace(path)
        return path

    def _load(self, lang: str):
        if self._lang == lang:
            return self._model
        import ctranslate2  # noqa: PLC0415 - only when translating

        self._model = None
        z = zipfile.ZipFile(self.fetch(lang))
        names = z.namelist()
        root = names[0].split("/")[0]
        files = {n.split("/model/", 1)[1]: io.BytesIO(z.read(n)) for n in names if "/model/" in n and not n.endswith("/")}
        translator = ctranslate2.Translator(f"{root}-{lang}", device="cpu", files=files, compute_type="int8",
                                            inter_threads=1, intra_threads=self.threads)
        if f"{root}/sentencepiece.model" in names:
            import sentencepiece  # noqa: PLC0415

            sp = sentencepiece.SentencePieceProcessor(model_proto=z.read(f"{root}/sentencepiece.model"))
            encode = lambda s: sp.encode(s, out_type=str)                       # noqa: E731
            decode = lambda toks: sp.decode_pieces(toks).replace("▁", " ")      # noqa: E731
        else:   # subword-nmt BPE with Moses tokenization (the Polish package), as argostranslate's BPETokenizer does
            from argostranslate.apply_bpe import BPE  # noqa: PLC0415
            from sacremoses import MosesDetokenizer, MosesPunctNormalizer, MosesTokenizer  # noqa: PLC0415

            meta = json.loads(z.read(f"{root}/metadata.json"))
            bpe = BPE(io.StringIO(z.read(f"{root}/bpe.model").decode("utf-8")))
            tok, detok, norm = MosesTokenizer("en"), MosesDetokenizer(meta.get("to_code", lang)), MosesPunctNormalizer("en")
            encode = lambda s: bpe.segment_tokens(" ".join(tok.tokenize(norm.normalize(s), escape=False)).split(" "))   # noqa: E731
            decode = lambda toks: detok.detokenize(" ".join(toks).replace("@@ ", "").split(" "))                      # noqa: E731
        self._lang, self._model = lang, (translator, encode, decode)
        return self._model

    def translate(self, lang: str, texts: list[str]) -> list[str]:
        translator, encode, decode = self._load(lang.lower())
        todo = [(i, t) for i, t in enumerate(texts) if t.strip()]
        out = list(texts)
        if not todo:
            return out
        results = translator.translate_batch([encode(t) for _, t in todo], beam_size=self.beam_size, max_batch_size=1024,
                                             batch_type="tokens", replace_unknowns=True, length_penalty=0.2,
                                             max_decoding_length=256)
        for (i, src), r in zip(todo, results):
            text = re.sub(r"[ \t]{2,}", " ", decode(r.hypotheses[0])).strip()
            # a model that loops (" ⁇ ⁇ ⁇ …") or answers in a fraction / a multiple of the length is not a translation
            out[i] = "" if ("⁇" in text or len(text) > 4 * len(src) + 20) else text
        return out


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def machine_translate(engine, lang: str, sources: list[str], glossary: Glossary, optional=default_optional) -> list[str | None]:
    """Translate English `sources` into `lang`, keeping their placeholders and markup. None for one that could not be."""
    results: list[str | None] = [None] * len(sources)
    todo = list(range(len(sources)))
    for style in range(len(SENTINEL_STYLES)):            # the first pass, then one retry of the failures in the other style
        masks, pieces, where = {}, [], []
        for i in todo:
            m = mask(sources[i], glossary, lang, style)
            if m is None:
                continue
            masks[i] = m
            lines = split_sentences(m.text)
            for li, sents in enumerate(lines):
                for si, s in enumerate(sents):
                    where.append((i, li, si))
                    pieces.append(s)
        done = engine.translate(lang, pieces) if pieces else []
        rebuilt: dict[int, list[list[str]]] = {i: [list(s) for s in split_sentences(masks[i].text)] for i in masks}
        for (i, li, si), text in zip(where, done):
            rebuilt[i][li][si] = text if text else "\x00"
        failed = []
        for i in todo:
            if i not in masks:
                failed.append(i)
                continue
            joined = join_sentences(rebuilt[i], lang)
            text = None if "\x00" in joined else unmask(joined, masks[i])
            if text is not None and text.strip() and not problems(sources[i], text, optional):
                results[i] = text
            else:
                failed.append(i)
        todo = failed
        if not todo:
            break
    return results


# ── export / import batches (for a person or an agent translating without the engine) ──────────────────────────────────────
def export_batch(lang: str, lang_name: str, sources: dict[str, str], table: dict, keys: list[str], glossary: Glossary,
                 nplurals: int = 2, plural_rule: str = "") -> dict:
    """The JSON a translator fills: {"strings": {English: ""}, "plurals": {singular: {"plural", "forms": [...]}}}.
    A key already translated by the machine carries that translation, to be reviewed."""
    strings, plurals = {}, {}
    for k in keys:
        cur = table.get(k)
        if PLURAL_SEP in k:
            one, other = k.split(PLURAL_SEP, 1)
            forms = list(cur) if isinstance(cur, list) and len(cur) == nplurals else [""] * nplurals
            plurals[one] = {"plural": other, "forms": forms}
        else:
            strings[k] = cur if isinstance(cur, str) else ""
    out = {
        "_lang": lang,
        "_instructions": (
            f"Translate every value into {lang_name} ({lang}) for construction estimators using takeoff software. Keys are the "
            "English; keep each key exactly as it is and fill its value. Keep placeholders ({{name}}, %(name)s, %s, {0}) and "
            "numbered tags (<0>…</0>, <1/>) exactly, and keep product names in English (see _glossary and _keep_english). "
            "Use the formal register. Leave a value empty if you are unsure: the English shows until it is translated."
            + (f" Plurals: fill all {nplurals} forms ({plural_rule})." if plurals else "")),
        "_register": by_lang(glossary.register, lang) or "",
        "_keep_english": glossary.keep,
        "_glossary": glossary.for_lang(lang),
        "strings": strings,
    }
    if plurals:
        out["plurals"] = plurals
    return out


def read_batch(data: dict) -> dict:
    """An import file as {key: translation}: the export's shape, or a bare {English: translation} map."""
    if "strings" not in data and "plurals" not in data:
        return {k: v for k, v in data.items() if not k.startswith("_")}
    out = dict(data.get("strings") or {})
    for one, p in (data.get("plurals") or {}).items():
        out[one + PLURAL_SEP + p.get("plural", "")] = p.get("forms")
    return out


@dataclass
class ImportResult:
    accepted: dict = field(default_factory=dict)
    rejected: list = field(default_factory=list)      # (key, reason)
    skipped: int = 0                                   # empty values


def validate_batch(items: dict, sources: dict[str, str], nplurals: int = 2, optional=default_optional) -> ImportResult:
    res = ImportResult()
    for key, value in items.items():
        if key not in sources:
            res.rejected.append((key, "not an English key of this catalogue"))
            continue
        if not filled(value):
            if isinstance(value, list) and any(isinstance(v, str) and v.strip() for v in value):
                res.rejected.append((key, f"needs all {nplurals} plural forms"))
            else:
                res.skipped += 1
            continue
        if PLURAL_SEP in key:
            if not isinstance(value, list) or len(value) != nplurals:
                res.rejected.append((key, f"wrong number of plural forms (want {nplurals})"))
                continue
            one, other = key.split(PLURAL_SEP, 1)
            bad = []
            for v in value:   # a form may follow either English form (%(count)s is usually in both)
                errs = [problems(e, v, optional) for e in (one, other)]
                if all(errs):
                    bad.extend(errs[0])
        elif not isinstance(value, str):
            res.rejected.append((key, "not a string"))
            continue
        else:
            bad = problems(key.split(PLURAL_SEP)[0], value, optional)
        if bad:
            res.rejected.append((key, "; ".join(bad)))
        else:
            res.accepted[key] = [v.strip("\n") for v in value] if isinstance(value, list) else value
    return res


class Deadline:
    def __init__(self, minutes: float | None):
        self.end = time.monotonic() + minutes * 60 if minutes else None

    def passed(self) -> bool:
        return self.end is not None and time.monotonic() > self.end
