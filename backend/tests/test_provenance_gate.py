"""Provenance gate: lexer, code-only marker, OpenTakeoff allowlist and post-relicense groups.

The marker word is assembled at runtime so this file never carries it literally.
"""
import importlib.util
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORD = "de" + "compiled"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"scripts/{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def guard():
    return _load("check_provenance")


@pytest.fixture(scope="module")
def builder():
    sys.path.insert(0, str(ROOT / "scripts"))
    return _load("provenance_opentakeoff")


def _repo(path):
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return path


def _source(prefix, count):
    return "\n".join(f"export const {prefix}Value{i} = compute{prefix}({i}, '{prefix}-{i}');"
                     for i in range(count)) + "\n"


# --- lexer -------------------------------------------------------------------

def test_quote_inside_regex_literal_does_not_open_a_string(guard):
    source = ('const esc = (v) => /[",\\n]/.test(v) ? 1 : 0;\nconst Next = Value; // tail\n'
              'const Label = "x";\n')
    assert guard.normalized_lines(source, ".js") == [
        'constesc=(v)=>/[",\\n]/.test(v)?1:0;', "constnext=value;", 'constlabel="x";',
    ]
    # The legacy lexer (kept only for the pinned corpus) shows the original bug:
    # the second line is swallowed into a "string" and keeps its case and comment.
    legacy = guard.normalized_lines(source, ".js", guard.LEGACY_NORMALIZATION)
    assert legacy[1] != "constnext=value;"


def test_division_and_regex_are_told_apart(guard):
    assert guard.normalized_lines("const Ratio = A / B / 2; // half", ".js") == ["constratio=a/b/2;"]
    assert guard.normalized_lines("if (Ok) return /'/g.test(S)\nconst Z = 1", ".js") == [
        "if(ok)return/'/g.test(s)", "constz=1",
    ]
    assert guard.normalized_lines("x = [1, 2].map(N => N / 2) / Total", ".js") == [
        "x=[1,2].map(n=>n/2)/total",
    ]


def test_plain_strings_end_at_the_line_but_templates_span_lines(guard):
    assert guard.normalized_lines('const S = "open\nconst Next = 1;', ".js")[1] == "constnext=1;"
    assert guard.normalized_lines("const T = `a\nKeep`;\nconst Next = 1;", ".js") == [
        "constt=`a", "Keep`;", "constnext=1;",
    ]


def test_located_windows_map_to_source_lines(guard):
    source = "// header\n" + _source("Map", 7)
    windows = guard.located_windows(source, ".js")
    assert [(first, last) for _, first, last in windows] == [(2, 7), (3, 8)]
    py = guard.located_windows('A = """x\ny"""\n' + "\n".join(f"B{i} = {i}" for i in range(6)), ".py")
    assert py[0][1:] == (1, 7)


# --- marker ------------------------------------------------------------------

def test_marker_word_fails_in_code_in_any_case_but_not_in_prose(guard, tmp_path):
    _repo(tmp_path)
    database = tmp_path / "hashes.json"
    database.write_text(json.dumps([["0" * 64]]))
    (tmp_path / "README.md").write_text(f"Never port {WORD.title()} code.\n")
    (tmp_path / "terms.txt").write_text(f"You may not use {WORD.upper()} copies.\n")
    (tmp_path / "ok.js").write_text("const recompiledAt = 1; // recompiled, not the marker\n")
    assert guard.check(tmp_path, database) == []
    for name, text in [("a.js", f"// {WORD.title()} from vendor\n"),
                       ("b.py", f"FLAG = '{WORD.upper()}'\n"),
                       ("c.tsx", f"/* {WORD} */\n")]:
        (tmp_path / name).write_text(text)
    failures = guard.check(tmp_path, database)
    assert sorted(f.split(":")[0] for f in failures) == ["a.js", "b.py", "c.tsx"]


# --- allowlist and AGPL groups ----------------------------------------------

def _corpus(guard, tmp_path, source):
    database = tmp_path / "hashes.json"
    hashes = sorted(guard.fingerprints(source, ".js", guard.LEGACY_NORMALIZATION))
    database.write_text(json.dumps([hashes]))
    return database, hashes


