"""Decisions — cited multiple-choice questions, projected from the decision log.

The bid-decisions format (multiple choice with cited specs and finish schedules
and finished floor plans) as project
state instead of a side file: a question, 2-4 options with the recommended one
first, every option cited to a sheet region / spec paragraph / schedule row, the
option the estimate CARRIES while nobody has answered, and the answer + note.

Three decision-log targets, replayed by ``pipeline._dispatch_decision``:

  question_raise   {id, fields: <Question fields>}  create or update (last writer wins
                   on the question's words; an existing ANSWER is kept)
  question_answer  {id, fields: {choice, note, by, at}}  choice "" re-opens it
  question_delete  {id}

The questions list is decision-owned, so ``reset_for_projection`` clears it
before every replay (the issue_desk rule) — replay is idempotent and a reparse
reproduces it exactly. Questions an engine raises (``source: "engine:*"``) are
kept across the reset; none exist yet (Phase 2 in the scope doc).

Never a gate: nothing here touches scope status, prices or readiness.
"""
from __future__ import annotations

import re

from .model import Citation, Question, QuestionOption, WorksheetModel, question_id

TARGETS = ("question_raise", "question_answer", "question_delete", "question_link_rfi")
AUDIENCES = ("estimator", "pm", "owner")
MAX_OPTIONS = 6


