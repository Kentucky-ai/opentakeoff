"""Route goldens for the ten text-reading takeoffs: what each route answered before its plan reads moved to the Plan
Indexer, so the swap is proved to change nothing.

OTP_ROUTE_GOLDENS=record  writes every answer the ten routes give in the test suite (by test, route and call number)
                          into tests/fixtures/route_goldens/<test file>.json
OTP_ROUTE_GOLDENS=check   compares each answer with the recorded one and fails the test on any difference
(unset)                   does nothing

Answers are normalized first: ids minted per run (uuids, hex ids), timestamps and float noise below 1e-6 are not
compared."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

ROUTES = ("plan-finishes", "room-finish-schedule", "reconcile-rooms", "count-takeoff", "trade-takeoff",
          "wall-finish-takeoff", "painter-trim-takeoff", "doors-windows-takeoff", "elevation-wall-area", "roof-takeoff")
_ROUTE = re.compile(r"/api/projects/[^/]+/canvas/(" + "|".join(map(re.escape, ROUTES)) + r")(?:$|[/?])")
FOLDER = Path(__file__).parent / "fixtures" / "route_goldens"
MODE = os.environ.get("OTP_ROUTE_GOLDENS", "")

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_HEX = re.compile(r"\b[0-9a-f]{12,64}\b")
_MINTED = re.compile(r"\b(shp|cnd|dec|grp|ann|cond|shape)-[0-9a-z]{4,}(?:-<id>|-[0-9a-z]+)*")
_TS = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?")
_VOLATILE = {"ts", "at", "created_at", "updated_at", "elapsed_ms", "elapsed_s", "seconds", "latency_ms", "ms",
             "duration_ms", "took_ms", "timing", "timings", "job_id", "run_id"}


def normalize(v, key: str = ""):
    if key in _VOLATILE:
        return "<volatile>"
    if isinstance(v, dict):
        return {k: normalize(x, str(k)) for k, x in sorted(v.items(), key=lambda kv: str(kv[0]))}
    if isinstance(v, (list, tuple)):
        return [normalize(x) for x in v]
    if isinstance(v, float):
        return round(v, 6)
    if isinstance(v, str):
        return _MINTED.sub(r"\1-<id>", _HEX.sub("<id>", _UUID.sub("<id>", _TS.sub("<ts>", v))))
    return v


class Recorder:
    def __init__(self):
        self.test = ""
        self.counts: dict = {}
        self.seen: dict = {}       # file -> {key: answer}
        self.failures: list = []

    def start(self, nodeid: str):
        self.test, self.counts, self.failures = nodeid, {}, []

    def answer(self, method: str, url: str, response) -> None:
        m = _ROUTE.search(str(url))
        if not m or not self.test:
            return
        route = m.group(1)
        n = self.counts[route] = self.counts.get(route, 0) + 1
        key = f"{self.test.split('::', 1)[-1]}|{method}|{route}|{n}"
        try:
            body = response.json()
        except ValueError:
            body = response.text
        got = {"status": response.status_code, "body": normalize(body)}
        file = self.test.split("::", 1)[0].rsplit("/", 1)[-1].replace(".py", ".json")
        if MODE == "record":
            self.seen.setdefault(file, {})[key] = got
        elif MODE == "check":
            want = _load(file).get(key)
            if want is None:
                self.failures.append(f"{key}: no golden recorded")
            elif want != got:
                diffs = list(_diff(want, got))
                self.failures.append(f"{key}: differs from the golden at {len(diffs)} place(s):\n  "
                                     + "\n  ".join(diffs[:8]))

    def save(self):
        FOLDER.mkdir(parents=True, exist_ok=True)
        for file, rows in self.seen.items():
            path = FOLDER / file
            old = json.loads(path.read_text()) if path.exists() else {}
            old.update(rows)
            path.write_text(json.dumps(old, indent=1, sort_keys=True))


def _diff(a, b, path="$"):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                yield f"{path}.{k}: {'missing' if k not in b else 'added'} ({json.dumps(a.get(k, b.get(k)))[:160]})"
            else:
                yield from _diff(a[k], b[k], f"{path}.{k}")
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            yield from _diff(x, y, f"{path}[{i}]")
    elif a != b:
        yield f"{path}: want {json.dumps(a)[:200]} got {json.dumps(b)[:200]}"


_CACHE: dict = {}


def _load(file: str) -> dict:
    if file not in _CACHE:
        path = FOLDER / file
        _CACHE[file] = json.loads(path.read_text()) if path.exists() else {}
    return _CACHE[file]


RECORDER = Recorder()


def install():
    """Wrap the test client so every answer of the ten routes is recorded or checked."""
    if MODE not in ("record", "check"):
        return
    from starlette.testclient import TestClient
    if getattr(TestClient.request, "_goldens", False):
        return
    original = TestClient.request

    def request(self, method, url, *a, **k):
        response = original(self, method, url, *a, **k)
        RECORDER.answer(str(method).upper(), url, response)
        return response
    request._goldens = True
    TestClient.request = request