def test_fully_allowlisted_match_passes_and_is_reported(guard, tmp_path):
    _repo(tmp_path)
    source = _source("Owner", 14)  # 9 windows
    database, hashes = _corpus(guard, tmp_path, source)
    (tmp_path / "port.js").write_text(source)
    assert any("9 distinct" in f for f in guard.check(tmp_path, database))

    lists = guard.OpenTakeoffLists(allowed=hashes)
    failures, notes = guard.check_report(tmp_path, database, lists)
    assert failures == []
    assert notes == ["port.js: first-party OpenTakeoff (allowed): 9 matching windows, "
                     "all in the OpenTakeoff allowlist"]


def test_windows_outside_the_allowlist_still_count(guard, tmp_path):
    _repo(tmp_path)
    source = _source("Mixed", 14)
    database, hashes = _corpus(guard, tmp_path, source)
    (tmp_path / "port.js").write_text(source)
    ordered = [guard._hash(guard.normalized_lines(source, ".js", 1)[i:i + 6]) for i in range(9)]
    failures, _ = guard.check_report(tmp_path, database, guard.OpenTakeoffLists(allowed=ordered[:4]))
    assert failures == ["port.js: 5 distinct matching source windows"]
    failures, notes = guard.check_report(tmp_path, database, guard.OpenTakeoffLists(allowed=ordered[:5]))
    assert failures == [] and "4 outside the allowlist, below the threshold" in notes[0]


def test_post_relicense_third_party_groups_fail(guard, tmp_path):
    _repo(tmp_path)
    database = tmp_path / "hashes.json"
    database.write_text(json.dumps([["0" * 64]]))
    source = _source("Agpl", 12)
    (tmp_path / "copy.js").write_text(source)
    lists = guard.OpenTakeoffLists(agpl_groups=[sorted(guard.fingerprints(source, ".js"))])
    assert guard.check(tmp_path, database, lists) == [
        "copy.js: 7 windows match post-relicense third-party OpenTakeoff code (AGPL-3.0) — no entry in "
        "THIRD-PARTY-NOTICES.md"]


def _notices(root, rows):
    head = "# Notices\n\n" + "<!-- provenance: opentakeoff-agpl -->\n| Premium file | OpenTakeoff source | Author | Commit | Licence |\n|---|---|---|---|---|\n"
    (root / "THIRD-PARTY-NOTICES.md").write_text(head + "".join(f"| `{p}` | `{s}` | {a} | `{c}` | {lic} |\n" for p, s, a, c, lic in rows)
                                              + "\n## Next section\n| `other.js` | x | y | z | AGPL-3.0-only |\n")


def test_a_credited_agpl_contribution_is_recorded_and_passes(guard, tmp_path):
    _repo(tmp_path)
    database = tmp_path / "hashes.json"
    database.write_text(json.dumps([["0" * 64]]))
    source = _source("Agpl", 12)
    (tmp_path / "copy.js").write_text(source)
    group = sorted(guard.fingerprints(source, ".js"))
    # two outside commits; only the first holds lines of the windows the copy matches
    src = {"path": "web/copy.js", "commits": [{"sha": "a" * 40, "author": "Pat Outside"}, {"sha": "b" * 40, "author": "Other"}],
           "window_commits": [[0] for _ in group]}
    lists = guard.OpenTakeoffLists(agpl_groups=[group], agpl_sources=[src])
    _notices(tmp_path, [("copy.js", "web/copy.js", "Pat Outside", "a" * 40, "AGPL-3.0-only")])
    records = []
    failures, notes = guard.check_report(tmp_path, database, lists, records)
    assert failures == []
    assert notes == ["copy.js: recorded AGPL contribution (7 windows; Pat Outside), credited in THIRD-PARTY-NOTICES.md"]
    assert records[0]["path"] == "copy.js" and records[0]["sources"][0]["path"] == "web/copy.js"
    assert [c["author"] for c in records[0]["sources"][0]["commits"]] == ["Pat Outside"]
    assert records[0]["notice"]["licence"] == "AGPL-3.0-only"


