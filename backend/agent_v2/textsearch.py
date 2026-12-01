"""How a question's subject terms match printed text: marks in any spelling (WC-01 = WC1), words by their stem,
trade spellings and abbreviations, glued text layers. The relevance gate (agent_v2.record.relevance) and the reply
checks judge text with these; the search over the indexed text is agent_v2.retrieval."""
from __future__ import annotations

import re


PASSAGE_CHARS = 520

# weights: a mark is the most specific term, then a distinctive word, then a common one (door, panel, wall)
W_MARK, W_WORD, W_COMMON, W_PHRASE = 4, 3, 1, 2


_SUFFIXES = ("ATIONS", "ATION", "INGS", "ING", "IES", "ED", "ES", "S")


def _stem(word: str) -> str:
    """The word's stem, matched as a prefix: SPRINKLERED → SPRINKLER, ACCESSORIES → ACCESSOR, INSULATION → INSUL,
    DEMOLISHED → DEMOLISH, BOXES → BOX, ACCESSORY → ACCESSOR (a stem keeps four letters at least)."""
    w = re.sub(r"[^A-Z0-9]", "", str(word).upper())
    if len(w) >= 6 and w.endswith("Y") and w[-2] not in "AEIOU":
        return w[:-1]       # ACCESSORY → ACCESSOR (ACCESSORIES), LAVATORY → LAVATOR (LAVATORIES)
    for suf in _SUFFIXES:
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            if suf == "ES" and not w[:-2].endswith(("X", "CH", "SH", "SS", "Z")):
                return w[:-1]
            if suf == "S" and w.endswith(("SS", "US", "IS")):
                return w
            return w[:-len(suf)]
    return w


def _mark_rx(mark: str) -> re.Pattern:
    """A mark in any printed spelling: WC-1, WC1, WC 1, WC-01 (case-insensitive, never inside a longer token)."""
    from project_record.schema import canonical
    key = canonical(mark)
    runs = re.findall(r"[A-Z]+|\d+", key)
    parts = [r"0*" + r if r.isdigit() else re.escape(r) for r in runs]
    return re.compile(r"(?<![A-Z0-9])" + r"[\s.\-]?".join(parts) + r"(?![0-9]|-\d)", re.I)


def word_rx(word: str) -> re.Pattern:
    """A word by its stem: TRANSLUCENT, PANELS → PANEL…; a short word (GPM, LVT) only whole. Long stems also match
    glued text (a page whose text layer drops spaces prints "TRANSLUCENTPANEL")."""
    w = re.sub(r"[^A-Z0-9]", "", str(word).upper())
    s = _stem(w)
    if len(s) >= 5:
        return re.compile(re.escape(s), re.I)
    base = w[:-1] if len(w) > 3 and w.endswith("S") and not w.endswith("SS") else w     # BARS → BAR, BARS
    return re.compile(r"(?<![A-Z0-9])" + re.escape(base) + r"(?:S|ES)?(?![A-Z0-9])", re.I)


def compile_terms(subject: dict) -> list[tuple[str, str, list[re.Pattern]]]:
    """[(kind, term, [patterns])] for a subject (marks, words with their aliases, common words)."""
    out = []
    forms = subject.get("mark_forms") or {}
    for m in subject.get("marks") or []:
        # a designator alone ("B", "5") is searched with the word that designates it ("PANEL B", "KEYNOTE 5")
        out.append(("mark", m, [re.compile(forms[m], re.I)] if forms.get(m) else [_mark_rx(m)]))
    for ref in subject.get("refs") or []:
        # a detail reference in any printed spelling: 5/A-501, 5/A501, 5 A-501 (a callout, a "REF. 5/A501" note)
        num, _, sheet = ref.partition("/")
        out.append(("mark", ref, [re.compile(r"(?<![A-Z0-9])" + re.escape(num) + r"\s*/?\s*" + _mark_rx(sheet).pattern[len("(?<![A-Z0-9])"):],
                                             re.I)]))
    for kind in ("words", "common"):
        for w in subject.get(kind) or []:
            pats = [word_rx(w) if " " not in w else alias_rx(w)] + [alias_rx(a) for a in (subject.get("aliases") or {}).get(w, ())]
            out.append(("word" if kind == "words" else "common", w, pats))
    return out