def _clamp01(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f:  # NaN
        return None
    return max(0.0, min(1.0, f))


def clean_box(box) -> list[float]:
    """A normalized [x0,y0,x1,y1] box, ordered and clamped — or [] when it is not
    one. Accepts the canvas's [[x0,y0],[x1,y1]] pair form too, so a rect copied
    off a source-trace or annotation needs no reshaping."""
    if isinstance(box, dict):
        box = [box.get("x0"), box.get("y0"), box.get("x1"), box.get("y1")]
    if isinstance(box, (list, tuple)) and len(box) == 2 and all(isinstance(c, (list, tuple)) and len(c) == 2 for c in box):
        box = [box[0][0], box[0][1], box[1][0], box[1][1]]
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return []
    vals = [_clamp01(v) for v in box]
    if any(v is None for v in vals):
        return []
    x0, y0, x1, y1 = vals
    x0, x1 = min(x0, x1), max(x0, x1)
    y0, y1 = min(y0, y1), max(y0, y1)
    if x1 - x0 <= 0 or y1 - y0 <= 0:
        return []
    return [round(x0, 6), round(y0, 6), round(x1, 6), round(y1, 6)]


def clean_citation(c) -> Citation | None:
    """Normalize one citation. A citation must say WHERE — a sheet region or at
    least a written reference; an empty one is dropped, not stored."""
    if not isinstance(c, dict):
        return None
    hl = [b for b in (clean_box(h) for h in (c.get("highlights") or [])) if b]
    bbox = clean_box(c.get("bbox_norm"))
    if not bbox and hl:
        # frame = union of the highlights, so a citation that only named the words still frames them
        bbox = [min(b[0] for b in hl), min(b[1] for b in hl), max(b[2] for b in hl), max(b[3] for b in hl)]
    cit = Citation(
        sheet_id=str(c.get("sheet_id") or "").strip(),
        sheet_label=str(c.get("sheet_label") or "").strip(),
        bbox_norm=bbox if c.get("sheet_id") else [],
        highlights=hl if c.get("sheet_id") else [],
        text=str(c.get("text") or "").strip(),
        ref=str(c.get("ref") or "").strip(),
    )
    if not (cit.sheet_id or cit.ref):
        return None
    return cit


def locatable(c: Citation) -> bool:
    """True when the citation can open on the canvas (a sheet AND a region)."""
    return bool(c.sheet_id and len(c.bbox_norm) == 4)


def _option_key(value, sent: dict[str, str], opts: list) -> str | None:
    """The stored key ``value`` names: the key as sent, the stored key, the exact label, or a
    value that starts with a key ("A — Warm palette"). Eval 2026-10-21: keys were shortened
    to 3 characters but `recommended` was not, so every key over 3 characters refused."""
    text = str(value).strip()
    up = text.upper()
    if up in sent:
        return sent[up]
    if up in sent.values():
        return up
    label = next((o.key for o in opts if o.label.strip().upper() == up), None)
    if label:
        return label
    for raw in sorted(list(sent) + list(sent.values()), key=len, reverse=True):
        if re.match(re.escape(raw) + r"(?:\W|$)", up):
            return sent.get(raw, raw)
    return None


def validate_raise(fields: dict) -> tuple[dict, list[str]]:
    """Clean a raise payload into Question fields. Raises ValueError for a
    question that is not ready to ask; returns (fields, warnings) otherwise.

    The skill's rule is "a question with no citation is not ready to ask", so at
    least one citation somewhere is required. An option that is a pure business
    call ("carry an allowance") has nothing on the drawings to cite, so a
    per-option citation is a WARNING, not a refusal."""
    title = str(fields.get("title") or "").strip()
    if not title:
        raise ValueError("title required")
    raw_opts = fields.get("options") or []
    if not isinstance(raw_opts, list) or not (2 <= len(raw_opts) <= MAX_OPTIONS):
        raise ValueError(f"a decision needs 2-{MAX_OPTIONS} options")
    opts: list[QuestionOption] = []
    seen: set[str] = set()
    sent: dict[str, str] = {}   # the key as sent (upper case) -> the stored key
    renamed: list[str] = []
    for i, o in enumerate(raw_opts):
        if isinstance(o, str):
            o = {"label": o}
        if not isinstance(o, dict):
            raise ValueError(f"option {i + 1} must be an object")
        raw_key = str(o.get("key") or chr(ord("A") + i)).strip().upper()
        if raw_key in sent:
            raise ValueError(f"duplicate option key {raw_key}")
        # Stored keys are at most 3 characters. A longer key is shortened, and two
        # keys sharing a prefix (CARRY_A / CARRY_B) get CAR, CA2 instead of a refusal.
        key = raw_key[:3]
        n = 2
        while key in seen:
            key = f"{raw_key[:2]}{n}"
            n += 1
        seen.add(key)
        sent[raw_key] = key
        if key != raw_key:
            renamed.append(f"{raw_key}->{key}")
        label = str(o.get("label") or "").strip()
        if not label:
            raise ValueError(f"option {key} needs a label")
        cits = [c for c in (clean_citation(x) for x in (o.get("citations") or [])) if c]
        opts.append(QuestionOption(key=key, label=label, detail=str(o.get("detail") or "").strip(), citations=cits))
    qcits = [c for c in (clean_citation(x) for x in (fields.get("citations") or [])) if c]
    if not qcits and not any(o.citations for o in opts):
        raise ValueError("a decision with no citation is not ready to ask — cite the sheet region, schedule row or spec paragraph")
    keys = [o.key for o in opts]
    rec = _option_key(fields.get("recommended") or keys[0], sent, opts)
    if rec is None:
        raise ValueError(f"recommended must be one of {keys}")
    carried = _option_key(fields.get("carried") or rec, sent, opts)
    if carried is None:
        raise ValueError(f"carried must be one of {keys}")
    audience = str(fields.get("audience") or "estimator").strip().lower()
    if audience not in AUDIENCES:
        raise ValueError(f"audience must be one of {list(AUDIENCES)}")
    try:
        rank = max(0, int(fields.get("rank") or 0))
    except (TypeError, ValueError):
        rank = 0
    rel = fields.get("relates_to") or {}
    rel = {str(k): [str(x) for x in v] for k, v in rel.items() if isinstance(v, list)} if isinstance(rel, dict) else {}
    warnings = [f"option {o.key} has no citation" for o in opts if not o.citations]
    if renamed:
        warnings.insert(0, "option keys stored as " + ", ".join(renamed) + "; use the stored keys from now on")
    if not any(locatable(c) for c in qcits + [c for o in opts for c in o.citations]):
        warnings.append("no citation carries a sheet region — nothing will click through to the canvas")
    clean = {
        "title": title,
        "context": str(fields.get("context") or "").strip(),
        "options": [o.model_dump() for o in opts],
        "citations": [c.model_dump() for c in qcits],
        "recommended": rec, "carried": carried, "audience": audience, "rank": rank,
        "source": str(fields.get("source") or "manual").strip() or "manual",
        "relates_to": rel,
        "rfi_id": str(fields.get("rfi_id") or "").strip(),
    }
    return clean, warnings


def reset_for_projection(model: WorksheetModel) -> None:
    """Questions are decision-owned: rebuild them from the log on every replay."""
    model.questions = [q for q in model.questions if q.source.startswith("engine:")]


def engine_raise(model: WorksheetModel, engine: str, title: str, context: str, options: list[tuple[str, str]],
                 relates_to: dict | None = None, audience: str = "estimator") -> Question:
    """A question an engine found, as a Decision (2026-10-21: engines used to write RFIs straight to the GC list, which
    "assumed things that werent rfis" and "made blockers"). Option A is recommended and carried, so nothing waits; a
    person may later send it as an RFI. Idempotent by title: a re-run keeps the answer and only refreshes the words."""
    qid = question_id(title)
    opts = [QuestionOption(key=chr(ord("A") + i), label=label, detail=detail) for i, (label, detail) in enumerate(options)]
    rel = {k: [str(x) for x in v] for k, v in (relates_to or {}).items() if v}
    q = next((x for x in model.questions if x.id == qid), None)
    if q is None:
        q = Question(id=qid, title=title, context=context, options=opts, recommended="A", carried="A",
                     audience=audience, source=f"engine:{engine}", relates_to=rel, raised_by="OpenTakeoff")
        model.questions.append(q)
    else:
        q.context, q.relates_to = context, rel
        if q.status != "decided":
            q.options = opts
    return q


def engine_drop(model: WorksheetModel, engine: str, keep: set[str] | frozenset = frozenset()) -> None:
    """Withdraw an engine's questions whose finding no longer holds (a re-run that no longer sees the gap)."""
    model.questions = [q for q in model.questions if q.source != f"engine:{engine}" or q.id in keep]


def engine_from_rfis(model: WorksheetModel, engine: str, sources: set[str]) -> int:
    """Turn RFIs an engine assembled (the shelved risk engine) into Decisions; none is left on the RFI list."""
    moved = 0
    for r in [r for r in model.rfis if (r.source or "") in sources]:
        alt = (r.alternative or "").strip() or "Carry a stated assumption and say so on the proposal"
        q = engine_raise(model, engine, r.title, r.rationale,
                         [(alt, ""), ("Exclude it from the bid and say so on the proposal", "")],
                         relates_to=r.relates_to)
        for risk in model.risks:
            risk.drives_rfi = [q.id if x == r.id else x for x in risk.drives_rfi]
        moved += 1
    model.rfis = [r for r in model.rfis if (r.source or "") not in sources]
    return moved


def lift_question_guardrails(model: WorksheetModel, q: Question) -> None:
    """A decided spec-gap question frees the finish lines it held at price-TBD (an RFI's resolve did this before),
    unless another open spec-gap question still holds them."""
    from modules.estimator_guide.model import ScopeStatus
    held = {sid for x in model.questions if x.id != q.id and x.status != "decided" and x.source == "engine:spec_gaps"
            for sid in (x.relates_to or {}).get("scope_items", [])}
    for s in model.scope_items:
        if s.id in (q.relates_to or {}).get("scope_items", []) and s.status == ScopeStatus.missing and s.id not in held:
            s.status = ScopeStatus.present


def apply(model: WorksheetModel, target: str, did, f: dict) -> bool:
    """Replay one question_* decision. False = orphan (answer/delete for a
    question no longer raised)."""
    q = next((x for x in model.questions if x.id == did), None)
    if target == "question_raise":
        if not f.get("title"):
            return True   # informational / malformed record: nothing to project
        qid = did or question_id(f["title"])
        payload = {k: v for k, v in f.items() if k in Question.model_fields and k not in ("id", "status", "choice", "note", "answered_by", "answered_at")}
        if q is None:
            model.questions.append(Question(id=qid, **payload))
        else:
            # last writer wins on the words; the answer (if any) stands
            upd = Question(**{**q.model_dump(), **payload, "id": qid})
            model.questions[model.questions.index(q)] = upd
        return True
    if q is None:
        return False
    if target == "question_answer":
        choice = str(f.get("choice") or "").strip().upper()
        if "note" in f:
            q.note = str(f.get("note") or "")
        if choice and choice in {o.key for o in q.options}:
            q.choice, q.status = choice, "decided"
            q.answered_by, q.answered_at = str(f.get("by") or ""), str(f.get("at") or "")
            q.reviewed = True
            if q.source == "engine:spec_gaps":
                lift_question_guardrails(model, q)
        elif "choice" in f and not choice:
            q.choice, q.status, q.answered_by, q.answered_at = "", "open", "", ""
        return True
    if target == "question_link_rfi":
        # "Send as RFI": the RFI a person made from this question
        q.rfi_id = str(f.get("rfi_id") or "")
        return True
    if target == "question_delete":
        model.questions = [x for x in model.questions if x.id != did]
        # the RFI a person sent from it stays, unlinked: it no longer points at a question that is gone (W12e)
        for rfi in getattr(model, "rfis", None) or []:
            if getattr(rfi, "question_id", "") == did:
                rfi.question_id = ""
        return True
    return True


def summarize(q: Question) -> dict:
    """The read shape the panel and the MCP list share: the stored question plus
    what the estimator needs at a glance."""
    d = q.model_dump()
    d["changed_from_carried"] = bool(q.status == "decided" and q.choice and q.choice != q.carried)
    return d


def ordered(model: WorksheetModel) -> list[Question]:
    """Money rank (unranked last), then raise time — a STABLE order, so Q3 stays
    Q3 after it is answered (the number is how people refer to it on a call)."""
    return sorted(model.questions, key=lambda q: (q.rank or 10**6, q.raised_at, q.title))


def to_markdown(model: WorksheetModel, job: str = "") -> str:
    """QUESTIONS-<date>.md in the skill's shape — option A first, ← recommended /
    ← carried markers, citations inline. No dollars (none are stored)."""
    lines = [f"# {job or model.project_name or model.project_id} · Decisions", ""]
    lines.append("Option marked carried is what the estimate carries until answered.")
    lines.append("")

    def cite(c: Citation) -> str:
        where = c.ref or c.sheet_label or c.sheet_id
        return f"{where}" + (f' "{c.text}"' if c.text else "")

    for n, q in enumerate(ordered(model), 1):
        lines.append(f"**Q{n}. {q.title}**" + (" — DECIDED " + q.choice if q.status == "decided" else ""))
        if q.context:
            lines.append(q.context)
        if q.citations:
            lines.append("Evidence: " + "; ".join(cite(c) for c in q.citations))
        for o in q.options:
            tags = []
            if o.key == q.recommended:
                tags.append("recommended")
            if o.key == q.carried:
                tags.append("carried")
            if q.status == "decided" and o.key == q.choice:
                tags.append("ANSWER")
            mark = f" ← {', '.join(tags)}" if tags else ""
            src = f" ({'; '.join(cite(c) for c in o.citations)})" if o.citations else ""
            lines.append(f"{o.key}) {o.label}{(' — ' + o.detail) if o.detail else ''}{src}{mark}")
        if q.note:
            lines.append(f"Note: {q.note}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
