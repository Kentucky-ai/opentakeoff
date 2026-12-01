"""Scores a system's predictions against the corpus labels.

A prediction per example: ``{"kind", "job", "ask", "fields"}``. ``job`` is "new" (start a job), an existing job's key
or None (ignore); ``ask`` True means the system held the message for a person (one click, best guesses shown) instead
of filing it. Metrics:

- per-class precision / recall / F1 of ``kind`` (an ask counts with its best guess);
- filing: auto-filed correct, ask rate, false-file rate (filed to the wrong job, a job started that should not be, or
  job mail silently dropped as other), each over all messages;
- field accuracy for every labelled field (over the examples whose label has it; a missed message scores wrong).
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

from .generator import KINDS


def norm(s) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


def norm_company(s) -> str:
    s = norm(s)
    s = re.sub(r"\b(inc|llc|co|corp|corporation|company|ltd)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _dt(v):
    if not v:
        return None
    try:
        d = datetime.fromisoformat(str(v))
    except ValueError:
        return None
    return d


def same_instant(a, b) -> bool:
    da, db = _dt(a), _dt(b)
    if da is None or db is None or da.tzinfo is None or db.tzinfo is None:
        return False
    return da == db


def same_local(a, b) -> bool:
    da, db = _dt(a), _dt(b)
    return bool(da and db) and (da.replace(tzinfo=None) == db.replace(tzinfo=None))


def same_zone(label_zone, pred_zone, when) -> bool:
    if not label_zone or not pred_zone:
        return False
    try:
        d = _dt(when).replace(tzinfo=None)
        za, zb = ZoneInfo(label_zone), ZoneInfo(pred_zone)
    except Exception:  # noqa: BLE001
        return False
    # same offset at the bid and half a year away: the same clock for this purpose
    from datetime import timedelta
    return all(d2.replace(tzinfo=za).utcoffset() == d2.replace(tzinfo=zb).utcoffset() for d2 in (d, d + timedelta(days=182)))


def digits(s) -> str:
    return re.sub(r"\D", "", str(s or ""))[-10:]


def link_key(u: str) -> str:
    return str(u or "").strip().rstrip("/.,);>").lower()


def field_checks(kind: str, lab: dict, pred: dict) -> dict:
    """{field: True/False} for every field the label states."""
    out = {}
    p = pred or {}
    if kind == "bid_invite":
        if lab.get("project_name"):
            out["project_name"] = norm(p.get("project_name")) == norm(lab["project_name"])
        if lab.get("gc_company"):
            out["gc_company"] = norm_company(p.get("gc_company")) == norm_company(lab["gc_company"])
        if lab.get("bid_due"):
            out["bid_due_local"] = same_local(p.get("bid_due"), lab["bid_due"])
            out["bid_due_exact"] = same_instant(p.get("bid_due"), lab["bid_due"])
        if lab.get("bid_tz") and lab.get("bid_due"):
            out["bid_tz"] = same_zone(lab["bid_tz"], p.get("bid_tz"), lab["bid_due"])
        loc, ploc = lab.get("location") or {}, p.get("location") or {}
        if loc.get("city"):
            out["location_city_state"] = (norm(ploc.get("city")) == norm(loc["city"]) and
                                          norm(ploc.get("state")) == norm(loc["state"]))
        if loc.get("street"):
            out["location_street"] = norm(ploc.get("street")) == norm(loc["street"])
        if lab.get("links"):
            want = {link_key(u) for u in lab["links"]}
            got = {link_key(u) for u in p.get("links") or []}
            out["links_recall"] = want <= got
            out["links_exact"] = want == got
        if lab.get("prebid"):
            out["prebid"] = same_instant(p.get("prebid"), lab["prebid"])
        c, pc = lab.get("contact") or {}, p.get("contact") or {}
        if c.get("email"):
            out["contact_email"] = str(pc.get("email") or "").lower() == c["email"].lower()
        if c.get("name"):
            out["contact_name"] = norm(pc.get("name")) == norm(c["name"])
        if c.get("phone"):
            out["contact_phone"] = digits(pc.get("phone")) == digits(c["phone"])
        if lab.get("project_number"):
            out["project_number"] = norm(p.get("project_number")) == norm(lab["project_number"])
    elif kind == "bid_update":
        out["cancelled"] = bool(p.get("cancelled")) == bool(lab.get("cancelled"))
        out["postponed"] = bool(p.get("postponed")) == bool(lab.get("postponed"))
        if lab.get("bid_due"):
            out["new_bid_due_exact"] = same_instant(p.get("bid_due"), lab["bid_due"])
    elif kind == "addendum":
        if lab.get("addendum_number"):
            out["addendum_number"] = str(p.get("addendum_number") or "").lstrip("0") == lab["addendum_number"].lstrip("0")
    elif kind == "rfi":
        if lab.get("rfi_number"):
            out["rfi_number"] = str(p.get("rfi_number") or "").lstrip("0") == lab["rfi_number"].lstrip("0")
    elif kind == "correspondence" and lab.get("prebid"):
        out["prebid"] = same_instant(p.get("prebid"), lab["prebid"])
    return out


def score(examples: list[dict], preds: dict) -> dict:
    tp, fp, fn = Counter(), Counter(), Counter()
    confusion = {k: Counter() for k in KINDS}
    n = len(examples)
    auto_ok = asks = false_file = dropped = created_wrong = wrong_job = 0
    fields = defaultdict(lambda: [0, 0])
    by_scenario = defaultdict(lambda: [0, 0])
    by_mutation = defaultdict(lambda: [0, 0, 0])
    errors = []
    for e in examples:
        lab = e["label"]
        p = preds.get(e["id"]) or {"kind": "other", "job": None, "ask": False, "fields": {}}
        k, pk = lab["kind"], p.get("kind") or "other"
        confusion[k][pk] += 1
        if k == pk:
            tp[k] += 1
        else:
            fp[pk] += 1
            fn[k] += 1
        ask = bool(p.get("ask"))
        L, P = lab["job"], p.get("job")
        ok = False
        if ask:
            asks += 1
        elif P == L:
            ok = True
            auto_ok += 1
        else:
            if P is None and L is not None:
                dropped += 1
            elif P == "new":
                created_wrong += 1
            else:
                wrong_job += 1
            false_file += 1
        full = ok and k == pk
        by_scenario[e["scenario"]][0] += 1
        by_scenario[e["scenario"]][1] += int(full)
        mu = by_mutation[e.get("mutation") or "none"]
        mu[0] += 1
        mu[1] += int(full)
        mu[2] += int(not ask and not ok)
        if not full and len(errors) < 4000:
            errors.append({"id": e["id"], "scenario": e["scenario"], "label": {"kind": k, "job": L},
                           "pred": {"kind": pk, "job": P, "ask": ask, "why": p.get("why", "")}})
        checks = field_checks(k, lab["fields"], p.get("fields") or {}) if e.get("score_fields", True) else {}
        for f, good in checks.items():
            fields[f][0] += 1
            fields[f][1] += int(bool(good) and k == pk)
    per_class = {}
    for k in KINDS:
        prec = tp[k] / (tp[k] + fp[k]) if tp[k] + fp[k] else 0.0
        rec = tp[k] / (tp[k] + fn[k]) if tp[k] + fn[k] else 0.0
        per_class[k] = {"precision": round(prec, 4), "recall": round(rec, 4),
                        "f1": round(2 * prec * rec / (prec + rec), 4) if prec + rec else 0.0, "support": tp[k] + fn[k]}
    return {
        "n": n,
        "kind_accuracy": round(sum(tp.values()) / n, 4),
        "per_class": per_class,
        "filing": {"auto_correct": round(auto_ok / n, 4), "ask_rate": round(asks / n, 4),
                   "false_file_rate": round(false_file / n, 4), "dropped_job_mail": round(dropped / n, 4),
                   "job_started_wrongly": round(created_wrong / n, 4), "wrong_job": round(wrong_job / n, 4),
                   "precision_of_auto": round(auto_ok / max(1, n - asks), 4)},
        "fields": {f: {"accuracy": round(g / t, 4), "n": t} for f, (t, g) in sorted(fields.items())},
        "confusion": {k: dict(v) for k, v in confusion.items()},
        "by_scenario": {s: round(g / t, 3) for s, (t, g) in sorted(by_scenario.items())},
        "by_mutation": {m: {"n": t, "correct": round(g / t, 3), "false_file": round(f / t, 4)}
                        for m, (t, g, f) in sorted(by_mutation.items())},
        "errors": errors,
    }


def table(results: dict[str, dict]) -> str:
    """A markdown comparison of several systems' scores."""
    names = list(results)
    rows = [("kind accuracy", lambda r: r["kind_accuracy"])]
    rows += [(f"{k} P/R", (lambda k: lambda r: f"{r['per_class'][k]['precision']:.3f}/{r['per_class'][k]['recall']:.3f}")(k))
             for k in KINDS]
    rows += [(f"filing: {k}", (lambda k: lambda r: r["filing"][k])(k)) for k in
             ("auto_correct", "precision_of_auto", "ask_rate", "false_file_rate", "dropped_job_mail",
              "job_started_wrongly", "wrong_job")]
    fset = sorted({f for r in results.values() for f in r["fields"]})
    rows += [(f"field: {f}", (lambda f: lambda r: r["fields"].get(f, {}).get("accuracy", "-"))(f)) for f in fset]
    out = ["| metric | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    for label, fn in rows:
        out.append(f"| {label} | " + " | ".join(str(fn(results[n])) for n in names) + " |")
    return "\n".join(out)


def confusion_table(res: dict) -> str:
    """Rows: the true kind; columns: what the system said (an ask counts with its best guess)."""
    c = res["confusion"]
    out = ["| true \\ said | " + " | ".join(KINDS) + " |", "|---|" + "---|" * len(KINDS)]
    for k in KINDS:
        out.append(f"| {k} | " + " | ".join(str(c.get(k, {}).get(p, 0) or "") for p in KINDS) + " |")
    return "\n".join(out)
