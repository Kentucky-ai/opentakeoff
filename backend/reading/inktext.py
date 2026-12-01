# Ported from Kentucky AI research opentakeoff/bakeoff/inktext.py @ e019c60 (Apache-2.0, (c) Kentucky AI). Provenance: untagged.
"""Lettering drawn as strokes, read from the strokes (#564).

AutoCAD plots text set in an SHX font as linework: each letter is a stroked path, and the PDF's text layer holds none
of it. Where the export kept AutoCAD's "AutoCAD SHX Text" comments the words come from them (pdfiumtext.shx_words);
where it did not, a sheet lettered so says nothing to a text reader. This reads such lettering from the strokes, with
glyph templates the drawings' own comments taught (inkglyphs.py, ink_glyphs.json): no picture is made and nothing is
recognised from pixels.

  RUNS. A text object's glyphs are drawn one after another: consecutive stroked paths, each small (no side over
  MAX_GLYPH_PT) and near the one before (within RUN_GAP of the run's lettering size; a colon's dots stand apart from
  each other, never from the letters), are one run. A run whose glyphs stack up the sheet more than along it is set
  on end, and reads up the sheet when its first path is its lowest, down it otherwise.

  GLYPHS. A run's strokes made into glyphs as the templates' were (inkglyphs.glyph_groups: from strokes, never path
  objects, which AutoCAD packs across letters; an underline or overline set aside). The string's baseline and height
  are its glyphs' commonest foot and top; a glyph is set in units of that height, from its own left edge.

  CHARACTERS. A character takes one to three consecutive glyphs (a % is three; a glyph pair drawn apart is one
  character), chosen over the whole run at the least total distance; a glyph no template reads (a bracket, a symbol)
  is left unread at UNKNOWN_COST, but for a bracket, read by its shape (bracket_of); an unread glyph as narrow as a
  bracket ends the word it stands at the edge of, a wider one leaves its word unread, as one it stands inside does. A run more than a third unread is not lettering. A glyph is read as a character only when its
  nearest template lies within TAU on average and within HAUSDORFF at its worst point (a Q's tail is no O), and no
  other character's template is within MARGIN of it and HAUSDORFF of it too (a C is no rival to a G, whose bar it
  lacks). O and 0, 1 and I, which one font draws as another's digit or
  letter, are read by their word (resolve_pairs), not by their shape, but for a 1 drawn with its flag. A gap wider than SPACE of the height between
  two glyphs' nominal boxes is a space.

  NOT LETTERING. A string made only of one- and two-stroke shapes (I 1 L T V X + / - . , ' " < > =) is a corner, a
  tick or a crossing of linework as often as text, and a string less than MIN_HEIGHT_PT tall is no lettering a drawing
  prints: neither is taken. A string under an SHX comment is the comment's (pdfiumtext reads those), and a string the
  page's own text prints at its place is not read twice.

Words come in pdfiumtext.page_words' shape and frame: (x0, y0, x1, y1, word, turn, line, word_no), points, the
displayed page's top-left origin, turn in degrees counter-clockwise.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
from pathlib import Path

import numpy as np

from . import inkglyphs as G

from .settings import SETTINGS
TEMPLATES = Path(SETTINGS.ink_templates)
TAU = 0.015           # a glyph's mean distance to its template, in units of its string's height
HAUSDORFF = 0.06      # ... and the farthest any stroke of either lies from the other's
GRID_SHARE = 0.25     # ... the mean distance allowed more by this share of the step of the grid the drawing is plotted on
OUTLINE_TAU = 0.03    # a filled glyph's outline to its template's (OutlineReader): a font's outline is no other's
OUTLINE_HAUSDORFF = 0.12
OUTLINE_RIVAL_SLACK = 0.01  # ... and so does one at most this much farther from the glyph's farthest point than the best
OUTLINE_SPACE = 0.2   # a TrueType font's word space (Helvetica's, 0.39 of its cap height) less its letters' side bearings
OUTLINE_STEP = 0.08   # an outline is sampled this often (in heights): a glyph's outline runs twice its strokes' length
MARGIN = 0.01         # ... and the next character's template at least this much farther
WIDTH_TOL = 0.25      # a template this much wider or narrower than the glyph (in heights) is not compared
CANDIDATES = 16       # the templates nearest by the coarse descriptor that are compared exactly
MEMO_MAX = 100_000    # glyph readings a reader keeps (Reader.best_char), at most
MAX_GLYPH_PT = 40.0   # a path with a side longer than this is linework, never a glyph
RUN_GAP = 1.6         # a path farther than this many lettering sizes from the last starts another run
SPACE = 0.45          # a gap between glyphs' nominal boxes wider than this share of the height is a space
LOWER_CAP = 1.45      # a cap's height in x-heights, for lowercase lettering's spaces
WIDEST_CHAR = 1.3     # no character is wider than this many heights (a W, a %): wider glyphs are several characters
ITEM_GAP = 1.2        # words of one string this many heights apart are separate lines of text to the app's reader
MIN_HEIGHT_PT = 3.0   # lettering shorter than this is not taken
PAIRS = {"O": "O0", "0": "O0", "1": "1I", "I": "1I"}
PAIR_MARK = "\x01"
INK_LINE = -1        # a word read from strokes carries this as pdfiumtext.page_words' line (the page's own carry 0)
UNKNOWN = "\x02"     # a glyph no template reads (a bracket, a symbol): it ends a word, and a word it falls inside is not read
UNREAD_MARK = "\ufffd"  # a lone glyph no template reads, between two words read, as the string shows it
UNKNOWN_COST = 0.05  # what an unread glyph costs a run's reading (a read glyph costs its distance, below TAU)
BRACKET_COST = 0.01  # what a bracket read by its shape (bracket_of, paren_of) costs
PAREN_WIDE = 0.4     # a parenthesis is no wider than this share of the height
DASH_LONG = (0.25, 1.0)    # a hyphen read by its shape (dash_of) is this many heights long ...
DASH_MIDDLE = (0.3, 0.7)   # ... at this share of the lettering's height
ONE_FLAG = (0.1, 0.45)     # a 1 read by its shape (one_of): its flag this many heights long
NARROW_UNREAD = 0.4  # an unread glyph no wider than this share of the height, at a word's edge, is a bracket's kind
NARROW_SPACE = 1.5   # a space narrower than this many times the font's threshold may split a word (Reader.read_run)
LINEWORK_ONLY = set("I1l|-._',/\\+xXLTV<>=\" ")
# Equipment and controls families whose marks end in a number (AHU1, CP1): a 1 there is a digit.
MARK_FAMILIES = {"AHU", "RTU", "VAV", "FCU", "CUH", "UH", "EF", "SF", "RF", "HV", "MAU", "DOAS", "ERV", "HRV", "ACU",
                 "CRAC", "CRAH", "HP", "WSHP", "CT", "CH", "CHW", "HW", "CWP", "HWP", "CHWP", "B", "BLR", "WH", "EWH",
                 "GWH", "FTR", "VFD", "TCP", "DDC", "NAE", "NCE", "FEC", "PXC", "JACE", "CP", "MDP", "LP", "RP", "PP"}


ALIKE_CASES = set("cosvwxz")   # lowercase letters drawn as their capitals made small (Reader.resolve_case)
DECODE_WORDS = 3      # an unread shape is taken as a letter where this many different words pin it there (decode) ...
DECODE_DOMINANT = 3   # ... and this many times as many as pin it to any other letter
_POSITION_INDEX: dict = {}


def _position_index(vocabulary) -> dict:
    """{(length, position, letter): the vocabulary's words of that length with that letter there}, made once."""
    key = id(vocabulary)
    if key not in _POSITION_INDEX:
        index: dict = {}
        for w in vocabulary:
            for i, ch in enumerate(w):
                index.setdefault((len(w), i, {"0": "O", "1": "I"}.get(ch, ch)), set()).add(w)
        _POSITION_INDEX.clear()
        _POSITION_INDEX[key] = index
    return _POSITION_INDEX[key]


READ_ALIKE_LOOKS = 40   # read glyphs of a letter compared with an unread one's shape before giving up (_reads_alike)


def _reads_alike(readings: list, ch: str, g: dict) -> bool:
    """Whether a page reads ch somewhere in g's shape: one of its read glyphs (one group, reading's shape_of) as wide
    and within CLUSTER of it, the one font's letter plotted a little apart."""
    looked = 0
    for rd in readings:
        shape_of = rd.get("shape_of")
        if shape_of is None:
            continue
        for entry in rd["resolved"]:
            if entry[0] != ch:
                continue
            other = shape_of(entry)
            if other is None or not len(other["geo"][0]) or other.get("topo") != g.get("topo"):
                continue
            if abs(other["w"] - g["w"]) < 0.1 and G.chamfer(other["geo"], g["geo"]) < G.CLUSTER:
                return True
            looked += 1
            if looked >= READ_ALIKE_LOOKS:
                return False
    return False


class Reader:
    """The templates and vocabulary of ink_glyphs.json, ready to read lettering drawn as strokes with."""

    kind = "stroke"
    tau = TAU
    hausdorff = HAUSDORFF
    rival_hausdorff = HAUSDORFF
    rival_slack = 0.0
    strip_narrow = True
    nominal = 0.6   # a narrow glyph's box for spacing, in heights: an SHX font spaces its letters as if all were this wide
    bearings: dict = {}   # {character: (left, right) side bearing, in heights}: spaces judged net of them (OutlineReader)
    space = SPACE
    step = G.STEP
    _slack = 0.0   # the run's allowance for its drawing's coordinate grid (reading, GRID_SHARE), added to tau

    def __init__(self, path: Path | str = TEMPLATES, templates: list | None = None, vocabulary=None, short=None,
                 counts=None):
        data = json.loads(Path(path).read_text()) if templates is None else {"templates": templates}
        self.templates = []
        for t in data["templates"]:
            g = G.glyph(t["strokes"], self.step)
            if len(g["geo"][0]):
                self.templates.append({**g, "ch": t["ch"], "topo": tuple(t["topo"]) if t.get("topo") else None,
                                       "lb": t.get("lb"), "rb": t.get("rb")})
        self.descriptors = np.array([t["d"] for t in self.templates]) if self.templates else np.zeros((0, G.GX * G.GY))
        self.topos = [t["topo"] for t in self.templates]
        self.vocabulary = frozenset(data.get("vocabulary", ())) if vocabulary is None else vocabulary
        self.short = frozenset(data.get("short_words", ())) if short is None else short
        # How many documents print each word (ink_glyphs.json's word_counts, in the vocabulary's order).
        if counts is None:
            listed = data.get("word_counts") if vocabulary is None else None
            counts = dict(zip(data.get("vocabulary", ()), listed)) if listed else {}
        self.counts = counts
        self._by_length: dict | None = None
        self._memo: dict = {}
        self._groups: dict = {}

    def extended(self, templates: list) -> "Reader":
        """This reader with more templates (a page's own glyphs, learn())."""
        out = object.__new__(type(self))
        out.templates = self.templates + templates
        out.descriptors = np.array([t["d"] for t in out.templates])
        out.topos = [t.get("topo") for t in out.templates]
        out.bearings = self.bearings
        out.vocabulary = self.vocabulary
        out.short = self.short
        out.counts = self.counts
        out._by_length = self._by_length
        out._memo = {}
        out._groups = self._groups
        return out

    def learn(self, readings: list) -> list:
        """Templates of a page's own glyphs that no template reads (a font's G the corpus never commented), each
        learned from words the vocabulary fills one way only: a word of four letters or more with one glyph unread
        and every other read as a letter, and one letter that the vocabulary's words of its length put there (or
        the one their documents print FILL_DOMINANT times as often as the others'). A shape is learned when two different words agree on it, and no other character's template would be
        read for it (within TAU, and HAUSDORFF at its worst point: a C is no G)."""
        if self._by_length is None:
            self._by_length = {}
            for w in self.vocabulary:
                self._by_length.setdefault(len(w), []).append(w)
        same = {"0": "O", "1": "I"}
        fills: dict = {}
        for rd in readings:
            for word in _split_words(rd["resolved"]):
                unread = [i for i, (c, _) in enumerate(word) if c == UNKNOWN]
                if len(unread) != 1 or len(word) < 4 or rd["glyphs"].get(id(word[unread[0]])) is None:
                    continue
                known = [(i, same.get(c, c).upper()) for i, (c, _) in enumerate(word) if c != UNKNOWN]
                if not all(c.isalpha() for _, c in known):
                    continue
                at = unread[0]
                # The glyph stands as the word's letters do (a semicolon after a word is no S of a plural).
                ext = rd.get("extents", {})
                feet = sorted(ext[id(e)][0] for i, e in enumerate(word) if i != at and id(e) in ext)
                heads = sorted(ext[id(e)][1] for i, e in enumerate(word) if i != at and id(e) in ext)
                own = ext.get(id(word[at]))
                if own is None or not feet or abs(own[0] - feet[len(feet) // 2]) > 0.2 \
                        or abs(own[1] - heads[len(heads) // 2]) > 0.2:
                    continue
                # The letter the words of its length that fit put there; several, the one the documents print that
                # many times more often (WATER over LATER and CATER), where the vocabulary's counts are known.
                fit: dict = {}
                for w in self._by_length.get(len(word), ()):
                    if all(same.get(w[i], w[i]) == c for i, c in known):
                        fit[w[at]] = fit.get(w[at], 0) + self.counts.get(w, 1)
                if not fit:
                    continue
                top = max(fit, key=fit.get)
                if len(fit) > 1 and (not self.counts or fit[top] < FILL_DOMINANT * (sum(fit.values()) - fit[top])):
                    continue
                letters = {top}
                spelled = "".join(c for c, _ in word)
                fills.setdefault(letters.pop(), []).append((rd["glyphs"][id(word[at])], spelled))
        out = []
        for ch, found in sorted(fills.items()):
            clusters: list = []
            for g, spelled in found:
                for cl in clusters:
                    if abs(cl["g"]["w"] - g["w"]) < 0.1 and G.chamfer(cl["g"]["geo"], g["geo"]) < G.CLUSTER:
                        cl["words"].add(spelled)
                        cl["seen"] += 1
                        break
                else:
                    clusters.append({"g": g, "words": {spelled}, "seen": 1})
            for cl in clusters:
                # Two different words agree on the shape; or one word, printed LEARN_REPEATS times, whose letter's
                # templates are the shape's nearest though none is near enough (a font's W, its middle apex at full
                # height: WATER eight times on a riser).
                # Or one word, where the page reads that letter elsewhere in the same shape (its font's G, read where
                # its points fall nearer the template: GENERAL's and MANAGEMENT's, ENERGY's left unread).
                if len(cl["words"]) < 2 and not (cl["seen"] >= LEARN_REPEATS and self.counts
                                                 and self._nearest_char(cl["g"]) == ch) \
                        and not _reads_alike(readings, ch, cl["g"]):
                    continue
                # A filled glyph is learned only with pieces and holes its character's own templates have.
                topo = cl["g"].get("topo")
                if topo is not None and not any(t["ch"] == ch and t.get("topo") == topo for t in self.templates):
                    continue
                sims = self._similar(cl["g"], cl["g"].get("topo"))
                if any(self.templates[i]["ch"] != ch and G.chamfer(self.templates[i]["geo"], cl["g"]["geo"]) < self.tau
                       and G.hausdorff(self.templates[i]["geo"], cl["g"]["geo"]) < self.hausdorff
                       for i in np.argsort(-sims)[:CANDIDATES] if sims[i] > -np.inf):
                    continue
                out.append({**cl["g"], "ch": ch})
        return out

    def decode(self, readings: list) -> list:
        """Templates of a page's own font where its words hold several glyphs no template reads (AutoCAD's TXT: its
        O, C, P, R, D, G, S each a shape the corpus never commented): the unread glyphs grouped by shape, and a group
        taken as a letter where DECODE_WORDS different words or more pin it there (every word of the vocabulary that
        fits them puts that letter there) and DECODE_DOMINANT times as many as pin it to any other; a group pinned,
        the words are fitted again with it. A shape another character's template would read is not taken."""
        same = {"0": "O", "1": "I"}
        clusters: list = []
        cid: dict = {}
        for rd in readings:
            for e in rd["resolved"]:
                if e[0] != UNKNOWN:
                    continue
                g = rd["glyphs"].get(id(e))
                if g is None or not len(g["geo"][0]):
                    continue
                for i, cl in enumerate(clusters):
                    if cl.get("topo") == g.get("topo") and abs(cl["w"] - g["w"]) < 0.1 \
                            and G.chamfer(cl["geo"], g["geo"]) < G.CLUSTER:
                        cid[id(e)] = i
                        break
                else:
                    cid[id(e)] = len(clusters)
                    clusters.append(g)
        if not clusters:
            return []
        patterns: set = set()
        for rd in readings:
            ext = rd.get("extents", {})

            def letterlike(e, *, ext=ext):
                # An unread glyph standing as a capital does, foot on the line and head at the lettering's (a comma or
                # a period after a word is no S of a plural).
                own = ext.get(id(e))
                return own is not None and abs(own[0]) <= 0.15 and abs(own[1] - 1) <= 0.15

            for word in _split_words(rd["resolved"]):
                while word and not word[0][0].isalnum() and not (word[0][0] == UNKNOWN and letterlike(word[0])):
                    word = word[1:]
                while word and not word[-1][0].isalnum() and not (word[-1][0] == UNKNOWN and letterlike(word[-1])):
                    word = word[:-1]
                items = []
                for e in word:
                    if e[0] == UNKNOWN:
                        if id(e) not in cid or not letterlike(e):
                            break
                        items.append(cid[id(e)])
                    elif len(e[0]) == 1 and same.get(e[0], e[0]).upper().isalpha():
                        items.append(same.get(e[0], e[0]).upper())
                    else:
                        break
                else:
                    if len(items) >= 3 and any(isinstance(i, int) for i in items) and any(isinstance(i, str) for i in items):
                        patterns.add(tuple(items))
        if len(patterns) < DECODE_WORDS:
            return []
        index = _position_index(self.vocabulary)
        fits: dict = {}
        for p in patterns:
            cands = None
            for i, item in enumerate(p):
                if isinstance(item, str):
                    got = index.get((len(p), i, item), set())
                    cands = got if cands is None else cands & got
                    if not cands:
                        break
            found = []
            for w in cands or ():
                m: dict = {}
                for i, item in enumerate(p):
                    if isinstance(item, int):
                        ch = same.get(w[i], w[i])
                        if not ch.isalpha() or m.setdefault(item, ch) != ch:
                            break
                else:
                    found.append(m)
            if found:
                fits[p] = found
        assign: dict = {}
        while True:
            votes: dict = {}
            for p, found in fits.items():
                live = [m for m in found if all(assign.get(k, v) == v for k, v in m.items())]
                if not live:
                    continue
                for k in {i for i in p if isinstance(i, int) and i not in assign}:
                    letters = {m[k] for m in live}
                    if len(letters) == 1:
                        votes.setdefault((k, letters.pop()), set()).add(p)
            best = None
            for (k, x), ps in votes.items():
                rivals = max((len(q) for (k2, y), q in votes.items() if k2 == k and y != x), default=0)
                if len(ps) >= DECODE_WORDS and len(ps) >= DECODE_DOMINANT * rivals and (best is None or len(ps) > best[2]):
                    best = (k, x, len(ps))
            if best is None:
                break
            assign[best[0]] = best[1]
        out = []
        for k, x in assign.items():
            g = clusters[k]
            sims = self._similar(g, g.get("topo"))
            if any(self.templates[i]["ch"] != x and G.chamfer(self.templates[i]["geo"], g["geo"]) < self.tau
                   and G.hausdorff(self.templates[i]["geo"], g["geo"]) < self.hausdorff
                   for i in np.argsort(-sims)[:CANDIDATES] if sims[i] > -np.inf):
                continue
            out.append({**g, "ch": x})
        return out

    def _nearest_char(self, g: dict) -> str | None:
        """The character of the template nearest a glyph (by chamfer), however far."""
        sims = self._similar(g, g.get("topo"))
        idx = [i for i in np.argsort(-sims)[:CANDIDATES] if sims[i] > -np.inf]
        if not idx:
            return None
        cham, _ = G.distances(g["geo"], [self.templates[i]["geo"] for i in idx])
        return self.templates[idx[int(np.argmin(cham))]]["ch"]

    def _similar(self, g: dict, topo) -> np.ndarray:
        """Each template's likeness to a glyph by the coarse descriptor; -inf for a template whose topology (a filled
        glyph's pieces and holes, inkglyphs.topology) is not the glyph's."""
        sims = self.descriptors @ g["d"]
        if topo is not None:
            sims = np.where([t is None or t == topo for t in self.topos], sims, -np.inf)
        return sims

    def _bearing(self, ch: str, side: int) -> float:
        """A character's typical side bearing (side 0 left, 1 right), in heights; a pair's, the mean of its two."""
        if ch.startswith(PAIR_MARK):
            return sum(self.bearings.get(c, (0.1, 0.1))[side] for c in ch[1:]) / 2
        return self.bearings.get(ch, (0.1, 0.1))[side]

    def best_char(self, g: dict, topo: tuple | None = None) -> tuple:
        """(the character a glyph is, or None; its distance to the nearest template). A pair the font draws alike
        comes back as PAIR_MARK and the pair, for the word to decide. topo: a filled glyph's pieces and holes, which
        a template must share."""
        if not self.templates or not len(g["geo"][0]):
            return None, 9.0
        sims = self._similar(g, topo)
        cands = [self.templates[i] for i in np.argsort(-sims)[:CANDIDATES]
                 if sims[i] > -np.inf and abs(self.templates[i]["w"] - g["w"]) <= WIDTH_TOL]
        if not cands:
            return None, 9.0
        cham, haus = G.distances(g["geo"], [t["geo"] for t in cands])
        # Each character's nearest template, one whose every stroke lies near the glyph's first (several fonts'
        # templates, and a page's own, read one character: the nearest on average can miss a stroke another holds).
        best: dict = {}
        for t, d, hd in zip(cands, cham, haus):
            ch, ok = t["ch"], bool(hd < self.hausdorff)
            if ch not in best or (ok, -d) > (best[ch][2], -best[ch][0]):
                best[ch] = (float(d), float(hd), ok)
        return self._best({ch: (d, hd) for ch, (d, hd, _) in best.items()})

    def read_glyph(self, strokes: list, topo: tuple | None = None) -> tuple:
        """best_char of a glyph given as its strokes (in units of its string's height). A glyph drawn again (a word
        printed fifty times on a riser) is read once: its strokes, to a hundredth of the height, key the reading."""
        key = (tuple(tuple(round(v, 2) for v in line) for line in strokes), topo, round(self._slack, 4))
        hit = self._memo.get(key)
        if hit is None:
            hit = self.best_char(G.glyph(strokes, self.step), topo)
            if hit[0] is None and self.kind == "stroke":
                bracket = bracket_of(strokes) or paren_of(strokes) or dash_of(strokes) or one_of(strokes)
                if bracket:
                    hit = (bracket, BRACKET_COST)
            if len(self._memo) >= MEMO_MAX:
                self._memo.clear()
            self._memo[key] = hit
        return hit

    def _best(self, best: dict) -> tuple:
        """best_char's decision on each character's nearest template: {character: (chamfer, hausdorff)}."""
        ranked = sorted(best.items(), key=lambda kv: kv[1][0])
        if not ranked or not np.isfinite(ranked[0][1][0]):
            return None, 9.0
        # The nearest character whose every stroke lies near the glyph: one with a stroke far from it (a Q's tail
        # by an O plotted as a polygon, nearer the Q's ring than any O is) cannot be it, and leaves the next to read it.
        near = next(((c, dh) for c, dh in ranked if dh[1] < self.hausdorff), None)
        if near is None or near[1][0] >= self.tau + self._slack:
            return None, ranked[0][1][0]
        c1, (d1, h1) = near
        pair = PAIRS.get(c1)
        # Another character within MARGIN that the glyph could be as well (its strokes all near, as the best's are)
        # leaves the glyph unread; one with a stroke the glyph lacks, or lacking one it has, is no rival (a C beside
        # a G whose bar it lacks).
        for c, (d, hd) in ranked:
            if c == c1:
                continue
            if d - d1 > MARGIN:
                break
            if (not pair or c not in pair) and (hd < self.rival_hausdorff or hd < h1 + self.rival_slack):
                return None, d1
        if not pair:
            return c1, d1
        # A 1 drawn with its flag, clear of every I, is a 1 whatever its word; a bare stroke is either, and an O or a
        # 0 either, as stroke fonts go: the word decides. A filled font's O is round and its 0 narrow, its 1 flagged
        # and its I bare: one clear of the other's every template by twice the margin (a narrow font's O nears a wide
        # font's 0) is itself (CH4CO-50, a points list's AI).
        other = next((d for c, (d, _) in ranked if c in pair and c != c1), 9.0)
        if (c1 == "1" and other - d1 > MARGIN) or (self.kind == "outline" and other - d1 > 2 * MARGIN):
            return c1, d1
        return PAIR_MARK + pair, d1

    def resolve_pairs(self, s: str) -> str:
        """Each pair the font draws alike (O/0, 1/I) read within the unbroken run of letters and digits around it: a
        hyphen or # just before it makes a digit (AHU-1) unless a word the vocabulary knows starts there (FLAT-OVAL);
        a dot or slash makes a letter after a letter (W/O, P.O.)
        unless a digit follows, else a digit (1/2, 3.0); then the nearest letter or digit on its left decides if a
        digit (3460B, 2121A), else the nearest on its right (FLOW, SECTION, B118); at a run's end after letters, a word
        the vocabulary knows keeps the letter, else a 1 after one or two letters or a mark family is a number (S1, CP1,
        AHU1) and an O a letter unless its word holds a digit (B118.P0); a run of nothing but pairs is a number (10),
        and a lone initial before a dot a letter (P. O. BOX)."""
        seq = []
        j = 0
        while j < len(s):
            if s[j] == PAIR_MARK:
                seq.append((None, s[j + 1:j + 3]))
                j += 3
            else:
                seq.append((s[j], None))
                j += 1

        def alnum(e):
            return e[1] is not None or (e[0] or "").isalnum()

        # A run of letters and digits the vocabulary spells one way only (CO2, 1ST, FLOW) is read so; a number is
        # always a spelling (10, not the 1O a slip prints), and so is a word of two letters (FO, beside F0).
        forced: dict = {}
        k = 0
        while k < len(seq):
            if not alnum(seq[k]):
                k += 1
                continue
            e = k
            while e < len(seq) and alnum(seq[e]):
                e += 1
            pairs = [i for i in range(k, e) if seq[i][1] is not None]
            if pairs and len(pairs) <= 4 and e - k >= 2:
                fits = []
                for bits in range(1 << len(pairs)):
                    pick = {i: seq[i][1][(bits >> n) & 1] for n, i in enumerate(pairs)}
                    spelled = "".join(pick.get(i, seq[i][0] or "") for i in range(k, e)).upper()
                    if spelled in self.vocabulary or spelled in self.short or spelled.isdigit():
                        fits.append(pick)
                if len(fits) == 1:
                    forced.update(fits[0])
            k = e
        # Left to right, each pair read with the pairs before it already read: B, then 1, then 0 in B10.
        out: list = []
        for idx, (c, pair) in enumerate(seq):
            if pair is None:
                out.append(c)
                continue
            if idx in forced:
                out.append(forced[idx])
                continue
            letter, digit = (pair[0], pair[1]) if pair[0].isalpha() else (pair[1], pair[0])
            a = idx
            while a > 0 and out[a - 1].isalnum():
                a -= 1
            b = idx
            while b < len(seq) - 1 and alnum(seq[b + 1]):
                b += 1
            lo = idx
            while lo > 0 and out[lo - 1] != " ":
                lo -= 1
            hi = idx
            while hi < len(seq) - 1 and seq[hi + 1][0] != " ":
                hi += 1
            has_digit = any(c2.isdigit() for c2 in out[lo:idx]) or any(c2 is not None and c2.isdigit() for c2, _ in seq[idx + 1:hi + 1])
            before = out[idx - 1] if idx > 0 else None
            left = out[idx - 1] if a < idx else None
            right = next((c2 for c2, p2 in seq[idx + 1:b + 1] if p2 is None), None)
            if before is not None and before in "-#":
                # AHU-1, CH-1A: a mark's number; FLAT-OVAL: a word the vocabulary knows goes on after the hyphen.
                after = letter + "".join(c2 if p2 is None else "?" for c2, p2 in seq[idx + 1:b + 1])
                pick = letter if len(after) >= 3 and after.isalpha() and after.upper() in self.vocabulary else digit
            elif before is not None and before in "./":
                prior = out[idx - 2] if idx >= 2 else None
                if prior is not None and prior.isalpha() and not (right is not None and right.isdigit()):
                    pick = letter
                else:
                    pick = digit
            elif left is not None and left.isdigit():
                pick = digit
            elif right is not None:
                pick = digit if right.isdigit() else letter
            elif left is None:
                # alone between non-letters: an initial before a dot is a letter (P. O. BOX), and so is a run of pairs
                # the vocabulary knows as a word (PHASE III), and one before a slash and a letter (I/L), or another
                # such pair (I/O: no number is 1/0); else a number (10, 1/2)
                after = seq[idx + 1][0] if idx + 1 < len(seq) else None
                after2 = seq[idx + 2] if idx + 2 < len(seq) else (None, None)
                slashed = after == "/" and idx + 1 == b + 1 and (after2[1] is not None or (after2[0] or "").isalpha())
                spelled = "".join((p2[0] if p2[0].isalpha() else p2[1]) if p2 is not None else (c2 or "")
                                  for c2, p2 in seq[idx:b + 1])
                initial = after == "." and idx + 1 == b + 1 and not (after2[0] or "").isdigit() and after2[1] is None
                pick = letter if initial or slashed or (len(spelled) >= 3 and spelled.upper() in self.vocabulary) else digit
            else:
                word = "".join(out[a:idx]) + letter
                prefix = word[:-1].upper()
                whole = "".join(out[a:idx]) + "".join((p2[0] if p2[0].isalpha() else p2[1]) if p2 is not None else (c2 or "")
                                                      for c2, p2 in seq[idx:b + 1])
                if word.upper() in self.vocabulary or (len(whole) >= 3 and whole.upper() in self.vocabulary):
                    pick = letter
                elif letter == "I":
                    pick = digit if (len(prefix) <= 2 or prefix in MARK_FAMILIES or has_digit) else letter
                else:
                    pick = digit if has_digit else letter
            out.append(pick)
        return "".join(out)

    def resolve_case(self, s: str) -> str:
        """A lowercase l and a capital I, which fonts draw alike, read by their word: of a word the vocabulary does
        not know, the one spelling with each l or I the other way that it does (lndependent, Independent)."""
        def fix(m):
            w = m.group(0)
            at = [i for i, c in enumerate(w) if c in "lI"]
            if not at or len(at) > 4 or len(w) < 3 or w.upper() in self.vocabulary:
                return w
            fits = []
            for bits in range(1, 1 << len(at)):
                cs = list(w)
                for n, i in enumerate(at):
                    if (bits >> n) & 1:
                        cs[i] = "I" if cs[i] == "l" else "l"
                if "".join(cs).upper() in self.vocabulary:
                    fits.append("".join(cs))
            return fits[0] if len(fits) == 1 else w

        def capitals(m):
            # A c, o, s, v, w, x or z, which fonts draw as their capitals made small, in a word of capitals is a
            # capital (22_GA's title block: NOT, ARCHITECT, not NoT, ARcHITEcT).
            w = m.group(0)
            if any(c.islower() and c not in ALIKE_CASES for c in w) or not any(c.isupper() and c.lower() not in ALIKE_CASES for c in w):
                return w
            return w.upper()
        return re.sub(r"[A-Za-z]+", capitals, re.sub(r"[A-Za-z]+", fix, s))

    def reading(self, paths: list, boxes: list, run: list, direction: tuple | None = None) -> dict | None:
        """A run read glyph by glyph, before its words are taken: {"resolved": [(character or UNKNOWN or " ",
        [stroke index, ...])], "glyphs": {id of an unread entry: its glyph, as the templates are set}, the frame and
        the strokes}, or None. direction: the reading direction where the caller knows it (a tag's lone 1 under its
        AC reads as the AC does), else the run's own (up or down the sheet where its glyphs stack that way)."""
        if direction is None:
            cx = [(boxes[k][0] + boxes[k][2]) / 2 for k in run]
            cy = [(boxes[k][1] + boxes[k][3]) / 2 for k in run]
            direction = (1.0, 0.0)
            if len(run) >= 2 and (max(cy) - min(cy)) > 1.5 * (max(cx) - min(cx)):
                direction = (0.0, 1.0) if cy[0] <= cy[-1] else (0.0, -1.0)
        if direction == (0.0, 1.0):     # up the sheet: along +y, the letters rising toward -x
            frame, unframe = (lambda x, y: (y, -x)), (lambda u, v: (-v, u))
        elif direction == (0.0, -1.0):  # down the sheet: along -y, the letters rising toward +x
            frame, unframe = (lambda x, y: (-y, x)), (lambda u, v: (v, -u))
        else:
            frame, unframe, direction = (lambda x, y: (x, y)), (lambda u, v: (u, v)), (1.0, 0.0)
        key = (id(paths), tuple(run), direction)
        made = self._groups.get(key) if self._groups.get(key, (None,))[0] is paths else None
        if made is None:
            if self.kind == "stroke":
                units = [[line] for k in run for line in paths[k]]
                framed = [[[frame(x, y) for x, y in line] for line in u] for u in units]
                groups, base, h = G.glyph_groups([u[0] for u in framed])
            else:
                units = [paths[k] for k in run]
                framed = [[[frame(x, y) for x, y in line] for line in u] for u in units]
                groups, base, h = G.outline_groups(framed)
            # A run's glyphs are made once a page: a page's own glyphs learned, its runs are read again with them.
            self._groups[key] = made = (paths, units, framed, groups, base, h)
        _, units, framed, groups, base, h = made
        if not groups or h < MIN_HEIGHT_PT:
            return None
        # A drawing plotted on a coarse grid (AutoCAD's: 0.24 pt at 300 dpi) moves each point of a small glyph off its
        # template by up to half the grid's step: the mean distance allowed takes a quarter step more (Madison's
        # HONEYWELL, its Y 0.0001 over; pn016's commas, the glyph a pair of points across).
        self._slack = GRID_SHARE * G.grid_step([p for u in framed for line in u for p in line]) / h if self.kind == "stroke" else 0.0

        def nominal(g):
            c = (g["box"][0] + g["box"][2]) / 2
            w = max(g["box"][2] - g["box"][0], self.nominal * h)
            return c - w / 2, c + w / 2

        def unit(lines, gx):
            return [[v for x, y in line for v in ((x - gx) / h, (y - base) / h)] for line in lines]

        def apart(g):
            """A shape of touching letters (inkglyphs.outline_groups' splits) as the two letters its pieces read best
            as, where the whole reads as nothing; else the shape."""
            if not g.get("splits") or self.read_glyph(unit(g["lines"], g["box"][0]), g["topo"])[0] is not None:
                return [g]
            best = None
            for halves in g["splits"]:
                reads = [self.read_glyph(unit(p["lines"], p["box"][0]), p["topo"]) for p in halves]
                if all(ch is not None for ch, _ in reads) and (best is None or sum(d for _, d in reads) < best[0]):
                    best = (sum(d for _, d in reads), list(halves))
            return best[1] if best else [g]

        if self.kind == "outline":
            groups = [part for g in groups for part in apart(g)]
        n = len(groups)
        best: list = [(0.0, [])] + [(9e9, None)] * n
        for i in range(n):
            if best[i][1] is None:
                continue
            gap = (nominal(groups[i])[0] - nominal(groups[i - 1])[1]) / h if i > 0 else 0.0
            space = i > 0 and gap > self.space and not self.bearings
            for take in (1, 2, 3):
                j = i + take
                if j > n:
                    break
                # No character is wider than WIDEST_CHAR heights: glyphs that span more are two characters.
                if take > 1 and groups[j - 1]["box"][2] - groups[i]["box"][0] > WIDEST_CHAR * h:
                    break
                # A filled character of separate pieces has a small one (an i's dot, a colon's, a quote's ticks, a
                # percent's rings): full-height pieces side by side are characters each.
                if take > 1 and self.kind == "outline" and all(g["box"][3] - g["box"][1] >= 0.6 * h for g in groups[i:j]):
                    continue
                topo = (sum(g["topo"][0] for g in groups[i:j]), sum(g["topo"][1] for g in groups[i:j])) \
                    if self.kind == "outline" else None
                ch, d = self.read_glyph(unit([line for g in groups[i:j] for line in g["lines"]],
                                             min(g["box"][0] for g in groups[i:j])), topo)
                if ch is None:
                    if take > 1:
                        continue
                    ch, d = UNKNOWN, UNKNOWN_COST
                cost = best[i][0] + d + 0.02 * (take - 1)
                if cost < best[j][0]:
                    chars = list(best[i][1])
                    if space:
                        chars.append((" ", [], gap, None))
                    chars.append((ch, [m for g in groups[i:j] for m in g["members"]], i if ch == UNKNOWN else None, (i, j)))
                    best[j] = (cost, chars)
        if best[n][1] is None:
            return None
        chars = best[n][1]
        if self.bearings:
            # A proportional font's letters stand apart by their side bearings (a 1's are wide, an I's narrow): a
            # space is a gap wider than the two characters' bearings by self.space.
            spaced: list = []
            for e in chars:
                if spaced:
                    a = spaced[-1]
                    gap = (groups[e[3][0]]["box"][0] - groups[a[3][1] - 1]["box"][2]) / h
                    net = gap - self._bearing(a[0], 1) - self._bearing(e[0], 0)
                    if net > self.space:
                        spaced.append((" ", [], net, None))
                spaced.append(e)
            chars = spaced
        # Lowercase lettering's height is its x-height, a cap's two thirds: its letters stand apart by more of it, and
        # a space is judged against the cap height ("one inch", not "o n e in c h").
        letters = [e[0] for e in chars if len(e[0]) == 1 and e[0].isalpha()]
        if letters and 2 * sum(1 for c in letters if c.islower()) > len(letters):
            chars = [e for e in chars if e[0] != " " or e[2] > self.space * LOWER_CAP]
        text = self.resolve_case(self.resolve_pairs("".join(e[0] for e in chars)))
        # resolve_pairs gives one character per entry (a pair's three marks become one); two ticks are an inch mark.
        resolved: list = []
        glyphs: dict = {}
        widths: dict = {}
        extents: dict = {}
        spans: dict = {}
        gaps: dict = {}
        flagged: set = set()
        for c, e in zip(text, chars):
            raw, members, group, span = e[0], e[1], e[2] if e[0] != " " else None, e[3]
            if c == "'" and resolved and resolved[-1][0] == "'":
                resolved[-1] = ('"', resolved[-1][1] + members)
                continue
            entry = (c, list(members))
            resolved.append(entry)
            if raw == " ":
                gaps[id(entry)] = e[2]
            if raw == "1":   # a 1 read by its flag, not a bare stroke the word made a 1
                flagged.add(id(entry))
            if span is not None:
                spans[id(entry)] = span
                extents[id(entry)] = ((min(g["box"][1] for g in groups[span[0]:span[1]]) - base) / h,
                                      (max(g["box"][3] for g in groups[span[0]:span[1]]) - base) / h)
            if group is not None:
                g = groups[group]
                glyphs[id(entry)] = {**G.glyph(unit(g["lines"], g["box"][0]), self.step), "topo": g.get("topo")}
                widths[id(entry)] = (g["box"][2] - g["box"][0]) / h
        def shape_of(entry):
            """A read character's glyph, as the templates are set, where it is one group (learn: the page's own)."""
            span = spans.get(id(entry))
            if span is None or span[1] - span[0] != 1:
                return None
            g = groups[span[0]]
            return {**G.glyph(unit(g["lines"], g["box"][0]), self.step), "topo": g.get("topo")}

        return {"resolved": resolved, "glyphs": glyphs, "widths": widths, "extents": extents, "gaps": gaps,
                "flagged": flagged, "units": units, "framed": framed, "unframe": unframe, "direction": direction,
                "base": base, "h": h, "shape_of": shape_of}

    def read_run(self, paths: list, boxes: list, run: list, rd: dict | None = None) -> dict | None:
        """One run's string, or None: {"text", "direction" (reading, page space), "origin" (the baseline's start),
        "width" (along the line), "height" (the lettering's), "words": [[word, x0, y0, x1, y1], ...]}, page space
        (PDF user space, y up). rd: the run's reading(), where the caller has it."""
        rd = rd if rd is not None else self.reading(paths, boxes, run)
        if rd is None:
            return None
        resolved = rd["resolved"]
        glyphs = [c for c, _ in resolved if c != " "]
        if 3 * glyphs.count(UNKNOWN) > len(glyphs):
            return None
        # An unread glyph at a word's edge as narrow as a bracket or a parenthesis, standing as no letter does (below
        # the line, short of the lettering's head, or above its foot: a semicolon, a comma, a bracket), ends the
        # word; a wider one, or one standing as a letter (an L, a Y), is an unread letter, and the word is not read,
        # as one with an unread glyph inside it is not.
        def narrow(e):
            if not self.strip_narrow or rd["widths"].get(id(e), 9.0) > NARROW_UNREAD:
                return False
            y0, y1 = rd["extents"].get(id(e), (0.0, 1.0))
            return y0 < -0.1 or y1 < 0.75 or y0 > 0.4
        # A word left unread, of two glyphs or more, takes with it a neighbour it stands apart from by a narrow space
        # (under NARROW_SPACE of the font's space): a space that narrow can split one word, and its read half (ER of
        # POWER) is no word of the drawing. A lone unread glyph is a sign of its own (an & no template reads).
        parts: list = []   # [entries, the space before it (its gap, or None)]
        gap = None
        word: list = []
        for e in resolved:
            if e[0] == " ":
                if word:
                    parts.append([word, gap])
                word, gap = [], rd.get("gaps", {}).get(id(e))
            else:
                word.append(e)
        if word:
            parts.append([word, gap])
        kept: list = []
        for word, _ in parts:
            while word and word[0][0] == UNKNOWN and narrow(word[0]):
                word = word[1:]
            while word and word[-1][0] == UNKNOWN and narrow(word[-1]):
                word = word[:-1]
            kept.append(word if word and all(c != UNKNOWN for c, _ in word) else (None if len(word) > 1 else False))
        close = lambda g: g is not None and g < NARROW_SPACE * self.space  # noqa: E731
        words: list = []
        unread: list = []   # the glyphs of the words left unread since the last word kept
        for k, word in enumerate(kept):
            if not word:
                unread += parts[k][0]
                continue
            if (k > 0 and kept[k - 1] is None and close(parts[k][1])) \
                    or (k + 1 < len(kept) and kept[k + 1] is None and close(parts[k + 1][1])):
                unread += word
                continue
            # Words no template reads between two words read (COOLER & IRRIGATION's &; COGEN EQUIPMENT, MAU-1 with
            # the Q unread) stand in the string as one UNREAD_MARK where they are: the words around them are not one
            # phrase without them, nor two lines of text.
            if unread and words:
                words.append([(UNREAD_MARK, [m for _, ms in unread for m in ms])])
            unread = []
            words.append(word)
        if words and words[-1][0][0] == UNREAD_MARK:
            words.pop()
        # Shapes linework draws as well (a bar, a dash, a tick) are no lettering by themselves; a 1 with its flag is.
        # A glyph left unread says nothing either way.
        if not words or all((e[0] in LINEWORK_ONLY and id(e) not in rd["flagged"]) or e[0] == UNREAD_MARK
                            for w in words for e in w):
            return None
        units, framed = rd["units"], rd["framed"]
        us = [u for w in words for _, ms in w for m in ms for line in framed[m] for u, _ in line]
        u0, u1 = min(us), max(us)
        ox, oy = rd["unframe"](u0, rd["base"])

        def box(members):
            bs = [G.bbox(units[m]) for m in members]
            return [round(min(b[0] for b in bs), 2), round(min(b[1] for b in bs), 2),
                    round(max(b[2] for b in bs), 2), round(max(b[3] for b in bs), 2)]

        return {
            "text": " ".join("".join(c for c, _ in w) for w in words),
            "direction": list(rd["direction"]),
            "origin": [round(ox, 2), round(oy, 2)],
            "width": round(u1 - u0, 2),
            "height": round(rd["h"], 2),
            "words": [["".join(c for c, _ in w), *box([m for _, ms in w for m in ms])] for w in words],
        }


class OutlineReader(Reader):
    """Lettering turned to filled shapes (a TrueType font plotted as geometry), read with the outlines of PDFium's own
    standard fonts (inkglyphs.font_outline_templates) and the strokes reader's vocabulary. Outlines differ more from
    font to font than an SHX font's strokes do (a stroke's weight moves both its edges), so a glyph is taken within
    OUTLINE_TAU and OUTLINE_HAUSDORFF of its template, and only of a template with its pieces and holes
    (inkglyphs.topology: an S is no B, a 5 no 6, whatever the font); a rival stands within the strokes' HAUSDORFF, or
    within OUTLINE_RIVAL_SLACK of the best's own farthest point (a C is no rival to a G, whose bar lies inside its
    bowl); the rest is the stroke reader's (pairs, a page's own glyphs learned). It reads capitals, digits and the
    signs drawings print (OUTLINE_CHARS): a lowercase letter is mostly left unread."""

    kind = "outline"
    tau = OUTLINE_TAU
    hausdorff = OUTLINE_HAUSDORFF
    rival_hausdorff = HAUSDORFF
    rival_slack = OUTLINE_RIVAL_SLACK
    strip_narrow = False   # a font's brackets and parentheses are its own templates: a narrow unread glyph is a letter
    nominal = 0.0          # a TrueType font spaces each letter by its own width (an I's narrow box is its own)
    space = OUTLINE_SPACE
    step = OUTLINE_STEP

    def __init__(self, vocabulary=frozenset(), short=frozenset(), counts=None):
        super().__init__(templates=G.font_outline_templates(), vocabulary=vocabulary, short=short, counts=counts or {})
        sides: dict = {}
        for t in self.templates:
            if t.get("lb") is not None:
                sides.setdefault(t["ch"], []).append((t["lb"], t["rb"]))
        self.bearings = {ch: (float(np.median([a for a, _ in v])), float(np.median([b for _, b in v]))) for ch, v in sides.items()}


def bracket_of(strokes: list) -> str | None:
    """[ or ] by its shape, where no template reads a glyph: an upright spine as tall as the lettering or taller, and
    two ticks along the line at its ends, both to its right ([) or both to its left (]), and nothing else. No harvested
    comment teaches a bracket (AutoCAD's designations, [B118.P1], and keynotes print them), and its shape is the same
    in every font that draws it with lines."""
    segs = [(x0, y0, x1, y1) for line in strokes
            for (x0, y0), (x1, y1) in zip(zip(line[0::2], line[1::2]), zip(line[2::2], line[3::2]))
            if abs(x1 - x0) + abs(y1 - y0) > 1e-6]
    if len(segs) != 3:
        return None
    upright = [s for s in segs if abs(s[2] - s[0]) <= 0.05 and abs(s[3] - s[1]) >= 0.9]
    if len(upright) != 1:
        return None
    sx, lo, hi = upright[0][0], min(upright[0][1], upright[0][3]), max(upright[0][1], upright[0][3])
    sides = []
    for s in segs:
        if s is upright[0]:
            continue
        if abs(s[3] - s[1]) > 0.05 or not 0.1 <= abs(s[2] - s[0]) <= 0.6:
            return None
        y = (s[1] + s[3]) / 2
        if min(abs(y - lo), abs(y - hi)) > 0.05:
            return None
        near, far = (s[0], s[2]) if abs(s[0] - sx) <= abs(s[2] - sx) else (s[2], s[0])
        if abs(near - sx) > 0.05:
            return None
        sides.append(1 if far > sx else -1)
    ends = sorted((s[1] + s[3]) / 2 for s in segs if s is not upright[0])
    if abs(ends[0] - lo) > 0.05 or abs(ends[1] - hi) > 0.05 or sides[0] != sides[1]:
        return None
    return "[" if sides[0] > 0 else "]"


def paren_of(strokes: list) -> str | None:
    """( or ) by its shape, where no template reads a glyph: one curved stroke from the lettering's head (or above it)
    to its foot (or below it), no wider than PAREN_WIDE heights, bowed by a tenth of the height or more to the left (()
    or to the right ()) of the line between its ends, every point of it on that side. A status's parentheses, (E) and
    (F), print in fonts the comments never paired."""
    if len(strokes) != 1 or len(strokes[0]) < 8:
        return None
    pts = list(zip(strokes[0][0::2], strokes[0][1::2]))
    (xa, ya), (xb, yb) = pts[0], pts[-1]
    lo, hi = min(ya, yb), max(ya, yb)
    xs = [x for x, _ in pts]
    if hi - lo < 0.9 or lo > 0.05 or hi < 0.95 or max(xs) - min(xs) > PAREN_WIDE or abs(xa - xb) > 0.1:
        return None
    if any(not lo - 0.02 <= y <= hi + 0.02 for _, y in pts):
        return None
    chord = (xa + xb) / 2
    offsets = [x - chord for x, _ in pts[1:-1]]
    if max(offsets) <= 0.02 and min(offsets) <= -0.1:
        return "("
    if min(offsets) >= -0.02 and max(offsets) >= 0.1:
        return ")"
    return None


def dash_of(strokes: list) -> str | None:
    """- by its shape, where no template reads a glyph: one straight stroke along the line at the lettering's middle
    (between DASH_MIDDLE of its height), DASH_LONG heights long. Fonts draw their hyphen at their own length (pn072's
    AHU-1, 0.77 of its height where the templates' are 0.68)."""
    if len(strokes) != 1:
        return None
    pts = list(zip(strokes[0][0::2], strokes[0][1::2]))
    xs, ys = [x for x, _ in pts], [y for _, y in pts]
    if max(ys) - min(ys) > 0.05 or not DASH_LONG[0] <= max(xs) - min(xs) <= DASH_LONG[1]:
        return None
    if not DASH_MIDDLE[0] <= (max(ys) + min(ys)) / 2 <= DASH_MIDDLE[1]:
        return None
    return "-"


def one_of(strokes: list) -> str | None:
    """1 by its shape, where no template reads a glyph: an upright stem from the lettering's foot to its head, a flag
    down to its left from the head (ONE_FLAG heights long, 30 to 60 degrees below the line), and at most a bar across
    its foot, centred on it; nothing else. AutoCAD's TXT font sets its 1 on such a bar, which no template holds
    (pn078's IP-1, GCM1)."""
    segs = [(x0, y0, x1, y1) for line in strokes
            for (x0, y0), (x1, y1) in zip(zip(line[0::2], line[1::2]), zip(line[2::2], line[3::2]))
            if abs(x1 - x0) + abs(y1 - y0) > 1e-6]
    stems = [s for s in segs if abs(s[2] - s[0]) <= 0.05 and abs(s[3] - s[1]) >= 0.9]
    if len(stems) != 1 or not 2 <= len(segs) <= 3:
        return None
    sx = (stems[0][0] + stems[0][2]) / 2
    lo, hi = min(stems[0][1], stems[0][3]), max(stems[0][1], stems[0][3])
    if lo > 0.05 or hi < 0.95:
        return None
    flag = bar = None
    for s in segs:
        if s is stems[0]:
            continue
        (ax, ay), (bx, by) = sorted([(s[0], s[1]), (s[2], s[3])], key=lambda p: -p[1])   # head end first
        length = ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5
        if abs(ay - by) <= 0.05 and abs(ay - lo) <= 0.05 and abs((ax + bx) / 2 - sx) <= 0.08 and 0.15 <= length <= 0.6:
            bar = s
        elif abs(ax - sx) <= 0.05 and abs(ay - hi) <= 0.05 and bx < sx - 0.05 and ONE_FLAG[0] <= length <= ONE_FLAG[1] \
                and 0.5 <= (ay - by) / max(sx - bx, 1e-6) <= 1.75:
            flag = s
        else:
            return None
    return "1" if flag is not None and (bar is not None or len(segs) == 2) else None


def _split_words(resolved: list) -> list:
    """A reading's entries as words (the entries between spaces)."""
    words, word = [], []
    for e in resolved:
        if e[0] == " ":
            if word:
                words.append(word)
            word = []
        else:
            word.append(e)
    if word:
        words.append(word)
    return words


def runs_of(boxes: list) -> list:
    """Consecutive paths in content order, each small and near the one before: one text object's glyphs. Near is
    measured against the run's lettering (its larger glyphs' size), not a dot's."""
    runs, cur, sizes, band = [], [], [], None
    for k, (x0, y0, x1, y1) in enumerate(boxes):
        size = max(x1 - x0, y1 - y0)
        if size > MAX_GLYPH_PT:
            if cur:
                runs.append(cur)
            cur, sizes, band = [], [], None
            continue
        if cur:
            px0, py0, px1, py1 = boxes[cur[-1]]
            lettering = sorted(sizes)[len(sizes) // 2] if sizes else 0
            sz = max(lettering, size, max(px1 - px0, py1 - py0), 1.0)
            gap = max(x0 - px1, px0 - x1, y0 - py1, py0 - y1, 0)
            # A glyph drawn in pieces stands within its line's height: SET32-01's S-301 draws its 3 as a top bar, then
            # the tail 24pt below it, then the body. A piece within a line's band is as far as it is along the line.
            if band is not None and band[2] - band[0] > band[3] - band[1] and band[1] <= y0 and y1 <= band[3]:
                gap = max(x0 - px1, px0 - x1, 0)
            if gap > RUN_GAP * sz:
                runs.append(cur)
                cur, sizes, band = [], [], None
        cur.append(k)
        if size >= 1.0:
            sizes.append(size)
            band = (x0, y0, x1, y1) if band is None else \
                (min(band[0], x0), min(band[1], y0), max(band[2], x1), max(band[3], y1))
    if cur:
        runs.append(cur)
    return runs


def _glyph_boxes(boxes: list, slack: float = 0.3) -> list:
    """Boxes that touch or overlap (within slack points) merged, in the order of their first box."""
    out: list = []
    for box in boxes:
        box = tuple(box)
        merged = True
        while merged:
            merged = False
            for i, o in enumerate(out):
                if box[0] <= o[2] + slack and o[0] <= box[2] + slack and box[1] <= o[3] + slack and o[1] <= box[3] + slack:
                    box = (min(box[0], o[0]), min(box[1], o[1]), max(box[2], o[2]), max(box[3], o[3]))
                    del out[i]
                    merged = True
                    break
        out.append(box)
    return out


def _lines_across(boxes: list, across: tuple) -> list:
    """Boxes (indices) in lines: those whose extents across the line (indices across of each box) overlap by half of
    the smaller, a box without extent across joining the line it lies within."""
    parent = list(range(len(boxes)))

    def find(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for a in range(len(boxes)):
        for b in range(a + 1, len(boxes)):
            lo = max(boxes[a][across[0]], boxes[b][across[0]])
            hi = min(boxes[a][across[1]], boxes[b][across[1]])
            small = min(boxes[a][across[1]] - boxes[a][across[0]], boxes[b][across[1]] - boxes[b][across[0]])
            if hi >= lo and hi - lo >= 0.5 * small:
                parent[find(a)] = find(b)
    groups: dict = {}
    for k in range(len(boxes)):
        groups.setdefault(find(k), []).append(k)
    return sorted(groups.values(), key=len, reverse=True)


STACKED_MAX = 24     # a run of at most this many paths may be lettering on two or three lines (a tag's AC over its 1)


def lettering_like(boxes: list, stacked: bool = True) -> bool:
    """Whether a run of path objects (their page boxes, PDFium's) stands as lettering does, along the page or up it:
    two objects or more, most of them as tall as the run's lettering (MIN_HEIGHT_PT to MAX_GLYPH_PT) with their
    feet or heads in line (two objects: both, closer in line), none wider than four letters, the run longer than a
    letter (two narrow digits, 42, are); PDFium's bounds take in a stroke's width and its sharp corners' miters (an M's points),
    so feet or heads, not both. A hatch, a dimension's ticks or a plan's furniture is read no further: reading
    a run costs a glyph match a stroke, and a plan can draw 700,000 paths."""
    if len(boxes) < 2:
        return False
    for b in (boxes, [(y0, x0, y1, x1) for x0, y0, x1, y1 in boxes]):
        tall = sorted(q[3] - q[1] for q in b if q[3] - q[1] > 0.5)
        if len(tall) < 2:
            continue
        h = tall[len(tall) // 2]
        if not MIN_HEIGHT_PT <= h <= MAX_GLYPH_PT or any(q[2] - q[0] > 4 * h for q in b):
            continue
        if max(q[2] for q in b) - min(q[0] for q in b) < 1.2 * h:
            continue
        up = [q for q in b if q[3] - q[1] > 0.5 * h]
        foot = sorted(q[1] for q in up)[len(up) // 2]
        head = sorted(q[3] for q in up)[len(up) // 2]
        if len(b) == 2:
            if len(up) == 2 and (abs(up[0][1] - up[1][1]) <= 0.15 * h or abs(up[0][3] - up[1][3]) <= 0.15 * h):
                return True
            continue
        if len(up) >= 2 and sum(1 for q in up if abs(q[1] - foot) <= 0.25 * h or abs(q[3] - head) <= 0.25 * h) >= 0.7 * len(up):
            return True
    # Lettering stacked on two or three short lines (a tag's AC over its 1, a symbol's two words): its longest line
    # stands as lettering, and the rest are as tall as it.
    if stacked and 3 <= len(boxes) <= STACKED_MAX:
        for across in ((1, 3), (0, 2)):
            lines = _lines_across(boxes, across)
            if not 2 <= len(lines) <= 3 or len(lines[0]) < 2:
                continue
            first = [boxes[k] for k in lines[0]]
            if not lettering_like(first, stacked=False):
                continue
            tall = lambda q, across=across: q[across[1]] - q[across[0]]  # noqa: E731
            h = sorted(tall(q) for q in first)[len(first) // 2]
            # (each line by its median path: a parenthesis stands taller than the letters it holds)
            if all(0.7 * h <= sorted(tall(boxes[k]) for k in line)[len(line) // 2] <= 1.3 * h for line in lines[1:]):
                return True
    return False


SAMPLE_RUNS = 60     # a page's first lettering-like runs read before deciding it is lettered in ink at all ...
SAMPLE_STRINGS = 3   # ... and the strings they must give for the rest to be read
LEARN_ROUNDS = 3     # rounds of learning a page's own glyphs (Reader.learn)
FILL_DOMINANT = 3    # a letter learned where the words putting it there are printed this many times as often as the rest
LEARN_REPEATS = 3    # ... from one word alone where the page prints it this many times and the letter's templates are nearest
PACKED_MAX_LINES = 8  # a path beside a run with more strokes than this is linework, not a rule with a letter's stroke
SHORT_OBJECTS = 3    # a run of at most this many objects too short to stand as lettering (a schedule's 9, its 11) ...
SHORT_HEIGHT = 0.15  # ... is read beside lettering of its own height, to this share


def page_strings(page, reader: Reader, outline_reader: Reader | None = None) -> list:
    """The page's ink lettering: read_run's records, page space, its lettering drawn as strokes (reader) and, given
    outline_reader, its lettering turned to filled shapes. Runs are found from the path objects' boxes (runs_of), and
    only a run that stands as lettering (lettering_like) is read; a page whose first SAMPLE_RUNS such runs give fewer
    than SAMPLE_STRINGS strings letters nothing in ink of that kind (a plan's symbols, its furniture and its arrowheads
    stand in line too), and is read no further. The glyphs no template reads are then learned from the page's own
    words (Reader.learn), up to LEARN_ROUNDS times, and the runs holding them read again. A run too short to stand as
    lettering (SHORT_OBJECTS) is read where it is drawn next to lettering of its height."""
    out = _kind_strings(G.stroked_objects(page), reader, packed=True)
    if outline_reader is not None:
        out += _kind_strings(G.stroked_objects(page, filled=True), outline_reader, packed=False)
    return out


class _Strokes:
    """Strokes taken out of a path object that packs a sheet's lettering (_unpacked), already in page space."""
    __slots__ = ("lines",)

    def __init__(self, lines: list):
        self.lines = lines


def _lines_of(obj, m, curves: bool = False) -> list:
    """A path object's polylines in page space (inkglyphs.path_lines), or the strokes _unpacked took out."""
    return obj.lines if isinstance(obj, _Strokes) else G.path_lines(obj, m, curves=curves)


PACKED_PAGE_GLYPHS = 30   # a page drawing fewer path objects as small as a glyph than this ...
PACKED_STROKES = 40       # ... letters in objects of this many strokes or more, most of them no longer than a glyph


def _unpacked(objects: list) -> list:
    """A page whose lettering AutoCAD packed into a few path objects of hundreds of strokes each across the sheet (pn078's
    sheets: 54 objects, up to 517 strokes), read stroke by stroke: each stroke of such an object no longer than a glyph
    is an object of its own, in drawing order, so that runs are found from strokes as from a text object's glyphs; their
    longer strokes are linework, left out. A page drawing its glyphs as objects of their own is read as it is."""
    if sum(1 for _, _, b in objects if max(b[2] - b[0], b[3] - b[1]) <= MAX_GLYPH_PT) >= PACKED_PAGE_GLYPHS:
        return objects
    out = []
    for obj, m, box in objects:
        if max(box[2] - box[0], box[3] - box[1]) <= MAX_GLYPH_PT:
            out.append((obj, m, box))
            continue
        lines = G.path_lines(obj, m)
        small = [(line, lb) for line in lines for lb in (G.line_box(line),) if max(lb[2] - lb[0], lb[3] - lb[1]) <= MAX_GLYPH_PT]
        if len(lines) < PACKED_STROKES or 2 * len(small) < len(lines):
            out.append((obj, m, box))
            continue
        out += [(_Strokes([line]), None, lb) for line, lb in small]
    return out


def _kind_strings(objects: list, reader: Reader, packed: bool) -> list:
    reader._groups = {}
    if packed:
        objects = _unpacked(objects)
    boxes = [b for _, _, b in objects]
    runs: list = []
    tried = 0
    read = 0
    worded = 0
    # (a stroked font's bubbles; a filled font's rings are its letters, an O round its counter)
    found = _bubbles_apart(objects, boxes, runs_of(boxes)) if packed else runs_of(boxes)
    short: list = []

    def paths_of(run):
        paths = [lines for lines in (_lines_of(objects[k][0], objects[k][1], curves=not packed) for k in run) if lines]
        if paths and packed:
            paths += _packed_strokes(objects, boxes, run)
        return paths

    stacked_runs: list = []

    def counts(got):
        # A string read, and whether its words are the vocabulary's (two of three letters or more: a title in a font of
        # its own, SYSTEM ARCHITECTURE over a sheet lettered in another)
        nonlocal read, worded
        if got is None or len(got["text"].replace(" ", "")) < 2:
            return
        read += 1
        if sum(1 for w in got["text"].split() if len(w) >= 3 and w in reader.vocabulary) >= 2:
            worded += 1

    def read_found(at, run):
        paths = paths_of(run)
        if not paths:
            return
        pboxes = [G.bbox(p) for p in paths]
        for sub in runs_of(pboxes):
            rd = reader.reading(paths, pboxes, sub)
            lines = _stacked_lines(reader, paths, pboxes, sub, rd)
            if lines is not None:
                for line, hint, rd_line in lines:
                    runs.append([paths, pboxes, line, rd_line, at, hint, (at, tuple(sub))])
                    counts(reader.read_run(paths, pboxes, line, rd_line))
                continue
            if rd is None:
                continue
            runs.append([paths, pboxes, sub, rd, at, None, None])
            counts(reader.read_run(paths, pboxes, sub, rd))

    for at, run in enumerate(found):
        b = [boxes[k] for k in run]
        # A filled font plotted in pieces (SET32-01's title blocks draw an E as four bars 2-3pt tall) shows no letter's
        # height until its touching pieces are one glyph, as outline_groups makes them.
        if not lettering_like(b, stacked=False) and not (not packed and lettering_like(_glyph_boxes(b), stacked=False)):
            # Lettering on stacked lines is read once the page is known to be lettered (a plan's symbols stack too).
            if lettering_like(b):
                stacked_runs.append(at)
            elif len(run) <= SHORT_OBJECTS:
                short.append(at)
            continue
        tried += 1
        if tried > SAMPLE_RUNS and read < SAMPLE_STRINGS and not worded:
            break
        read_found(at, run)
    # A page gives its lettering in SAMPLE_STRINGS strings, or in one whose words the vocabulary holds.
    if read < SAMPLE_STRINGS and not worded:
        return []
    for at in stacked_runs:
        read_found(at, found[at])
    page_reader = reader
    for _ in range(LEARN_ROUNDS):
        unread = [r for r in runs if any(c == UNKNOWN for c, _ in r[3]["resolved"])]
        learned = page_reader.learn([r[3] for r in unread]) or page_reader.decode([r[3] for r in unread])
        if not learned:
            break
        page_reader = page_reader.extended(learned)
        for r in unread:
            r[3] = page_reader.reading(r[0], r[1], r[2], r[5]) or r[3]
    out = []
    heights: dict = {}
    stacked: dict = {}
    for paths, pboxes, sub, rd, at, hint, split in runs:
        got = page_reader.read_run(paths, pboxes, sub, rd)
        if got is None:
            continue
        if len(got["text"].replace(" ", "")) >= 2:
            out.append((got, at))
            heights.setdefault(at, []).append(got["height"])
            if split is not None:
                stacked.setdefault(split, []).append(got["height"])
        elif split is not None:
            stacked.setdefault(("lone", split), []).append(got)
    # A line of one glyph stacked with lettering of its own height (the 1 under a tag's AC) is read with it.
    for split, lone in list(stacked.items()):
        if split[0] != "lone":
            continue
        sizes = stacked.get(split[1], [])
        for got in lone:
            if any(abs(got["height"] - h) <= SHORT_HEIGHT * h for h in sizes):
                out.append((got, split[1][0]))
    # A run too short to stand as lettering by itself (one or two glyphs: a schedule's 9, its 11; two letters AutoCAD
    # packed into one path) is lettering where the page draws it next to lettering (the run before or after it, in
    # the order the page draws) of its own height, every glyph of it read; a schedule's cells are drawn one after
    # another. Forward, then back: a column of them, each beside the last.
    # A glyph in a ring (a note's number in its bubble, ③; a tag's letter in its circle) is read alone, the ring left
    # out, where it reads whole at a height the page letters in: such a bubble stands by itself, beside no lettering.
    lettered = sorted(h for hs in heights.values() for h in hs)
    # A glyph alone shows no direction to read in: the page's own, the one most of its strings read in.
    ways = [tuple(got["direction"]) for got, _ in out]
    way = max(set(ways), key=ways.count) if ways else None
    for at in short:
        if at in heights or not lettered or not packed:
            continue
        inner = _ringed(objects, boxes, found[at])
        if inner is None:
            continue
        paths = paths_of(inner)
        if not paths:
            continue
        pboxes = [G.bbox(p) for p in paths]
        sub = list(range(len(paths)))
        rd = page_reader.reading(paths, pboxes, sub, way)
        # (a bubble's number is often drawn larger than the notes: within twice the page's lettering either way)
        if rd is None or any(c in (UNKNOWN, " ") for c, _ in rd["resolved"]) or not all(c.isalnum() and c not in "0O" for c, _ in rd["resolved"]) \
                or not any(0.5 * h <= rd["h"] <= 2 * h for h in lettered):
            continue
        got = page_reader.read_run(paths, pboxes, sub, rd)
        if got is not None:
            out.append((got, at))
            heights[at] = [got["height"]]
    for order in (short, short[::-1]):
        for at in order:
            if at in heights:
                continue
            near = heights.get(at - 1, []) + heights.get(at + 1, [])
            if not near:
                continue
            paths = paths_of(found[at])
            if not paths:
                continue
            pboxes = [G.bbox(p) for p in paths]
            sub = list(range(len(paths)))
            rd = page_reader.reading(paths, pboxes, sub)
            if rd is None or any(c == UNKNOWN for c, _ in rd["resolved"]) \
                    or not any(abs(rd["h"] - h) <= SHORT_HEIGHT * h for h in near):
                continue
            got = page_reader.read_run(paths, pboxes, sub, rd)
            if got is not None:
                out.append((got, at))
                heights[at] = [got["height"]]
    return [got for got, _ in out]


RING_SPAN = (1.3, 4.0)   # a glyph's ring is this many times as wide as the glyph is tall
RING_ROUND = 0.8         # ... round: no point of it nearer its middle than this share of its farthest (a circle, a
                         # hexagon; a square's sides fall to 0.71, a bold font's A drawn round its strokes far lower)
RING_MIDDLE = 0.25       # ... and its glyph's middle within this share of its half width of its own


def _round(line: list) -> bool:
    """Whether a closed polyline is round (RING_ROUND), its sides sampled as well as its corners."""
    xs, ys = [x for x, _ in line], [y for _, y in line]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    rs = [math.hypot(x0 + t * (x1 - x0) - cx, y0 + t * (y1 - y0) - cy)
          for (x0, y0), (x1, y1) in zip(line, line[1:]) for t in (0.0, 0.25, 0.5, 0.75)]
    return bool(rs) and min(rs) >= RING_ROUND * max(rs)


def _centred(rb: tuple, inner: list) -> bool:
    """Whether the boxes inner stand at the middle of the box rb (RING_MIDDLE), as a bubble's glyph does."""
    ib = (min(b[0] for b in inner), min(b[1] for b in inner), max(b[2] for b in inner), max(b[3] for b in inner))
    half = (rb[2] - rb[0]) / 2
    return abs((ib[0] + ib[2]) - (rb[0] + rb[2])) / 2 <= RING_MIDDLE * half \
        and abs((ib[1] + ib[3]) - (rb[1] + rb[3])) / 2 <= RING_MIDDLE * half


def _ring_shaped(objects: list, boxes: list, r: int) -> bool:
    """Whether a path is a ring: one closed path, about as wide as tall, round, no larger than a glyph."""
    rb = boxes[r]
    w, h = rb[2] - rb[0], rb[3] - rb[1]
    if not (MIN_HEIGHT_PT <= h <= MAX_GLYPH_PT and 0.7 * h <= w <= 1.4 * h):
        return False
    lines = _lines_of(objects[r][0], objects[r][1])
    return len(lines) == 1 and abs(lines[0][0][0] - lines[0][-1][0]) <= 0.05 * w \
        and abs(lines[0][0][1] - lines[0][-1][1]) <= 0.05 * h and _round(lines[0])


def _bubbles_apart(objects: list, boxes: list, found: list) -> list:
    """Runs with each bubble a run of its own: a ring drawn with the glyph or two inside it (a note's number in its
    bubble, ③, drawn just before its note), set apart from the lettering it is drawn with, beside it in the runs."""
    out = []
    for run in found:
        if len(run) <= SHORT_OBJECTS:
            out.append(run)
            continue
        bubbles, taken = [], set()
        for r in run:
            if r in taken or not _ring_shaped(objects, boxes, r):
                continue
            rb = boxes[r]
            inside = [k for k in run if k != r and k not in taken and boxes[k][0] > rb[0] and boxes[k][2] < rb[2]
                      and boxes[k][1] > rb[1] and boxes[k][3] < rb[3]]
            # The glyph stands clear of its ring, at its middle; a ring just inside another is a letter's second
            # stroke (a duplex font's O), a bar under a closed path's middle a letter's own (a bold font's A).
            tall = max((max(boxes[k][2] - boxes[k][0], boxes[k][3] - boxes[k][1]) for k in inside), default=0.0)
            if 1 <= len(inside) <= 2 and rb[2] - rb[0] >= RING_SPAN[0] * tall \
                    and _centred(rb, [boxes[k] for k in inside]):
                bubbles.append([r] + inside)
                taken.update([r, *inside])
        rest = [k for k in run if k not in taken]
        out += bubbles + ([rest] if rest else [])
    return out


def _ringed(objects: list, boxes: list, run: list) -> list | None:
    """The objects a short run draws inside a ring of its own (a closed path round the rest, about as wide as tall, a few
    times as wide as they are tall), the ring left out; None where the run draws no such ring."""
    for r in run:
        rb = boxes[r]
        w, h = rb[2] - rb[0], rb[3] - rb[1]
        rest = [k for k in run if k != r]
        if not rest or not (0.7 * h <= w <= 1.4 * h):
            continue
        ib = (min(boxes[k][0] for k in rest), min(boxes[k][1] for k in rest), max(boxes[k][2] for k in rest), max(boxes[k][3] for k in rest))
        tall = max(ib[3] - ib[1], ib[2] - ib[0])
        if not (ib[0] > rb[0] and ib[1] > rb[1] and ib[2] < rb[2] and ib[3] < rb[3]) or not w <= RING_SPAN[1] * tall:
            continue
        # The glyph's own ring stands clear of it (1.3 times its size or more); an outer ring may hold an inner one.
        if len(rest) == 1 and w < RING_SPAN[0] * tall:
            continue
        lines = _lines_of(objects[r][0], objects[r][1])
        if len(lines) != 1 or abs(lines[0][0][0] - lines[0][-1][0]) > 0.05 * w or abs(lines[0][0][1] - lines[0][-1][1]) > 0.05 * h:
            continue
        # A ring in a ring, or in a symbol's box (a note's bubble in it): the glyph inside both.
        inner = _ringed(objects, boxes, rest) if len(rest) > 1 else None
        if inner:
            return inner
        # The ring round the glyph itself is round, the glyph at its middle (a bold font's A, drawn round its strokes,
        # holds its bar low).
        if _round(lines[0]) and _centred(rb, [boxes[k] for k in rest]):
            return rest
    return None


def _stacked_lines(reader: Reader, paths: list, boxes: list, sub: list, rd: dict | None) -> list | None:
    """A run of lettering on two lines or more (a tag's AC over its 1, drawn one after the other), read line by line
    where that reads more of its glyphs than the run read as one line: [(line, direction hint, reading)], or None.
    Lines are the run's paths whose extents across the line overlap by half, either way the lettering may run; a
    line of one path is read the way its longest sibling line reads."""
    def told(r):
        return 0 if r is None else sum(1 for c, _ in r["resolved"] if c not in (UNKNOWN, " "))

    if len(sub) < 3 or (rd is not None and all(c != UNKNOWN for c, _ in rd["resolved"])):
        return None
    best, best_told = None, told(rd)
    for across in ((1, 3), (0, 2)):   # lines along x (their extents across in y), or along y
        lines = [sorted(sub[i] for i in line) for line in _lines_across([boxes[k] for k in sub], across)]
        # A group shorter across than most of the lettering (an inch mark's ticks, a dot, a dash) is no line of its
        # own: it joins the line its middle lies nearest.
        def extent(line, *, across=across):
            return (min(boxes[k][across[0]] for k in line), max(boxes[k][across[1]] for k in line))
        tall = max(extent(line)[1] - extent(line)[0] for line in lines)
        real = [line for line in lines if extent(line)[1] - extent(line)[0] >= 0.6 * tall]
        for line in lines:
            if line in real or not real:
                continue
            lo, hi = extent(line)
            mid = (lo + hi) / 2
            home = min(real, key=lambda r: abs((extent(r)[0] + extent(r)[1]) / 2 - mid))
            home.extend(line)
            home.sort()
        lines = sorted(real, key=len, reverse=True)
        if not 2 <= len(lines) <= 3:
            continue
        # A stack: each line under another, their extents along the line overlapping by half the shorter's (a
        # line slanting across the sheet, cut in steps, is none).
        along = (0, 2) if across == (1, 3) else (1, 3)

        def span(line, *, along=along):
            return (min(boxes[k][along[0]] for k in line), max(boxes[k][along[1]] for k in line))
        stack = sorted(lines, key=lambda line: extent(line)[0])
        if any(min(span(a)[1], span(b)[1]) - max(span(a)[0], span(b)[0])
               < 0.5 * min(span(a)[1] - span(a)[0], span(b)[1] - span(b)[0]) for a, b in zip(stack, stack[1:])):
            continue
        first = reader.reading(paths, boxes, lines[0])
        # Lines stacked across y read along x, and lines stacked across x along y (a word's letters side by side
        # are no stack of lines).
        if first is None or (first["direction"] == (1.0, 0.0)) != (across == (1, 3)):
            continue
        read = [(lines[0], None, first)]
        for line in lines[1:]:
            hint = None if len(line) >= 2 else first["direction"]
            r = reader.reading(paths, boxes, line, hint)
            if r is not None:
                read.append((line, hint, r))
        # Every line read whole: a split that leaves a glyph unread is no better reading of the run.
        if len(read) < len(lines) or any(c == UNKNOWN for _, _, r in read for c, _ in r["resolved"]):
            continue
        total = sum(told(r) for _, _, r in read)
        if total > best_told:
            best, best_told = read, total
    return best


def _packed_strokes(objects: list, boxes: list, run: list) -> list:
    """The glyph strokes AutoCAD packed into the path drawn just before or after a run along with a rule: an
    underlined string's underline goes in one object with its last letter's last stroke (an R's leg: CHILLER read
    CHILLEP without it), and that object, as long as the underline, is no glyph to runs_of. Its strokes no longer than
    a letter, lying within the run's box and a letter's height around it, join the run, each as a path of its own."""
    x0 = min(boxes[k][0] for k in run)
    y0 = min(boxes[k][1] for k in run)
    x1 = max(boxes[k][2] for k in run)
    y1 = max(boxes[k][3] for k in run)
    pad = max(min(x1 - x0, y1 - y0), 1.0)
    # A letter's stroke is no longer than the run's letters are tall (a tag's hexagon drawn beside it is no stroke).
    sizes = sorted(max(boxes[k][2] - boxes[k][0], boxes[k][3] - boxes[k][1]) for k in run)
    longest = 1.5 * sizes[len(sizes) // 2]
    out = []
    for k in (run[0] - 1, run[-1] + 1):
        if not 0 <= k < len(objects):
            continue
        b = boxes[k]
        if max(b[2] - b[0], b[3] - b[1]) <= MAX_GLYPH_PT:
            continue
        lines = _lines_of(objects[k][0], objects[k][1])
        if len(lines) > PACKED_MAX_LINES:
            continue
        for line in lines:
            lb = G.line_box(line)
            if max(lb[2] - lb[0], lb[3] - lb[1]) <= min(MAX_GLYPH_PT, longest) and x0 - pad <= lb[0] and lb[2] <= x1 + pad \
                    and y0 - pad <= lb[1] and lb[3] <= y1 + pad:
                out.append([line])
    return out


def source_digest() -> str:
    """This reader's code and templates, as a cache key's part."""
    h = hashlib.sha256()
    for f in (Path(__file__), Path(G.__file__), TEMPLATES):
        try:
            h.update(f.read_bytes())
        except OSError:
            h.update(b"missing")
    try:   # the outline templates are PDFium's own fonts'
        from importlib.metadata import version
        h.update(version("pypdfium2").encode())
    except Exception:  # noqa: BLE001
        pass
    return h.hexdigest()[:16]


_FILE_DIGESTS: dict = {}


def _file_digest(path: str) -> str:
    st = os.stat(path)
    key = (os.path.abspath(path), st.st_size, st.st_mtime_ns)
    if key not in _FILE_DIGESTS:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        _FILE_DIGESTS[key] = h.hexdigest()
    return _FILE_DIGESTS[key]


def _cache_dir() -> Path | None:
    from .settings import SETTINGS
    named = SETTINGS.cache_dir
    if named == "0":
        return None
    if named:
        return Path(named) / "ink-text"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "opentakeoff-ink-text"


_READER: list = []


def _reader() -> Reader:
    if not _READER:
        _READER.append(Reader())
    return _READER[0]


_OUTLINE_READER: list = []


def _outline_reader() -> Reader:
    if not _OUTLINE_READER:
        _OUTLINE_READER.append(OutlineReader(_reader().vocabulary, _reader().short, _reader().counts))
    return _OUTLINE_READER[0]


def page_reading(pdf_path: str, page_no: int, page=None) -> list:
    """A page's ink strings (page_strings), kept on disk once read (OTP_READING_CACHE_DIR names the folder, "0"
    turns it off), keyed by the PDF's bytes, the page and this reader's source and templates. page: the page, open,
    unflattened, where the caller has it."""
    if not TEMPLATES.is_file():
        return []
    cache = _cache_dir()
    hit = None
    if cache is not None:
        try:
            hit = cache / f"{_file_digest(pdf_path)}.{page_no}.{source_digest()}.{os.environ.get('OTP_READ_VISIBLE', 'off')}.json"
            if hit.is_file():
                return json.loads(hit.read_text())
        except (OSError, ValueError):
            hit = None
    if page is None:
        try: import pdfium_guard  # noqa: F401,E401  PDFium is not thread-safe: one lock per process (pdfium_guard.py)
        except ImportError: from backend import pdfium_guard  # noqa: F401
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument(str(pdf_path))
        try:
            pg = doc[page_no - 1]
            try:
                out = page_strings(pg, _reader(), _outline_reader())
            finally:
                pg.close()
        finally:
            doc.close()
    else:
        out = page_strings(page, _reader(), _outline_reader())
    if hit is not None:
        try:
            hit.parent.mkdir(parents=True, exist_ok=True)
            part = hit.with_suffix(f".{os.getpid()}.part")
            part.write_text(json.dumps(out))
            os.replace(part, hit)
        except OSError:
            pass
    return out


def new_strings(strings: list, comments: list, printed) -> list:
    """The strings no SHX comment holds (comments: page-space boxes) and the page's own text does not print at their
    place (printed(box, text): whether it does)."""
    out = []
    for s in strings:
        x0 = min(w[1] for w in s["words"])
        y0 = min(w[2] for w in s["words"])
        x1 = max(w[3] for w in s["words"])
        y1 = max(w[4] for w in s["words"])
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        if any(c[0] - 2 <= cx <= c[2] + 2 and c[1] - 2 <= cy <= c[3] + 2 for c in comments):
            continue
        if printed((x0, y0, x1, y1), s["text"]):
            continue
        out.append(s)
    return out


def _turn(m: tuple, direction: list) -> int:
    a, b, c, d, _e, _f = m
    vx = a * direction[0] + c * direction[1]
    vy = b * direction[0] + d * direction[1]
    return int(round(math.degrees(math.atan2(-vy, vx)))) % 360


# How much longer or shorter than its strokes a line of the page's own text may run and still be the text they letter.
# AutoCAD lays an invisible text layer in its own face (Arial) over SHX lettering so a plot can be searched: on 09_ME's
# sheet 7 its MULTI-SPLIT HEAT PUMP ... SCHEDULE runs 718pt over strokes of 640pt, its SCHEDULE past the strokes' end,
# so the strokes were read again beside it and the table's title read twice ("MULTI-SPLIT MULTI-SPLIT HEAT HEAT ...").
TEXT_DRIFT = 0.25
# The share of a string's run the page's own words must cover for them to be its text, whatever its strokes read.
TEXT_COVER = 0.5


def unprinted_strings(strings: list, m: tuple, drawn: list, comments: list) -> list:
    """The ink strings (page_reading) a page's other words do not already give: none under an SHX comment (comments:
    page-space boxes), and none whose words the page's own text (drawn: pdfiumtext.page_words' words, displayed frame
    m) prints at its place."""
    from . import pdfiumtext

    compact = lambda t: "".join(str(t).split()).upper()  # noqa: E731

    def printed(box, text):
        fx0, fy0, fx1, fy1 = pdfiumtext.to_frame(m, *box)
        pad = min(fx1 - fx0, fy1 - fy0) / 2
        # Across the string a word of the page's text stands on its line (its centre); along it, the text may run
        # longer or shorter than the strokes it is laid over (TEXT_DRIFT), so a word counts where its box reaches the
        # string's run.
        along = 0 if fx1 - fx0 >= fy1 - fy0 else 1
        lo, hi = (fx0, fx1) if along == 0 else (fy0, fy1)
        c0, c1 = (fy0, fy1) if along == 0 else (fx0, fx1)
        slack = pad + TEXT_DRIFT * (hi - lo)
        here = [w for w in drawn if w[along + 2] >= lo - slack and w[along] <= hi + slack
                and c0 - pad <= (w[1 - along] + w[3 - along]) / 2 <= c1 + pad]
        if not here:
            return False
        if compact(text) in compact("".join(w[4] for w in here)):
            return True
        # However the strokes read, the page's own words where they cover most of the string's run are its text: 087_US's
        # points list prints its AI and BI headers as invisible text over their strokes, and the strokes read A1 and B1
        # beside them made the headers "AI A1" and "BI B1".
        spans = sorted((a, b) for a, b in ((max(w[along], lo), min(w[along + 2], hi)) for w in here) if a < b)
        covered, end = 0.0, lo
        for a, b in spans:
            if b > end:
                covered += b - max(a, end)
                end = b
        return covered >= TEXT_COVER * (hi - lo)

    return new_strings(strings, comments, printed)


def ink_words(strings: list, m: tuple, drawn: list, comments: list) -> list:
    """The page's ink strings (page_reading) as words in pdfiumtext.page_words' shape and frame (m: its device map),
    numbered after drawn (the page's own words, the SHX comments' among them), those it already gives left out
    (unprinted_strings)."""
    from . import pdfiumtext

    out: list = []
    for s in unprinted_strings(strings, m, drawn, comments):
        turn = _turn(m, s["direction"])
        for word, x0, y0, x1, y1 in s["words"]:
            bx0, by0, bx1, by1 = pdfiumtext.to_frame(m, x0, y0, x1, y1)
            out.append((bx0, by0, bx1, by1, word, turn, INK_LINE, len(drawn) + len(out)))
    return out


def text_items(strings: list) -> list:
    """Ink strings as the app's text reader takes a line of text (pdf.ts, as shxText.ts's items): [text, a, b, c, d,
    e, f, width, height], the matrix taking a unit glyph to the baseline's start, page space. A string's words more
    than ITEM_GAP heights apart are items of their own: one text object can run on from a revision's date into its
    description, two cells of a table."""
    out = []
    for s in strings:
        dx, dy = s["direction"]
        h = s["height"]
        ox, oy = s["origin"]
        start = ox * dx + oy * dy

        def along(w, *, dx=dx, dy=dy):
            us = [x * dx + y * dy for x in (w[1], w[3]) for y in (w[2], w[4])]
            return min(us), max(us)

        groups: list = []
        for w in s["words"]:
            u0, u1 = along(w)
            if groups and u0 - groups[-1][2] <= ITEM_GAP * h:
                groups[-1][0].append(w[0])
                groups[-1][2] = max(groups[-1][2], u1)
            else:
                groups.append([[w[0]], u0, u1])
        for words, u0, u1 in groups:
            u0 = max(u0, start)
            out.append([" ".join(words), round(h * dx, 3), round(h * dy, 3), round(-h * dy, 3), round(h * dx, 3),
                        round(ox + (u0 - start) * dx, 2), round(oy + (u0 - start) * dy, 2), round(u1 - u0, 2), h])
    return out


def read_page(pdf_path: str, page_no: int) -> dict:
    """One page's ink lettering as the table reader takes it: {"page", "words": [[x0, y0, x1, y1, word, turn], ...]},
    the displayed frame, those the page's text or its SHX comments already give left out."""
    from . import pdfiumtext

    words = [w for w in pdfiumtext.page_words(pdf_path, page_no) if w[6] == INK_LINE]
    return {"page": page_no, "words": [[round(w[0], 2), round(w[1], 2), round(w[2], 2), round(w[3], 2), w[4], w[5]]
                                       for w in words]}


__all__ = ["OutlineReader", "Reader", "ink_words", "lettering_like", "new_strings", "page_reading", "page_strings", "read_page",
           "runs_of", "source_digest", "text_items", "unprinted_strings"]


if __name__ == "__main__":
    import sys

    for n in (int(x) for x in sys.argv[2].split(",")):
        print(json.dumps(read_page(sys.argv[1], n)), flush=True)