def alias_rx(alias: str) -> re.Pattern:
    """A trade spelling of a word or concept: a phrase word by word (spaces, hyphens or nothing between; its last word by
    its stem, so HEAT TRACE also finds HEAT TRACED, SELF-REGULATING CABLE finds …CABLES); an abbreviation only whole
    (CO, FCO, C.O.; a two-letter one never as a sheet or mark prefix such as FA-101, never OS&Y); a long word by its stem."""
    a = " ".join(str(alias).upper().split())
    if " " in a or "-" in a.strip("-") and len(a) > 4:
        parts = [p for p in re.split(r"[\s\-]+", a) if p]
        last = parts[-1]
        stem = _stem(last)
        tail = (re.escape(stem) if len(stem) >= 5 and stem.isalpha() else re.escape(last) + r"(?:S|ES|D|ED)?(?![A-Z0-9])")
        body = r"[\s\-]*".join(re.escape(p) for p in parts[:-1])
        # a phrase is distinctive enough to match inside glued text ("…OFALLTOILETACCESSORIES"): no leading boundary
        # when its first word is long; a short first word (TA-, CO-) keeps it
        lead = "" if len(parts[0]) >= 4 else r"(?<![A-Z0-9])"
        return re.compile(lead + body + r"[\s\-]*" + tail, re.I)
    if len(re.sub(r"[^A-Z0-9]", "", a)) <= 4:
        after = r"(?![A-Z0-9&])(?![\-.]?\d)" if len(re.sub(r"[^A-Z0-9]", "", a)) <= 2 else r"(?![A-Z0-9])"
        n = len(re.sub(r"[^A-Z0-9]", "", a))
        if n <= 3:
            # a short abbreviation as drawings print it, in capitals: "Co., Inc." in a specification is a company,
            # never a cleanout
            return re.compile(r"(?<![A-Za-z0-9])" + re.escape(a) + r"(?![A-Za-z0-9&])" + (r"(?![\-.]?\d)" if n <= 2 else "")
                              + r"(?!\.?,?\s*(?:INC|LLC|LTD|CORP)\b)")
        return re.compile(r"(?<![A-Z0-9])" + re.escape(a) + after, re.I)
    return word_rx(a)


def expansion(subject: dict) -> list[dict]:
    """The concepts the search expanded: [{"term", "concept", "searched": [the printed spellings]}]."""
    return [{"term": x["term"], "concept": x["concept"], "searched": list(x.get("printed") or [])}
            for x in subject.get("concepts") or []]


def _hits(text: str, terms) -> list[tuple[str, str]]:
    # a passage's wrapped lines are joined with " / ": a phrase printed over the break still matches
    joined = re.sub(r"\s+/\s+", " ", text)
    compact = re.sub(r"\s+", "", joined)
    got = []
    for kind, term, pats in terms:
        if any(p.search(text) or p.search(joined) or (kind != "mark" and p.search(compact)) for p in pats):
            got.append((kind, term))
    return got


def _score(hits, text: str, subject: dict, bonus: int = 0) -> int:
    s = bonus
    focus = {str(f).lower() for f in subject.get("focus") or ()}
    named = {str(x.get("term")).lower() for x in subject.get("concepts") or ()}
    n_terms = len({str(t).lower() for t in (subject.get("marks") or []) + (subject.get("words") or [])})
    if n_terms > 1 and len({str(t).lower() for _k, t in hits}) < 2:
        named = set()       # the named item alone, where the question names more: "masonry" places the girt asked
    for kind, t in hits:
        s += W_MARK if kind == "mark" else W_WORD if kind == "word" else W_COMMON
        if str(t).lower() in focus:
            s += W_MARK      # what the composite missed outranks the words it already matched (a room's name)
        if str(t).lower() in named:
            s += W_MARK      # the construction item asked (backflow preventer) outranks the words placing it (water service)
    words = [w for w in (subject.get("words") or []) + (subject.get("common") or [])]
    up = re.sub(r"[^A-Z0-9]", "", text.upper())
    for a, b in zip(subject.get("sequence") or words, (subject.get("sequence") or words)[1:]):
        if _stem(a.upper())[:5] + _stem(b.upper())[:3] in up:
            s += W_PHRASE
    return s


def qualifies(hits, subject: dict) -> bool:
    """A passage counts only when it prints the subject: a mark the question names, or a distinctive word (any common
    words alone are not the subject when the question names something more specific)."""
    kinds = {k for k, _ in hits}
    focus = {str(f).lower() for f in subject.get("focus") or ()}
    if focus and not any(str(t).lower() in focus for _k, t in hits):
        return False    # the fallback looks for what the composite missed; the words it matched alone are not enough
    if subject.get("marks") or subject.get("refs"):
        return "mark" in kinds or len([1 for k, _ in hits if k == "word"]) >= 2
    if subject.get("words"):
        return "word" in kinds
    if subject.get("common"):
        need = 2 if len(subject["common"]) > 1 else 1
        return len(hits) >= need
    return False


def _window(text: str, terms, limit: int = PASSAGE_CHARS) -> str:
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    at = min((m.start() for _k, _t, pats in terms for p in pats for m in [p.search(text)] if m), default=0)
    lo = max(0, min(at - limit // 3, len(text) - limit))
    cut = text[lo:lo + limit]
    if lo:
        cut = "…" + cut.split(" ", 1)[-1]
    if lo + limit < len(text):
        cut = cut.rsplit(" ", 1)[0] + "…"
    return cut


