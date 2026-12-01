#!/usr/bin/env python3
"""Build the OpenTakeoff side of the provenance gate from a clone of Kentucky-ai/opentakeoff.

OpenTakeoff was Apache-2.0 through tag ``apache-2.0-final`` (pinned below) and is
AGPL-3.0-only after it. Kentucky AI holds the copyright in its own OpenTakeoff
code, so that code may ship in Premium; outside contributions made under
Apache-2.0 may ship with attribution; outside contributions made after the
relicensing are AGPL-3.0 and, Premium being AGPL-3.0 too, may ship credited in
THIRD-PARTY-NOTICES.md (check_provenance.py).

Output (``scripts/provenance_opentakeoff.json``), hashes plus public attribution (no source content):

* ``allowed_apache``: windows of every code blob reachable from the tag (any
  author), restricted to windows that also occur in the master-plan corpus;
* ``allowed_first_party``: windows of post-relicense blobs whose every source
  line ``git blame`` attributes to a pre-relicense commit or to a commit by a
  Kentucky AI identity (``scripts/provenance_identities.json``), restricted to
  the corpus the same way;
* ``agpl``: per-file groups of post-relicense windows that contain at least one
  line by anyone else, and per group its OpenTakeoff path and the outside commits
  (sha, author name) behind each window. Five matching windows make a file an AGPL
  contribution, which passes only when THIRD-PARTY-NOTICES.md credits it.

Windows are hashed with both normalizations so that an allowlist entry matches
whichever version the corpus was built with. The allowlist is intersected with
the corpus, so rebuild this file whenever the corpus is rebuilt (a stale
allowlist can only cause failures, never hide a match). CI recomputes the
post-relicense part live from a fresh clone (``check_provenance.py
--opentakeoff``), so contributions after the committed snapshot are caught.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_provenance import (  # noqa: E402
    CODE_SUFFIXES, LEGACY_NORMALIZATION, NORMALIZATION, OPENTAKEOFF_DATABASE, ROOT,
    OpenTakeoffLists, fingerprints, load_corpus, located_windows,
)

APACHE_FINAL_TAG = "apache-2.0-final"
APACHE_FINAL = "84c7f48e458f6cd74f694e3a970dd011c73a8f2e"
IDENTITIES = ROOT / "scripts/provenance_identities.json"
VERSIONS = (LEGACY_NORMALIZATION, NORMALIZATION)


class Identities:
    """Kentucky AI author identities, from the reviewed config (emails are hashed)."""

    def __init__(self, path: Path = IDENTITIES):
        data = json.loads(path.read_text())
        self.digest = hashlib.sha256(path.read_bytes()).hexdigest()
        self.domains = {d.lower() for d in data["first_party_domains"]}
        self.email_hashes = {h.lower() for h in data["first_party_email_sha256"]}
        self.assistants = {e.lower() for e in data["assistant_coauthor_emails"]}
        # Kentucky AI people who commit from a personal address: matched by git author name or GitHub login
        # (users.noreply.github.com), so no personal address is kept in the tree (owner, 2026-11-20)
        # kept as SHA-256 of the lower-cased name / login (2026-12-01: no personal name or account in the public tree)
        self.names = {h.lower() for h in data.get("first_party_author_name_sha256", [])}
        self.logins = {h.lower() for h in data.get("first_party_github_login_sha256", [])}

    def first_party_email(self, email: str) -> bool:
        email = email.strip().lower()
        local, _, domain = email.rpartition("@")
        if domain == "users.noreply.github.com" and _h(local.rpartition("+")[2]) in self.logins:
            return True
        return (domain in self.domains
                or hashlib.sha256(email.encode()).hexdigest() in self.email_hashes)

    def first_party_person(self, email: str, name: str = "") -> bool:
        return self.first_party_email(email) or (bool(name.strip()) and _h(name) in self.names)

    def first_party_commit(self, author: str, coauthors: list[str], author_name: str = "",
                           coauthor_names: list[str] | None = None) -> bool:
        """The author is Kentucky AI and every co-author is too (or a coding assistant). ``coauthors`` are emails;
        ``coauthor_names`` (aligned) are the trailers' names."""
        names = list(coauthor_names or []) + [""] * (len(coauthors) - len(coauthor_names or []))
        return self.first_party_person(author, author_name) and all(
            self.first_party_person(c, n) or c.strip().lower() in self.assistants for c, n in zip(coauthors, names))


def _h(text: str) -> str:
    return hashlib.sha256(text.strip().lower().encode()).hexdigest()


def _git(clone: Path, *args: str, stdin: bytes | None = None) -> bytes:
    return subprocess.run(["git", *args], cwd=clone, input=stdin, check=True,
                          capture_output=True).stdout


