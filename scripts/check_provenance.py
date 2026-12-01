#!/usr/bin/env python3
"""Reject prohibited provenance markers and matching source windows.

Diagnostics contain paths and counts only, never source contents. The same
normalizer is imported by the offline fingerprint builders.

Two kinds of upstream windows are checked:

* the tagged master-plan corpus (``scripts/provenance_fingerprints.json``);
* OpenTakeoff code contributed by outside contributors after the
  ``apache-2.0-final`` relicensing (AGPL-3.0), from
  ``scripts/provenance_opentakeoff.json`` or, with ``--opentakeoff``, live from
  a clone of the public repository.

Premium is AGPL-3.0 (owner, 2026-11-20), so post-relicense outside contributions
may ship with attribution. A file matching one is RECORDED (``--report``: the
Premium path, the OpenTakeoff path, each outside commit and its author) and
passes when THIRD-PARTY-NOTICES.md lists it in the table under
``<!-- provenance: opentakeoff-agpl -->`` with an AGPL-compatible licence. It
fails when it has no row there, or its row names a licence AGPL-3.0 cannot
take in.

The master-plan corpus contains copies of public OpenTakeoff code. Windows that
are first-party or Apache-2.0 OpenTakeoff code (everything up to
``apache-2.0-final``, plus later commits by Kentucky AI identities) are on an
allowlist: a file whose matching windows are all allowlisted is reported as
first-party OpenTakeoff and passes. Every other matching window still counts
toward the failure threshold.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import subprocess
import sys
import tokenize
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Markers that fail in any tracked file (docs included), matched exactly.
MARKERS = (b"PORT-PT", b"PORT-TT", b"PORT-PH", b"ProTakeoff", b"TradeTek",
           b"Purple Hammer", b"recovered index-")
# Fails in code only, in any letter case, as a whole word. Prose (docs, README,
# legal terms) may describe the rule without tripping it.
CODE_MARKER = re.compile(rb"(?i)(?<![a-z0-9_])decompiled(?![a-z0-9_])")
EXEMPT = {"docs/MASTER_PLAN_ENGINE_PORT_PLAN.md", "scripts/check_provenance.py"}
# Inputs of the master-plan corpus builder (unchanged: the corpus is pinned).
SOURCE_SUFFIXES = {".ts", ".tsx", ".js", ".mjs", ".mts", ".py"}
CODE_SUFFIXES = SOURCE_SUFFIXES | {".jsx", ".cjs", ".cts"}
SOURCE_TAGS = re.compile(
    rb"PORT-(PT|TT|PH)|adapted from ProTakeoff|TradeTek|Purple Hammer|recovered index-"
)
WINDOW_SIZE = 6
MATCH_LIMIT = 5
OPENTAKEOFF_DATABASE = "scripts/provenance_opentakeoff.json"
NOTICES = "THIRD-PARTY-NOTICES.md"
NOTICE_MARKER = "<!-- provenance: opentakeoff-agpl -->"
# Licences AGPL-3.0 code may take in (inbound-compatible), as SPDX ids
AGPL_COMPATIBLE = frozenset({
    "AGPL-3.0-only", "AGPL-3.0-or-later", "GPL-3.0-only", "GPL-3.0-or-later", "LGPL-3.0-only",
    "LGPL-3.0-or-later", "LGPL-2.1-or-later", "Apache-2.0", "MIT", "BSD-2-Clause", "BSD-3-Clause", "ISC",
    "0BSD", "Zlib", "CC0-1.0", "Unlicense",
})

# Normalization versions. A fingerprint database records the version it was
# built with; candidates are hashed with the same version.
#   1: the original lexer. A quote inside a regex literal (/[",\n]/) was read as
#      a string opening that could run across lines, inverting what follows.
#      The pinned master-plan corpus was built with it, so it stays available.
#   2: regex literals are lexed as literals, and '...' / "..." strings end at
#      the line end (only template literals span lines). Default for new builds.
LEGACY_NORMALIZATION = 1
NORMALIZATION = 2

# Strings are recognized before comments, so URLs and comment-like literals survive.
LEXEME = re.compile(
    r'''(?P<string>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)|'''
    r'''(?P<comment>/\*[\s\S]*?\*/|//[^\n]*)|'''
    r'''(?P<name>[A-Za-z_$][\w$]*)|(?P<space>[^\S\n]+)|(?P<other>.)''',
    re.MULTILINE,
)

_JS_TOKEN = re.compile(
    r'''(?P<comment>/\*[\s\S]*?\*/|//[^\n]*)'''
    r'''|(?P<template>`(?:\\[\s\S]|[^`\\])*`)'''
    r'''|(?P<string>"(?:\\[\s\S]|[^"\\\n])*"|'(?:\\[\s\S]|[^'\\\n])*')'''
    r'''|(?P<name>[A-Za-z_$][\w$]*)'''
    r'''|(?P<number>\.?\d[\w.]*)'''
    r'''|(?P<space>[^\S\n]+)'''
    r'''|(?P<other>[\s\S])'''
)
# A regex literal never spans lines; a class may contain an unescaped "/".
_JS_REGEX = re.compile(r'/(?![*/])(?:\\[^\n]|\[(?:\\[^\n]|[^\]\\\n])*\]|[^/\\\n\[])+/[A-Za-z]*')
# After these words an expression starts, so "/" opens a regex literal.
_EXPRESSION_KEYWORDS = frozenset({
    "return", "typeof", "instanceof", "in", "of", "new", "delete", "void",
    "throw", "case", "do", "else", "yield", "await",
})


def _js_lexemes_v1(source: str):
    position = 0
    for match in LEXEME.finditer(source):
        if match.start() > position:  # newlines: no alternative matches them
            yield "other", position, source[position:match.start()]
        yield match.lastgroup, match.start(), match.group()
        position = match.end()
    if position < len(source):
        yield "other", position, source[position:]


def _js_lexemes_v2(source: str):
    position, length = 0, len(source)
    previous = None  # (kind, text) of the last significant token
    while position < length:
        if source[position] == "/" and _regex_allowed(previous):
            match = _JS_REGEX.match(source, position)
            if match:
                yield "regex", position, match.group()
                previous = ("regex", match.group())
                position = match.end()
                continue
        match = _JS_TOKEN.match(source, position)
        kind, text = match.lastgroup, match.group()
        yield kind, position, text
        if kind not in {"comment", "space"} and not (kind == "other" and text.isspace()):
            previous = (kind, text)
        position = match.end()


def _regex_allowed(previous) -> bool:
    if previous is None:
        return True
    kind, text = previous
    if kind == "name":
        return text in _EXPRESSION_KEYWORDS
    if kind == "other":
        return text not in ")]}"
    return False  # after a number, string, template or regex: division


def _js_lines(source: str, version: int) -> list[tuple[str, int, int]]:
    lexemes = _js_lexemes_v1 if version == LEGACY_NORMALIZATION else _js_lexemes_v2
    pieces = []
    for kind, _, text in lexemes(source):
        if kind == "comment":
            pieces.append("\n" * text.count("\n"))
        elif kind == "space":
            continue
        elif kind == "name":
            pieces.append(text.lower())
        else:
            pieces.append(text)
    result, raw_line = [], 1
    for line in "".join(pieces).splitlines(keepends=True):
        breaks = line.count("\n")
        compact = re.sub(r"\s+", "", line)
        if compact:
            result.append((compact, raw_line, raw_line + max(breaks - 1, 0)))
        raw_line += breaks
    return result


def _python_lines(source: str) -> list[tuple[str, int, int]]:
    lines: dict[int, list[str]] = defaultdict(list)
    last: dict[int, int] = {}
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type in {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE,
                              tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER}:
                continue
            value = token.string.lower() if token.type == tokenize.NAME else token.string
            lines[token.start[0]].append(re.sub(r"\s+", "", value))
            last[token.start[0]] = max(last.get(token.start[0], 0), token.end[0])
    except (tokenize.TokenError, IndentationError, SyntaxError):
        # Fail closed; do not print an exception that can include a source line.
        raise ValueError("source tokenization failed") from None
    result = []
    for number in sorted(lines):
        text = "".join(lines[number])
        if text:
            result.append((text, number, last[number]))
    return result


def located_lines(source: str, suffix: str,
                  version: int = NORMALIZATION) -> list[tuple[str, int, int]]:
    """Normalized lines with the first and last 1-based source line each covers."""
    if version not in {LEGACY_NORMALIZATION, NORMALIZATION}:
        raise ValueError("unknown normalization")
    if suffix == ".py":
        return _python_lines(source)
    return _js_lines(source, version)


def normalized_lines(source: str, suffix: str, version: int = NORMALIZATION) -> list[str]:
    """Strip whitespace/comments and lowercase identifiers; retain token order."""
    return [text for text, _, _ in located_lines(source, suffix, version)]


def _hash(lines: list[str]) -> str:
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def located_windows(source: str, suffix: str,
                    version: int = NORMALIZATION) -> list[tuple[str, int, int]]:
    """(hash, first source line, last source line) for every window."""
    lines = located_lines(source, suffix, version)
    return [(_hash([text for text, _, _ in lines[i:i + WINDOW_SIZE]]),
             lines[i][1], lines[i + WINDOW_SIZE - 1][2])
            for i in range(len(lines) - WINDOW_SIZE + 1)]


def fingerprints(source: str, suffix: str, version: int = NORMALIZATION) -> set[str]:
    lines = normalized_lines(source, suffix, version)
    return {_hash(lines[i:i + WINDOW_SIZE]) for i in range(len(lines) - WINDOW_SIZE + 1)}


def repository_files(root: Path) -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=root, check=True, capture_output=True,
    )
    return sorted({root / name.decode("utf-8") for name in result.stdout.split(b"\0") if name})


def _valid_hash(value) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _groups(groups, allow_empty: bool = False) -> list[list[str]]:
    if not isinstance(groups, list) or (not groups and not allow_empty):
        raise ValueError("missing fingerprint groups")
    for group in groups:
        if not isinstance(group, list) or not group or len(group) != len(set(group)):
            raise ValueError("invalid fingerprint group")
        if not all(map(_valid_hash, group)):
            raise ValueError("invalid fingerprint")
    return groups


def _lookup(groups: list[list[str]]) -> dict[str, set[int]]:
    lookup: dict[str, set[int]] = defaultdict(set)
    for index, group in enumerate(groups):
        for value in group:
            lookup[value].add(index)
    return lookup


def load_corpus(path: Path) -> tuple[int, dict[str, set[int]]]:
    """A bare JSON list is a version-1 corpus; newer builds record their version."""
    data = json.loads(path.read_text())
    if isinstance(data, dict):
        version = data.get("normalization")
        if version not in {LEGACY_NORMALIZATION, NORMALIZATION}:
            raise ValueError("unknown normalization")
        return version, _lookup(_groups(data.get("groups")))
    return LEGACY_NORMALIZATION, _lookup(_groups(data))


def load_fingerprints(path: Path) -> dict[str, set[int]]:
    return load_corpus(path)[1]


class OpenTakeoffLists:
    """First-party/Apache allowlist and post-relicense third-party groups."""

    def __init__(self, allowed=(), agpl_version: int = NORMALIZATION, agpl_groups=(), agpl_sources=()):
        self.allowed: set[str] = set(allowed)
        self.agpl_version = agpl_version
        self.agpl_groups: list[list[str]] = list(agpl_groups)
        # per group, in group order: {"path": OpenTakeoff path, "commits": [{"sha", "author"}]} (may be empty for a
        # database built before attribution was recorded)
        self.agpl_sources: list[dict] = list(agpl_sources)

    def source(self, index: int) -> dict:
        return self.agpl_sources[index] if index < len(self.agpl_sources) else {"path": "", "commits": []}


def load_opentakeoff(path: Path) -> OpenTakeoffLists:
    data = json.loads(path.read_text())
    if not isinstance(data, dict) or data.get("format") != 1:
        raise ValueError("invalid OpenTakeoff provenance database")
    allowed = set()
    for key in ("allowed_apache", "allowed_first_party"):
        values = data.get(key)
        if not isinstance(values, list) or not all(map(_valid_hash, values)):
            raise ValueError("invalid OpenTakeoff allowlist")
        allowed.update(values)
    agpl = data.get("agpl")
    if not isinstance(agpl, dict) or agpl.get("normalization") not in {LEGACY_NORMALIZATION, NORMALIZATION}:
        raise ValueError("invalid OpenTakeoff AGPL groups")
    groups = _groups(agpl.get("groups"), allow_empty=True)
    sources = agpl.get("sources") or []
    if not isinstance(sources, list) or (sources and len(sources) != len(groups)) or not all(
            isinstance(x, dict) and isinstance(x.get("path"), str) and isinstance(x.get("commits"), list)
            for x in sources):
        raise ValueError("invalid OpenTakeoff AGPL sources")
    return OpenTakeoffLists(allowed, agpl["normalization"], groups, sources)


def _matched_source(src: dict, group: list[str], matched: set[str]) -> dict:
    """The group's source narrowed to the outside commits whose lines are in the matched windows (all of the
    group's commits when the database predates per-window attribution). ``window_commits`` is aligned with the
    group's sorted windows."""
    per = src.get("window_commits")
    commits = src.get("commits", [])
    if isinstance(per, list) and len(per) == len(group):
        keep = sorted({i for d, idx in zip(group, per) if d in matched for i in idx})
        commits = [commits[i] for i in keep if i < len(commits)]
    return {"path": src.get("path", ""), "commits": commits}


