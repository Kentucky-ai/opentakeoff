"""Adversarial and mutated variants of corpus examples: what real mail does to a clean template.

  typos        a few letters dropped, doubled or swapped in ordinary words (never in links, addresses or numbers)
  reformat     "Key: value" rows rewritten ("Key - value", "KEY value"), lines re-wrapped, case changed
  truncate     the body cut short (a clipped preview, a client that dropped the rest)
  forward3     forwarded three times by colleagues, each adding a note
  tags         [EXTERNAL] / "CAUTION: external sender" banners added, RE:/FW: noise
  html_swap    a plain message sent as HTML only, or an HTML one as text only
  signature    the signature and disclaimer removed

A mutated label keeps the kind and job; its fields are re-checked against what the mutated message still shows
(generator._visible_only), and ``score_fields`` is False for mutations that may legitimately destroy a value.
"""
from __future__ import annotations

import copy
import random
import re

from . import generator

SAFE = re.compile(r"(https?://\S+|[\w.+-]+@[\w.-]+|\d[\d/:.,-]*|<[^>]+>)")
BANNERS = ["[EXTERNAL] ", "[External] ", "EXT: ", "[CAUTION] "]
BODY_BANNERS = ["CAUTION: This email originated from outside of the organization. Do not click links or open "
                "attachments unless you recognize the sender.\n\n",
                "*** EXTERNAL EMAIL *** Use caution with links and attachments.\n\n"]


def _typo_word(w: str, rng: random.Random) -> str:
    if len(w) < 5 or not w.isalpha():
        return w
    i = rng.randint(1, len(w) - 2)
    op = rng.choice(["drop", "double", "swap"])
    if op == "drop":
        return w[:i] + w[i + 1:]
    if op == "double":
        return w[:i] + w[i] + w[i:]
    return w[:i] + w[i + 1] + w[i] + w[i + 2:]


def typos(text: str, rng: random.Random, rate: float = 0.04) -> str:
    if not text:
        return text
    parts = SAFE.split(text)
    out = []
    for k, part in enumerate(parts):
        if k % 2 == 1:
            out.append(part)
            continue
        out.append(re.sub(r"[A-Za-z]+", lambda m: _typo_word(m.group(0), rng) if rng.random() < rate else m.group(0), part))
    return "".join(out)


def reformat(text: str, rng: random.Random) -> str:
    if not text:
        return text
    style = rng.choice(["dash", "upper", "wrap", "spaces"])
    if style == "dash":
        return re.sub(r"(?m)^([A-Z][A-Za-z #/&.-]{1,30}):\s+", r"\1 - ", text)
    if style == "upper":
        return re.sub(r"(?m)^([A-Z][A-Za-z #/&.-]{1,30}):", lambda m: m.group(1).upper() + ":", text)
    if style == "wrap":
        out = []
        for line in text.split("\n"):
            while len(line) > 72:
                cut = line.rfind(" ", 0, 72)
                if cut <= 0 or SAFE.search(line[max(0, cut - 40):cut + 40] or "") and "http" in line[cut - 40:cut + 40]:
                    break
                out.append(line[:cut])
                line = line[cut + 1:]
            out.append(line)
        return "\n".join(out)
    return re.sub(r"[ ]{1}", lambda m: "  " if rng.random() < 0.1 else " ", text)


def mutate(example: dict, kind: str, rng: random.Random) -> dict:
    e = copy.deepcopy(example)
    m = e["msg"]
    e["id"] = f"{example['id']}~{kind}"
    e["mutation"] = kind
    score_fields = True
    if kind == "typos":
        m["subject"] = typos(m["subject"], rng, 0.05)
        if m.get("text"):
            m["text"] = typos(m["text"], rng)
        if m.get("html"):
            m["html"] = re.sub(r">([^<]+)<", lambda mm: ">" + typos(mm.group(1), rng) + "<", m["html"])
        score_fields = False
    elif kind == "reformat":
        if m.get("text"):
            m["text"] = reformat(m["text"], rng)
        elif m.get("html"):
            m["text"] = reformat(generator._strip(m["html"]), rng)
            m["html"] = None
    elif kind == "truncate":
        for key in ("text", "html"):
            if m.get(key):
                n = len(m[key])
                m[key] = m[key][: int(n * rng.uniform(0.45, 0.8))]
        score_fields = False
    elif kind == "forward3":
        m2 = generator._forward(generator.Ctx(example["split"] if example["split"] in ("train", "dev", "test") else "test", rng.randint(0, 10 ** 6)), m, 3)
        e["msg"] = m2
    elif kind == "tags":
        m["subject"] = rng.choice(BANNERS) + m["subject"]
        if m.get("text"):
            m["text"] = rng.choice(BODY_BANNERS) + m["text"]
        if m.get("html"):
            m["html"] = m["html"].replace("<body>", "<body><p>" + rng.choice(BODY_BANNERS) + "</p>", 1)
    elif kind == "html_swap":
        if m.get("text") and not m.get("html"):
            m["html"] = "<html><body>" + "".join(f"<div>{ln or '<br>'}</div>" for ln in m["text"].split("\n")) + "</body></html>"
            m["text"] = None
        elif m.get("html"):
            m["text"] = generator._strip(m["html"])
            m["html"] = None
    elif kind == "signature":
        if m.get("text"):
            m["text"] = re.split(r"\n(?:Thanks,|Thank you,|Regards,|Best,|Thanks!|--)\n", m["text"])[0]
    e["score_fields"] = score_fields
    generator._visible_only(e["msg"], e["label"])
    return e


KINDS = ("typos", "reformat", "truncate", "forward3", "tags", "html_swap", "signature")


def variants(examples: list[dict], seed: int = 5, per: int = 1) -> list[dict]:
    rng = random.Random(seed)
    out = []
    for ex in examples:
        for k in rng.sample(KINDS, per):
            out.append(mutate(ex, k, rng))
    return out