def test_an_agpl_contribution_under_an_incompatible_licence_fails(guard, tmp_path):
    _repo(tmp_path)
    database = tmp_path / "hashes.json"
    database.write_text(json.dumps([["0" * 64]]))
    source = _source("Agpl", 12)
    (tmp_path / "copy.js").write_text(source)
    lists = guard.OpenTakeoffLists(agpl_groups=[sorted(guard.fingerprints(source, ".js"))])
    _notices(tmp_path, [("copy.js", "web/copy.js", "Pat Outside", "a" * 40, "LicenseRef-Proprietary")])
    failures, _ = guard.check_report(tmp_path, database, lists)
    assert failures == ["copy.js: 7 windows match post-relicense third-party OpenTakeoff code (AGPL-3.0) — its "
                        "THIRD-PARTY-NOTICES.md licence 'LicenseRef-Proprietary' is not AGPL-3.0-compatible"]
    # a row under another heading is not an entry
    (tmp_path / "copy.js").rename(tmp_path / "other.js")
    failures, _ = guard.check_report(tmp_path, database, lists)
    assert failures and "no entry" in failures[0]


def test_the_committed_notices_credit_every_recorded_contribution(guard):
    rows = guard.load_notices(ROOT)
    report = json.loads((ROOT / "docs/licenses/opentakeoff-agpl-contributions.json").read_text())
    for c in report["contributions"]:
        assert c["path"] in rows and rows[c["path"]]["licence"] in guard.AGPL_COMPATIBLE
        for src in c["sources"]:
            for commit in src["commits"]:
                assert commit["sha"] in rows[c["path"]]["commit"] and commit["author"] in rows[c["path"]]["author"]


def test_opentakeoff_database_is_validated(guard, tmp_path):
    path = tmp_path / "ot.json"
    path.write_text(json.dumps({"format": 1, "allowed_apache": ["nothex"], "allowed_first_party": [],
                                "agpl": {"normalization": 2, "groups": []}}))
    with pytest.raises(ValueError):
        guard.load_opentakeoff(path)
    path.write_text(json.dumps({"format": 1, "allowed_apache": [], "allowed_first_party": [],
                                "agpl": {"normalization": 2, "groups": [["0" * 64]], "sources": []}}))
    assert guard.load_opentakeoff(path).source(0) == {"path": "", "commits": []}   # a pre-attribution database
    path.write_text(json.dumps({"format": 1, "allowed_apache": [], "allowed_first_party": [],
                                "agpl": {"normalization": 2, "groups": [["0" * 64]], "sources": [{"path": "x"}, {"path": "y"}]}}))
    with pytest.raises(ValueError):
        guard.load_opentakeoff(path)


def test_committed_databases_load(guard):
    version, lookup = guard.load_corpus(ROOT / "scripts/provenance_fingerprints.json")
    assert version == guard.LEGACY_NORMALIZATION and lookup
    lists = guard.load_opentakeoff(ROOT / guard.OPENTAKEOFF_DATABASE)
    assert lists.allowed and lists.allowed <= set(lookup)


# --- builder against a synthetic OpenTakeoff history ------------------------

def _commit(repo, author, files, message, trailer=""):
    for name, text in files.items():
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    env = {**os.environ, "GIT_AUTHOR_NAME": "A", "GIT_AUTHOR_EMAIL": author,
           "GIT_COMMITTER_NAME": "C", "GIT_COMMITTER_EMAIL": "ci@example.test"}
    body = message + (f"\n\nCo-authored-by: X <{trailer}>" if trailer else "")
    subprocess.run(["git", "commit", "-q", "-m", body], cwd=repo, check=True, env=env)
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True,
                          capture_output=True, text=True).stdout.strip()


