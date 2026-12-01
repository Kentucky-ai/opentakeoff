# Ported from Kentucky AI research opentakeoff/bakeoff/pdftokens.py @ e019c60 (Apache-2.0, (c) Kentucky AI). Provenance: untagged.
"""pdfminer's content-stream tokens, read with fewer steps (#367).

pdfminer reads a page's drawing by tokenizing its content streams one
character state at a time and passing every operand and operator through its
object stack. On a heavy schedule sheet that is most of the table reader's
time: 080_CA's sheet 1 holds 5.3 million tokens, and the tokenizer and the
object loop around it were about 60% of the sheet's read.

install() gives pdfminer's content-stream parser a shorter path for the tokens
a drawing is made of: numbers, operators, names, delimiters, literal strings
and hex strings, each lying wholly inside pdfminer's current read of its
stream. Everything else goes to pdfminer's own code from the same state: a
token that may run on into the next read (pdfminer has quirks at those edges,
and they are kept), a name with # escapes, a comment whose line end is not yet
read, a string escape pdfminer refuses, the end of a stream, and every array,
dictionary, procedure and inline image. So the tokens, their positions and the
objects built from them are pdfminer's own, one for one. web/test/
pdfTokens.test.ts compares them on random content cut into tiny reads and
across stream boundaries; before this was adopted, every page the table reader
reads in the corpus was compared token by token. That was pdfminer.six
20260107: install() checks each pdfminer function this path stands in for, or
leans on, against its source there, and on any other pdfminer leaves pdfminer's
own reading in place.
"""
from __future__ import annotations

import hashlib
import inspect
import logging
import re

from pdfminer import psparser
from pdfminer.pdfinterp import PDFContentParser
from pdfminer.psparser import (
    END_STRING,
    ESC_STRING,
    HEX_PAIR,
    KEYWORD_ARRAY_BEGIN,
    KEYWORD_ARRAY_END,
    KEYWORD_DICT_BEGIN,
    KEYWORD_DICT_END,
    KEYWORD_PROC_BEGIN,
    KEYWORD_PROC_END,
    KWD,
    LIT,
    SPC,
    PSBaseParser,
    PSKeyword,
    PSLiteral,
    PSStackParser,
)

# One token, after any whitespace, NULs and whole comments, chosen by its first
# byte as pdfminer's _parse_main chooses. Each alternative also needs the byte
# that ends its token to be in the read (the lookaheads), where pdfminer looks
# for it; a token that may go on into the next read is left to pdfminer.
#   f  a number with a point: pdfminer's _parse_number into _parse_float
#   i  a number without one (the byte after it is no digit and no point)
#   k  an operator, or true / false (_parse_keyword)
#   l  a name without # escapes, the byte after it no # (_parse_literal)
#   c  any other single byte pdfminer makes a keyword of: [ ] { } ) ' " ...
#   o  <<   x  >>
#   h  a hex string, ended by a byte that is no hex digit and no space
#   g  a > that is not >>: pdfminer reads past it and makes no token
#   s  ( : a literal string, read by _string below
# The whitespace and comments before a token match one way only: a run, then each
# whole comment with the run after it. With a repeat inside a repeat, a run of n
# spaces had 2^n ways, all tried when the token after it ran past the read: 22
# spaces took a second, and a page whose runs reach its reads' ends never ended.
_END = rb"#/%\[\]()<>{}\s"
_TOKEN = re.compile(
    rb"[\s\x00]*(?:%[^\r\n]*(?=[\r\n])[\s\x00]*)*"
    rb"(?:(?P<f>[-+0-9][0-9]*\.[0-9]*|\.[0-9]*)(?=[^0-9])"
    rb"|(?P<i>[-+0-9][0-9]*)(?=[^0-9.])"
    rb"|(?P<k>[A-Za-z][^" + _END + rb"]*)(?=[" + _END + rb"])"
    rb"|/(?P<l>[^" + _END + rb"]*)(?=[/%\[\]()<>{}\s])"
    rb"|(?P<c>[^%/\-+0-9.A-Za-z(<>\x00\s])"
    rb"|(?P<o><<)"
    rb"|(?P<x>>>)"
    rb"|<(?P<h>[0-9a-fA-F\s]*)(?=[^0-9a-fA-F\s])"
    rb"|(?P<g>>)(?=[^>])"
    rb"|(?P<s>\())"
).match