def verify_clone(clone: Path) -> str:
    """Pinned tag present, HEAD descends from it, history complete. Returns HEAD."""
    if _git(clone, "rev-parse", "--is-shallow-repository").strip() != b"false":
        raise ValueError("OpenTakeoff clone must have full history")
    tag = _git(clone, "rev-parse", f"{APACHE_FINAL_TAG}^{{commit}}").decode().strip()
    if tag != APACHE_FINAL:
        raise ValueError("apache-2.0-final does not resolve to the pinned commit")
    head = _git(clone, "rev-parse", "HEAD^{commit}").decode().strip()
    _git(clone, "merge-base", "--is-ancestor", APACHE_FINAL, head)
    return head


def _blobs(clone: Path, shas: list[str]):
    """Yield (sha, bytes) for blobs via one cat-file process."""
    if not shas:
        return
    output = _git(clone, "cat-file", "--batch", stdin="".join(s + "\n" for s in shas).encode())
    position = 0
    for _ in shas:
        header_end = output.index(b"\n", position)
        sha, kind, size = output[position:header_end].decode().split()
        start = header_end + 1
        yield sha, output[start:start + int(size)]
        position = start + int(size) + 1


def _windows(data: bytes, suffix: str, located: bool = False):
    """Windows under each normalization; undecodable or untokenizable blobs yield none."""
    try:
        source = data.decode("utf-8")
    except UnicodeDecodeError:
        return {}
    result = {}
    for version in VERSIONS:
        try:
            result[version] = (located_windows(source, suffix, version) if located
                               else fingerprints(source, suffix, version))
        except ValueError:
            continue
    return result


def apache_windows(clone: Path, corpus: set[str]) -> set[str]:
    """Corpus windows that occur in any code blob reachable from apache-2.0-final."""
    shas, suffix_of = [], {}
    for line in _git(clone, "rev-list", "--objects", APACHE_FINAL).decode().splitlines():
        sha, _, path = line.partition(" ")
        suffix = Path(path).suffix
        if path and suffix in CODE_SUFFIXES and sha not in suffix_of:
            suffix_of[sha] = suffix
            shas.append(sha)
    found: set[str] = set()
    for sha, data in _blobs(clone, shas):
        for hashes in _windows(data, suffix_of[sha]).values():
            found.update(hashes & corpus)
    return found


def _post_flip_commits(clone: Path, head: str, identities: Identities,
                       names: dict[str, str] | None = None) -> tuple[list[str], set[str]]:
    """Post-relicense commits in order and the first-party ones; ``names`` (when given) collects each commit's
    author NAME for the attribution report (never the email)."""
    log = _git(clone, "log", "--reverse", "--format=%H%x00%ae%x00%(trailers:key=Co-authored-by,"
               "valueonly,separator=%x01)%x00%an%x00", f"{APACHE_FINAL}..{head}").decode()
    commits, first_party = [], set()
    for record in log.split("\0\n"):
        record = record.strip("\n")
        if not record:
            continue
        sha, author, trailers, name = (record.split("\0") + ["", "", ""])[:4]
        if names is not None:
            names[sha] = name
        parts = [t for t in trailers.split("\x01") if t.strip()]
        coauthors = [t.rpartition("<")[2].rstrip(">") for t in parts]
        coauthor_names = [t.rpartition("<")[0].strip() for t in parts]
        commits.append(sha)
        if identities.first_party_commit(author, coauthors, name, coauthor_names):
            first_party.add(sha)
    return commits, first_party


def _blame(clone: Path, commit: str, path: str) -> dict[int, str]:
    out = _git(clone, "blame", "--porcelain", "-w", "-M", "-C", commit, "--", path).decode(
        "utf-8", "replace")
    lines: dict[int, str] = {}
    for row in out.splitlines():
        parts = row.split(" ")
        if len(parts) >= 3 and len(parts[0]) == 40 and parts[1].isdigit() and parts[2].isdigit():
            lines[int(parts[2])] = parts[0]
    return lines