def load_notices(root: Path) -> dict[str, dict]:
    """The attribution table in THIRD-PARTY-NOTICES.md: Premium path → {source, author, commit, licence}.
    Rows follow NOTICE_MARKER up to the next heading: | `premium path` | `opentakeoff path` | author | commit | licence |"""
    path = root / NOTICES
    try:
        text = path.read_text()
    except OSError:
        return {}
    if NOTICE_MARKER not in text:
        return {}
    rows: dict[str, dict] = {}
    for line in text.split(NOTICE_MARKER, 1)[1].splitlines():
        if line.startswith("#"):
            break
        cells = [c.replace("`", "").strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 5 or not cells[0] or set(cells[0]) <= {"-", ":"} or cells[0].lower() == "premium file":
            continue
        rows[cells[0]] = {"source": cells[1], "author": cells[2], "commit": cells[3], "licence": cells[4]}
    return rows


def check_report(root: Path, database: Path, opentakeoff: OpenTakeoffLists | None = None,
                 records: list[dict] | None = None) -> tuple[list[str], list[str]]:
    """Return (failures, notes). Notes name files that pass as first-party OpenTakeoff or as recorded AGPL
    contributions; ``records`` (when given) receives one entry per file matching post-relicense outside code."""
    corpus_version, lookup = load_corpus(database)
    lists = opentakeoff or OpenTakeoffLists()
    agpl_lookup = _lookup(lists.agpl_groups)
    notices = load_notices(root) if agpl_lookup else {}
    failures, notes = [], []
    for path in repository_files(root):
        relative = path.relative_to(root).as_posix()
        if not path.exists():  # a tracked deletion in the working tree
            continue
        if path.is_symlink():
            failures.append(f"{relative}: symlink cannot be audited")
            continue
        if relative in EXEMPT:
            continue
        data = path.read_bytes()
        if any(marker in data for marker in MARKERS) or (
                path.suffix in CODE_SUFFIXES and CODE_MARKER.search(data)):
            failures.append(f"{relative}: prohibited provenance marker")
        try:
            source = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        try:
            windows = {corpus_version: fingerprints(source, path.suffix, corpus_version)}
            if agpl_lookup and lists.agpl_version not in windows:
                windows[lists.agpl_version] = fingerprints(source, path.suffix, lists.agpl_version)
        except ValueError:
            failures.append(f"{relative}: source tokenization failed")
            continue
        counted: Counter[int] = Counter()
        matched: Counter[int] = Counter()
        for fingerprint in windows[corpus_version]:
            groups = lookup.get(fingerprint, ())
            matched.update(groups)
            if fingerprint not in lists.allowed:
                counted.update(groups)
        largest = max(counted.values(), default=0)
        if largest >= MATCH_LIMIT:
            failures.append(f"{relative}: {largest} distinct matching source windows")
        elif max(matched.values(), default=0) >= MATCH_LIMIT:
            total = sum(1 for f in windows[corpus_version] if f in lookup)
            outside = sum(1 for f in windows[corpus_version] if f in lookup and f not in lists.allowed)
            detail = ("all in the OpenTakeoff allowlist" if not outside else
                      f"{outside} outside the allowlist, below the threshold")
            notes.append(f"{relative}: first-party OpenTakeoff (allowed): "
                         f"{total} matching windows, {detail}")
        if agpl_lookup:
            agpl: Counter[int] = Counter()
            seen_in: dict[int, set[str]] = defaultdict(set)
            for fingerprint in windows[lists.agpl_version]:
                for g in agpl_lookup.get(fingerprint, ()):
                    agpl[g] += 1
                    seen_in[g].add(fingerprint)
            hit = sorted(((n, g) for g, n in agpl.items() if n >= MATCH_LIMIT), reverse=True)
            if hit:
                largest = hit[0][0]
                srcs = [_matched_source(lists.source(g), lists.agpl_groups[g], seen_in[g]) for _, g in hit]
                row = notices.get(relative)
                record = {"path": relative, "windows": largest,
                          "sources": [{"path": x.get("path", ""), "windows": n, "commits": x.get("commits", [])}
                                      for (n, _), x in zip(hit, srcs)],
                          "notice": row}
                if records is not None:
                    records.append(record)
                what = f"{largest} windows match post-relicense third-party OpenTakeoff code (AGPL-3.0)"
                if row is None:
                    failures.append(f"{relative}: {what} — no entry in {NOTICES}")
                elif row["licence"] not in AGPL_COMPATIBLE:
                    failures.append(f"{relative}: {what} — its {NOTICES} licence {row['licence']!r} is not "
                                    "AGPL-3.0-compatible")
                else:
                    who = sorted({c.get("author") for x in srcs for c in x.get("commits", []) if c.get("author")})
                    notes.append(f"{relative}: recorded AGPL contribution ({largest} windows"
                                 f"{'; ' + ', '.join(who) if who else ''}), credited in {NOTICES}")
    return failures, notes


def check(root: Path, database: Path, opentakeoff: OpenTakeoffLists | None = None) -> list[str]:
    return check_report(root, database, opentakeoff)[0]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--fingerprints", type=Path)
    parser.add_argument("--opentakeoff-database", type=Path,
                        help=f"default: <root>/{OPENTAKEOFF_DATABASE}")
    parser.add_argument("--report", type=Path,
                        help="write the post-relicense OpenTakeoff contributions found (JSON) to this path")
    parser.add_argument("--opentakeoff", type=Path, metavar="CLONE",
                        help="recompute post-relicense OpenTakeoff windows live from a full clone")
    args = parser.parse_args()
    root = args.root.resolve()
    database = args.fingerprints or root / "scripts/provenance_fingerprints.json"
    ot_database = args.opentakeoff_database or root / OPENTAKEOFF_DATABASE
    try:
        lists = load_opentakeoff(ot_database)
        if args.opentakeoff:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import provenance_opentakeoff
            lists = provenance_opentakeoff.live_lists(args.opentakeoff.resolve(), ot_database,
                                                      database)
            print("provenance: post-relicense OpenTakeoff windows recomputed from the clone")
        records: list[dict] = []
        failures, notes = check_report(root, database, lists, records)
        if args.report:
            args.report.write_text(json.dumps({
                "generated_by": "scripts/check_provenance.py",
                "opentakeoff": "live clone" if args.opentakeoff else str(ot_database.relative_to(root))
                if ot_database.is_relative_to(root) else str(ot_database),
                "contributions": records}, indent=1) + "\n")
    except (OSError, ValueError, subprocess.SubprocessError):
        print("provenance: audit inputs unavailable or invalid", file=sys.stderr)
        return 1
    for note in notes:
        print(f"provenance: {note}")
    for failure in failures:
        print(f"provenance: {failure}", file=sys.stderr)
    if failures:
        print(f"provenance: FAILED ({len(failures)} files)", file=sys.stderr)
        return 1
    print("provenance: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
