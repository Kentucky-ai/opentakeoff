"""Recorded Plan Indexer answers for the test suite: what the Plan Indexer answered for each page query, drawings job,
record refresh and specs job the tests make, kept as plain JSON fixtures. The Plan Indexer's code does not live in this
repository (scripts/paid_code_removed.txt): the app reaches it only through its API, and the tests replay its answers.

A query never recorded fails the test with a NotRecorded that names it. New recordings are made where the Plan Indexer's
code lives and copied into tests/fixtures/served_answers (OTP_STANDIN_MODE is replay; no other mode is offered here).

Recordings: tests/fixtures/served_answers/<sha256 of the PDF>.json = {"<page>|<reader>|<body hash>": answer}; the
drawings job's result (graph and record included) in jobs/<key>.json.gz, a record refresh's in refresh/<key>.json.gz,
a specs job's in specs/<sha256>.json.gz. A test's child process (bounded analysis) loads this file through
OTP_TEST_INDEXER_STANDIN."""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
from pathlib import Path

FOLDER = Path(__file__).parent / "fixtures" / "served_answers"
MODE = "replay"
if os.environ.get("OTP_STANDIN_MODE", "replay") != "replay":
    raise RuntimeError("OTP_STANDIN_MODE: only replay here; the Plan Indexer's code is not in this repository")
_SHA: dict = {}
_LOADED: dict = {}


class NotRecorded(LookupError):
    pass


def _sha(path: Path) -> str:
    st = path.stat()
    k = (str(path), st.st_size, st.st_mtime_ns)
    if k not in _SHA:
        _SHA[k] = hashlib.sha256(path.read_bytes()).hexdigest()
    return _SHA[k]


def _key(page_no: int, reader: str, body: dict) -> str:
    digest = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:20]
    return f"{page_no}|{reader}|{digest}"


def _recordings(sha: str) -> dict:
    if sha not in _LOADED:
        path = FOLDER / f"{sha}.json"
        _LOADED[sha] = json.loads(path.read_text()) if path.exists() else {}
    return _LOADED[sha]


def answer(path, page_no: int, reader: str, body: dict):
    path = Path(path)
    sha, key = _sha(path), _key(page_no, reader, body)
    got = _recordings(sha).get(key)
    if got is None and key not in _recordings(sha):
        raise NotRecorded(f"no recorded Plan Indexer answer for {path.name} page {page_no + 1} {reader} {body}: "
                          "the Plan Indexer's recordings are made where its code lives")
    return json.loads(json.dumps(got))


def _job_key(project_dir, reader: str, body: dict) -> str:
    blob = json.dumps([_test_id(), _plan_shas(project_dir), reader, body], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()[:32]


def job_answer(project_dir, reader: str, body: dict, tables=None):
    """A job-wide reader's recorded answer (served_reading.JOB_STANDIN): query-table over the set's stored tables."""
    path = FOLDER / "job_queries" / f"{_job_key(project_dir, reader, body)}.json"
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        raise NotRecorded(f"no recorded Plan Indexer {reader} for {body}: the Plan Indexer's recordings are made where "
                          "its code lives") from None


def _gz(path: Path, what: str):
    try:
        return json.loads(gzip.decompress(path.read_bytes()))
    except (OSError, ValueError, EOFError):
        raise NotRecorded(f"no recorded Plan Indexer {what}: the Plan Indexer's recordings are made where its code lives") from None


def drawings_result(project_id: str, project_dir, files: list[dict], context: dict | None = None) -> dict:
    """The Plan Indexer's drawings job (plan_indexer_client.STANDIN): the recording of its answer for this test and this
    set of files."""
    shas = sorted(str(f["sha256"]) for f in files)
    key = hashlib.sha256((_test_id() + "|" + ",".join(shas)).encode()).hexdigest()
    return _gz(FOLDER / "jobs" / f"{key}.json.gz", f"job for files {shas}")


def _test_id() -> str:
    """The running test's node id (stable across runs): a job's answer carries the project record, which depends on the
    project as the test built it, not only on its files, so one PDF indexed by two tests gives two recordings."""
    return os.environ.get("PYTEST_CURRENT_TEST", "").rsplit(" (", 1)[0]


def _plan_shas(project_dir) -> list[str]:
    import plan_index
    project_dir = Path(project_dir)
    files = plan_index.plan_files(project_dir, plan_index._record(project_dir))
    return sorted(str(f["sha256"]) for f in files if not f.get("superseded_by"))


def _stable(value):
    """The payload without the wall-clock stamps and random ids a person's document carries (a correction's "at" and "cor_<hex>" id): the key
    must be the same on every run, or a refresh recorded once is never found again and the test fails in replay."""
    if isinstance(value, dict):
        return {k: _stable(v) for k, v in value.items() if k not in ("at", "ts")}
    if isinstance(value, list):
        return [_stable(v) for v in value]
    if isinstance(value, str) and re.fullmatch(r"cor_[0-9a-f]{12}", value):
        return "cor_*"          # a correction's id is drawn at random on every run
    return value


def refresh_result(project_dir, parts, payload: dict) -> dict:
    """The Plan Indexer's record refresh (plan_indexer_client.REFRESH_STANDIN): the recording of its answer for this set
    of files and these documents (schedule_review, corrections, canvas). Recordings: fixtures/served_answers/refresh/
    <sha256 of the test, the sorted file hashes and the payload's hash>.json.gz."""
    digest = hashlib.sha256(json.dumps(_stable(payload or {}), sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    shas = _plan_shas(project_dir)
    key = hashlib.sha256(f"{_test_id()}|{','.join(shas)}|{digest}".encode()).hexdigest()
    return _gz(FOLDER / "refresh" / f"{key}.json.gz", f"record refresh for files {shas} and these documents")


def spec_result(project_id: str, project_dir, f: dict) -> dict:
    """The Plan Indexer's specs job (plan_indexer_client.SPEC_STANDIN) for one spec book file: the recording of its
    answer. Recordings: fixtures/served_answers/specs/<sha256 of the file>.json.gz."""
    sha = str(f["sha256"])
    return _gz(FOLDER / "specs" / f"{sha}.json.gz", f"specs job for file {sha}")