_MAIN = PSBaseParser._parse_main
_nexttoken = PSBaseParser.nexttoken
_nextobject = PSStackParser.nextobject
_KEYWORDS = psparser.PSKeywordTable.dict
_LITERALS = psparser.PSLiteralTable.dict
# Tokens pdfminer's object loop does more with than hand back: the arrays,
# dictionaries and procedures it builds, and the content parser's inline image.
_BUILDS = frozenset((
    KEYWORD_ARRAY_BEGIN, KEYWORD_ARRAY_END, KEYWORD_DICT_BEGIN, KEYWORD_DICT_END,
    KEYWORD_PROC_BEGIN, KEYWORD_PROC_END, PDFContentParser.KEYWORD_BI, PDFContentParser.KEYWORD_ID,
))
_OPERANDS = frozenset((int, float, bool, bytes, str, PSLiteral))

# The pdfminer code this path stands in for or leans on, by a fingerprint of its
# source in pdfminer.six 20260107 (the first 16 hex digits of its SHA-256).
_MIRRORS = {
    "PSBaseParser.nexttoken": "f4f77189817d9a9b",
    "PSBaseParser.fillbuf": "1cb3e9b57689caa7",
    "PSBaseParser.seek": "f3cc74d6a2ae348d",
    "PSBaseParser._parse_main": "dfd6276ae19f48ab",
    "PSBaseParser._parse_comment": "460eaebc9869df26",
    "PSBaseParser._parse_literal": "715bfe5ba8d8b59a",
    "PSBaseParser._parse_literal_hex": "e6a2442339983f1b",
    "PSBaseParser._parse_number": "bb8f12fcc28efbd9",
    "PSBaseParser._parse_float": "1140cc48fe24f185",
    "PSBaseParser._parse_keyword": "b108a00b027eb1ed",
    "PSBaseParser._parse_string": "3c7b11cad2428126",
    "PSBaseParser._parse_string_1": "b7aefbf7c40ca40b",
    "PSBaseParser._parse_wopen": "4e54c29eac739809",
    "PSBaseParser._parse_wclose": "b64831036764588f",
    "PSBaseParser._parse_hexstring": "8e0e93b94ac4a09c",
    "PSBaseParser._add_token": "112a9b4691432e13",
    "PSStackParser.nextobject": "bd5fd0f25c10edcb",
    "PSStackParser.push": "e5b01428f1411658",
    "PSStackParser.pop": "953df63a74b098e9",
    "PSStackParser.popall": "e220684e57e04adf",
    "PSStackParser.add_results": "16d1ee59542bd89c",
    "PSStackParser.start_type": "9c8b553dff09a3a4",
    "PSStackParser.end_type": "2d997d2ef178b4c9",
    "PSStackParser.do_keyword": "96404e5d2c6088e8",
    "PSStackParser.reset": "afe96c8416add882",
    "PDFContentParser.fillbuf": "0adbff04fe7c5b9f",
    "PDFContentParser.seek": "322f2cb3c4067f6c",
    "PDFContentParser.get_inline_data": "92ebb4a66413e3fe",
    "PDFContentParser.flush": "1cd91a6d685e1d9b",
    "PDFContentParser.do_keyword": "a4cc48665f0b384c",
    "PSSymbolTable.__init__": "54153cfcf5e1dbaf",
    "PSSymbolTable.intern": "be4b7b2bb5415502",
}
_OWNERS = {"PSBaseParser": PSBaseParser, "PSStackParser": PSStackParser, "PDFContentParser": PDFContentParser,
           "PSSymbolTable": psparser.PSSymbolTable}


def _same_pdfminer() -> bool:
    """Whether the pdfminer installed is the one this path mirrors, function for
    function. A function whose source cannot be read counts as changed."""
    for qualname, fingerprint in _MIRRORS.items():
        owner, name = qualname.split(".")
        try:
            source = inspect.getsource(_OWNERS[owner].__dict__[name])
        except (KeyError, OSError, TypeError):
            return False
        if hashlib.sha256(source.encode()).hexdigest()[:16] != fingerprint:
            return False
    return True


def _hex_byte(m: re.Match) -> bytes:
    return bytes((int(m.group(0), 16),))


