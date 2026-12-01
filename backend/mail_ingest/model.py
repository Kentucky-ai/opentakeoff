"""A small local classifier for the kind of job mail: multinomial logistic regression over hashed words and a few
structural features, in numpy, trained on the corpus's train split (scripts/train_mail_model.py) and shipped as
model_weights.json. It runs offline, costs nothing per message and is used beside the rules (mail_ingest.decide).
"""
from __future__ import annotations

import json
import re
import zlib
from functools import lru_cache
from pathlib import Path

import numpy as np

from mail_ingest import platforms
from mail_ingest.text import View

KINDS = ("bid_invite", "bid_update", "addendum", "rfi", "correspondence", "plan_room_notice", "other")
DIM = 1 << 12
WEIGHTS = Path(__file__).with_name("model_weights.json")
WORD = re.compile(r"[a-z][a-z0-9']{1,20}")


def _h(tok: str) -> int:
    return zlib.crc32(tok.encode()) & (DIM - 1)


def tokens(v: View) -> list[str]:
    out = []
    subj = v.subject_clean.lower()
    out += ["s:" + w for w in WORD.findall(subj)]
    ws = WORD.findall(subj)
    out += ["s2:" + a + "_" + b for a, b in zip(ws, ws[1:])]
    new = v.new_part.lower()
    if v.is_forward and v.embedded and len(new) < 200:
        new += "\n" + v.embedded[-1].body.lower()
    words = WORD.findall(new[:2500])
    out += ["b:" + w for w in words]
    out += ["b2:" + a + "_" + b for a, b in zip(words, words[1:])]
    for a in v.attachments:
        out += ["a:" + w for w in WORD.findall(a.name.lower())]
        if a.scanned:
            out.append("f:scanned")
        if a.content_type == "text/calendar" or a.name.lower().endswith(".ics"):
            out.append("f:ics")
    plat = platforms.platform_of_domain(v.sender_domain)
    out.append("f:platform" if plat else "f:noplatform")
    if platforms.lookalike(v.sender_domain):
        out.append("f:lookalike")
    if v.headers.get("list-unsubscribe") or v.headers.get("precedence"):
        out.append("f:bulk")
    if v.headers.get("auto-submitted", "no") != "no":
        out.append("f:auto")
    if v.authenticated is False:
        out.append("f:authfail")
    out.append("f:reply" if v.is_reply else "f:noreply")
    if v.is_forward:
        out.append("f:forward")
    n_links = sum(1 for u, _ in v.links if platforms.is_plan_link(u))
    out.append(f"f:planlinks{min(n_links, 3)}")
    return out


def featurize(v: View) -> np.ndarray:
    x = np.zeros(DIM, dtype=np.float32)
    for t in tokens(v):
        x[_h(t)] += 1.0
    n = np.linalg.norm(x)
    return x / n if n else x


@lru_cache(maxsize=1)
def _load():
    if not WEIGHTS.exists():
        return None
    data = json.loads(WEIGHTS.read_text())
    return np.array(data["W"], dtype=np.float32), np.array(data["b"], dtype=np.float32)


def available() -> bool:
    return _load() is not None


def proba(v: View) -> dict[str, float]:
    wb = _load()
    if wb is None:
        return {}
    W, b = wb
    z = featurize(v) @ W + b
    z = np.exp(z - z.max())
    p = z / z.sum()
    return {k: float(p[i]) for i, k in enumerate(KINDS)}


def train(X: np.ndarray, y: np.ndarray, *, epochs: int = 300, lr: float = 2.0, l2: float = 1e-4, seed: int = 0):
    """Full-batch gradient descent on the softmax loss; (W, b)."""
    rng = np.random.default_rng(seed)
    n, d = X.shape
    k = len(KINDS)
    W = rng.normal(0, 0.01, (d, k)).astype(np.float32)
    b = np.zeros(k, dtype=np.float32)
    Y = np.eye(k, dtype=np.float32)[y]
    for _ in range(epochs):
        z = X @ W + b
        z -= z.max(axis=1, keepdims=True)
        p = np.exp(z)
        p /= p.sum(axis=1, keepdims=True)
        g = (p - Y) / n
        W -= lr * (X.T @ g + l2 * W)
        b -= lr * g.sum(axis=0)
    return W, b


def save(W, b, meta: dict) -> None:
    WEIGHTS.write_text(json.dumps({"meta": meta, "W": np.round(W, 4).tolist(), "b": np.round(b, 4).tolist()},
                                  separators=(",", ":")))
    _load.cache_clear()