def post_flip_windows(clone: Path, head: str, identities: Identities,
                      sources: list[dict] | None = None) -> tuple[set[str], list[list[str]]]:
    """(first-party windows, per-file third-party AGPL groups) after the relicensing. ``sources`` (when given)
    receives one entry per group, in group order: the OpenTakeoff path and the outside commits (sha + author name)
    whose lines the group's windows hold — the attribution the provenance report and the notices need."""
    author_names: dict[str, str] = {}
    commits, first_party = _post_flip_commits(clone, head, identities, author_names)
    post_flip = set(commits)
    allowed: set[str] = set()
    agpl: dict[str, set[str]] = defaultdict(set)
    by: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))   # path → window → outside commits
    seen: set[tuple[str, str]] = set()
    for commit in commits:
        names = _git(clone, "diff-tree", "-r", "--no-commit-id", "--name-only", "-m",
                     "--first-parent", "--diff-filter=d", commit).decode().splitlines()
        for path in names:
            if Path(path).suffix not in CODE_SUFFIXES:
                continue
            blob = _git(clone, "rev-parse", f"{commit}:{path}").decode().strip()
            if (blob, path) in seen:
                continue
            seen.add((blob, path))
            data = next(_blobs(clone, [blob]))[1]
            authors = _blame(clone, commit, path)
            third = {n for n, sha in authors.items() if sha in post_flip and sha not in first_party}
            for version, windows in _windows(data, Path(path).suffix, located=True).items():
                for digest, first, last in windows:
                    if any(n in third for n in range(first, last + 1)):
                        if version == NORMALIZATION:
                            agpl[path].add(digest)
                            by[path][digest].update(authors[n] for n in range(first, last + 1) if n in third)
                    else:
                        allowed.add(digest)
    kept = [(path, group) for path, group in sorted(agpl.items()) if group]
    groups = [sorted(group) for _, group in kept]
    if sources is not None:
        order = {sha: i for i, sha in enumerate(commits)}
        for path, _ in kept:
            shas = sorted({sha for ws in by[path].values() for sha in ws}, key=order.get)
            index = {sha: i for i, sha in enumerate(shas)}
            sources.append({"path": path,
                            "commits": [{"sha": sha, "author": author_names.get(sha, "")} for sha in shas],
                            # the outside commits each window holds (indexes into commits), aligned with the
                            # group's sorted windows, so a report names only the matched ones
                            "window_commits": [sorted(index[x] for x in by[path][d]) for d in sorted(by[path])]})
    return allowed, groups


def _corpus_hashes(corpus_path: Path) -> set[str]:
    return set(load_corpus(corpus_path)[1])


def build(clone: Path, corpus_path: Path, output: Path, identities: Identities) -> dict:
    head = verify_clone(clone)
    corpus = _corpus_hashes(corpus_path)
    apache = apache_windows(clone, corpus)
    sources: list[dict] = []
    first_party, groups = post_flip_windows(clone, head, identities, sources)
    data = {
        "format": 1,
        "repository": "Kentucky-ai/opentakeoff",
        "apache_final": APACHE_FINAL,
        "built_from": head,
        "identities_sha256": identities.digest,
        "corpus_sha256": hashlib.sha256(corpus_path.read_bytes()).hexdigest(),
        "allowed_apache": sorted(apache),
        "allowed_first_party": sorted(first_party & corpus),
        "agpl": {"normalization": NORMALIZATION, "groups": groups, "sources": sources},
    }
    output.write_text(json.dumps(data, indent=1) + "\n")
    return data


def live_lists(clone: Path, database: Path, corpus_path: Path,
               identities: Identities | None = None) -> OpenTakeoffLists:
    """Committed Apache allowlist plus the post-relicense part recomputed from the clone."""
    committed = json.loads(database.read_text())
    if committed.get("apache_final") != APACHE_FINAL:
        raise ValueError("committed OpenTakeoff allowlist was built from another tag")
    head = verify_clone(clone)
    sources: list[dict] = []
    first_party, groups = post_flip_windows(clone, head, identities or Identities(), sources)
    corpus = _corpus_hashes(corpus_path)
    return OpenTakeoffLists(set(committed["allowed_apache"]) | (first_party & corpus),
                            NORMALIZATION, groups, sources)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("clone", type=Path, help="full clone of Kentucky-ai/opentakeoff")
    parser.add_argument("--fingerprints", type=Path, default=ROOT / "scripts/provenance_fingerprints.json")
    parser.add_argument("--identities", type=Path, default=IDENTITIES)
    parser.add_argument("--output", type=Path, default=ROOT / OPENTAKEOFF_DATABASE)
    args = parser.parse_args()
    try:
        data = build(args.clone.resolve(), args.fingerprints, args.output, Identities(args.identities))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        print("OpenTakeoff provenance build failed: need a full clone with the pinned tag",
              file=sys.stderr)
        return 1
    print(f"OpenTakeoff @ {data['built_from'][:12]}: {len(data['allowed_apache'])} Apache-2.0 and "
          f"{len(data['allowed_first_party'])} first-party corpus windows allowed; "
          f"{len(data['agpl']['groups'])} post-relicense third-party file groups; "
          "no source content displayed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