def test_builder_allows_apache_and_owner_code_but_not_later_outside_code(guard, builder, tmp_path,
                                                                         monkeypatch):
    identities = tmp_path / "ids.json"
    identities.write_text(json.dumps({"first_party_domains": ["owner.test"],
                                      "first_party_email_sha256": [],
                                      "assistant_coauthor_emails": ["bot@assistant.test"]}))
    ids = builder.Identities(identities)
    ot = _repo(tmp_path / "ot")
    apache = _source("Early", 12)
    tag = _commit(ot, "early@outside.test", {"web/early.js": apache}, "outside, Apache era")
    subprocess.run(["git", "tag", "apache-2.0-final"], cwd=ot, check=True)
    monkeypatch.setattr(builder, "APACHE_FINAL", tag)
    owner = _source("Owner", 12)
    _commit(ot, "dev@owner.test", {"web/owner.js": owner}, "owner, after", trailer="bot@assistant.test")
    late = _source("Late", 12)
    _commit(ot, "late@outside.test", {"web/late.js": late}, "outside, after")
    tail = _source("Tail", 12)
    _commit(ot, "dev@owner.test", {"web/late.js": late + tail}, "owner edits outside file")
    paired = _source("Pair", 12)
    _commit(ot, "dev@owner.test", {"web/pair.js": paired}, "owner + outside", trailer="x@outside.test")

    sources = []
    allowed, groups = builder.post_flip_windows(ot, builder.verify_clone(ot), ids, sources)
    by_path = {x["path"]: x for x in sources}
    assert set(by_path) == {"web/late.js", "web/pair.js"} and len(sources) == len(groups)
    assert [c["author"] for c in by_path["web/late.js"]["commits"]] == ["A"]          # the outside author, by name (never the email)
    assert len(by_path["web/late.js"]["window_commits"]) == len(groups[sorted(by_path).index("web/late.js")])
    owner_windows = guard.fingerprints(owner, ".js")
    assert owner_windows <= allowed
    assert guard.fingerprints(tail, ".js") <= allowed  # owner-only windows in an outside file
    assert not (guard.fingerprints(late, ".js") & allowed)
    assert not (guard.fingerprints(paired, ".js") & allowed)
    flat = set().union(*map(set, groups))
    assert guard.fingerprints(late, ".js") <= flat and guard.fingerprints(paired, ".js") <= flat
    assert not (owner_windows & flat)

    corpus = set(guard.fingerprints(apache, ".js", 1)) | guard.fingerprints(owner, ".js", 1)
    assert builder.apache_windows(ot, corpus) == guard.fingerprints(apache, ".js", 1)

    premium = _repo(tmp_path / "premium")
    database = premium / "corpus.json"
    database.write_text(json.dumps([sorted(corpus)]))
    lists = guard.OpenTakeoffLists(builder.apache_windows(ot, corpus) | allowed, 2, groups)
    (premium / "a.js").write_text(apache)
    (premium / "b.js").write_text(owner)
    failures, notes = guard.check_report(premium, database, lists)
    assert failures == [] and [n.split(":")[0] for n in notes] == ["a.js", "b.js"]
    (premium / "c.js").write_text(late)
    (premium / "d.js").write_text(paired)
    failures, _ = guard.check_report(premium, database, lists)
    assert [f.split(":")[0] for f in failures] == ["c.js", "d.js"]
    assert all("post-relicense third-party" in f for f in failures)


def test_builder_refuses_a_moved_tag(builder, tmp_path, monkeypatch):
    ot = _repo(tmp_path / "ot")
    _commit(ot, "a@outside.test", {"x.js": "1\n"}, "one")
    subprocess.run(["git", "tag", "apache-2.0-final"], cwd=ot, check=True)
    monkeypatch.setattr(builder, "APACHE_FINAL", "0" * 40)
    with pytest.raises(ValueError):
        builder.verify_clone(ot)


def test_founders_count_as_first_party_by_name_or_github_login_without_their_address(builder, tmp_path):
    identities = tmp_path / "ids.json"
    identities.write_text(json.dumps({"first_party_domains": ["owner.test"], "first_party_email_sha256": [],
                                      "assistant_coauthor_emails": ["bot@assistant.test"],
                                      # kept hashed: no founder's name or account in the tree
                                      "first_party_author_name_sha256": [hashlib.sha256(b"founder one").hexdigest()],
                                      "first_party_github_login_sha256": [hashlib.sha256(b"founder2").hexdigest()]}))
    ids = builder.Identities(identities)
    assert ids.first_party_commit("me@personal.test", [], "Founder One")
    assert ids.first_party_commit("12345+founder2@users.noreply.github.com", ["bot@assistant.test"], "whoever")
    assert ids.first_party_commit("x@owner.test", ["me@personal.test"], "A", ["founder one"])
    # an outside co-author still makes the commit shared, whoever the author is
    assert not ids.first_party_commit("me@personal.test", ["pat@outside.test"], "Founder One", ["Pat Outside"])
    assert not ids.first_party_commit("me@personal.test", [], "Someone Else")
    assert not ids.first_party_commit("12345+founder3@users.noreply.github.com", [], "")