def _string(buf: bytes, i: int):
    """The literal string whose ( is just before i, as pdfminer's _parse_string
    and _parse_string_1 read it, and the index after its closing ). None when
    its end, or the end of an escape in it, is not in this read, or an octal
    escape is past 255 (pdfminer's own read refuses it)."""
    n = len(buf)
    depth = 1
    parts = []
    while True:
        m = END_STRING.search(buf, i)
        if m is None:
            return None
        k = m.start()
        parts.append(buf[i:k])
        c = buf[k]
        if c == 0x5C:  # a backslash: the byte after it says what it is
            p = k + 1
            if p >= n:
                return None
            e = buf[p]
            if 0x30 <= e <= 0x37:  # up to three octal digits
                q = p + 1
                while q < n and q - p < 3 and 0x30 <= buf[q] <= 0x37:
                    q += 1
                code = int(buf[p:q], 8)
                if code > 255:
                    return None
                parts.append(bytes((code,)))
                i = q
            elif buf[p:p + 1] in ESC_STRING:
                parts.append(bytes((ESC_STRING[buf[p:p + 1]],)))
                i = p + 1
            elif e == 0x0D and p + 1 < n and buf[p + 1] == 0x0A:
                i = p + 2  # a line continuation over CR LF
            else:
                i = p + 1  # any other byte after a backslash is dropped
        elif c == 0x28:  # (
            depth += 1
            parts.append(b"(")
            i = k + 1
        else:  # )
            depth -= 1
            if depth:
                parts.append(b")")
                i = k + 1
            else:
                return b"".join(parts), k + 1


def nexttoken(self):
    """PSBaseParser.nexttoken, the common tokens read at once."""
    if self._tokens or self.eof or self._parse1.__func__ is not _MAIN or type(self) is not PDFContentParser:
        return _nexttoken(self)
    buf = self.buf
    i = self.charpos
    while True:
        m = _TOKEN(buf, i)
        if m is None:
            break
        kind = m.lastgroup
        if kind == "i":
            try:
                token = int(m.group("i"))
            except ValueError:  # a lone sign: pdfminer makes no token of it
                i = m.end()
                continue
            self.charpos = m.end()
            return (self.bufpos + m.start("i"), token)
        if kind == "k":
            word = m.group("k")
            if word == b"true":
                token = True
            elif word == b"false":
                token = False
            else:
                token = _KEYWORDS.get(word) or KWD(word)
            self.charpos = m.end()
            return (self.bufpos + m.start("k"), token)
        if kind == "f":
            try:
                token = float(m.group("f"))
            except ValueError:  # a sign or point with no digit
                i = m.end()
                continue
            self.charpos = m.end()
            return (self.bufpos + m.start("f"), token)
        if kind == "l":
            name = m.group("l")
            try:
                name = str(name, "utf-8")
            except Exception:  # noqa: BLE001 - pdfminer keeps the bytes
                pass
            self.charpos = m.end()
            return (self.bufpos + m.start("l") - 1, _LITERALS.get(name) or LIT(name))
        if kind == "c":
            char = m.group("c")
            self.charpos = m.end()
            return (self.bufpos + m.start("c"), _KEYWORDS.get(char) or KWD(char))
        if kind == "s":
            read = _string(buf, m.end())
            if read is None:
                break
            self.charpos = read[1]
            return (self.bufpos + m.start("s"), read[0])
        if kind == "h":
            self.charpos = m.end()
            return (self.bufpos + m.start("h") - 1, HEX_PAIR.sub(_hex_byte, SPC.sub(b"", m.group("h"))))
        if kind == "o":
            self.charpos = m.end()
            return (self.bufpos + m.start("o"), KEYWORD_DICT_BEGIN)
        if kind == "x":
            self.charpos = m.end()
            return (self.bufpos + m.start("x"), KEYWORD_DICT_END)
        i = m.end()  # g: a lone >
    # pdfminer reads on from where the common tokens stopped
    self.charpos = i
    return _nexttoken(self)


def nextobject(self):
    """PSStackParser.nextobject: an operand or operator read with nothing open
    is handed back as it comes, as pdfminer's loop would push, flush and hand
    it back; everything else is pdfminer's loop."""
    if self.results or self.context or self.curstack or type(self) is not PDFContentParser:
        return _nextobject(self)
    pos, token = self.nexttoken()
    kind = type(token)
    if kind is PSKeyword:
        if token not in _BUILDS:
            return (pos, token)
    elif kind in _OPERANDS:
        return (pos, token)
    self._tokens.insert(0, (pos, token))
    return _nextobject(self)


def install() -> bool:
    """Read content streams this way in this process. Not where pdfminer's
    parser loggers print debug, which this path does not write, and not over a
    pdfminer other than the one it mirrors."""
    if PDFContentParser.__dict__.get("nexttoken") is nexttoken:
        return True
    for name in ("pdfminer.psparser", "pdfminer.pdfinterp"):
        if logging.getLogger(name).isEnabledFor(logging.DEBUG):
            return False
    if not _same_pdfminer():
        return False
    PDFContentParser.nexttoken = nexttoken
    PDFContentParser.nextobject = nextobject
    return True
