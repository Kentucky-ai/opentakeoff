"""The receipt of a procedure run, rendered two ways from the same dict, deterministically:

  render(r)  the plain-language reply: what ran, on which sheets, quantities by condition with units, excluded scope,
             questions raised, what is still open, and the next steps. The assistant recites this text; it never
             re-derives a number.
  view(r)    the same parts as data for the run's result card (frontend components/assistant/RunResultCard.jsx): a
             quantity row per condition, every open item with the sheet and region it sits on, the questions the run
             raised, and the next steps as actions the app runs itself (no chat message).

Both speak the product's one review vocabulary (frontend lib/vocabulary.js): an AI result is *suggested* until the
estimator *keeps* it; a choice the documents leave open is a *question*. Internal words (pencil, record, procedure,
receipt) and raw server errors never reach the person."""
from __future__ import annotations

import re
import time

STATUSES = ("done", "none_proposed", "still_running", "needs_model_ok", "needs_scale", "stopped", "failed", "unknown_trade")
MAX_OPEN_ITEMS = 40
MAX_ROWS = 40


def build(run, status: str) -> dict:
    q = getattr(run, "quantities", None) or {"rows": [], "lines": []}
    booked = [it for it in run.items if (it.get("assignment") or {}).get("status") == "booked"]
    # every repeat of a run already on the canvas: booked, drawn under a 'no type' condition (held_as) or existing to remain
    # (punch list 2026-12-04: a walls re-run said only "nothing new suggested" while its repeats sat under NO TYPE)
    already = sum(1 for it in run.items if not it.get("new") and it.get("shape_id")
                  and ((it.get("assignment") or {}).get("status") == "booked" or it.get("held_as") or it.get("existing") or it.get("not_a_wall")))
    p = run.proposed
    proposed_count = int(p["shapes"] + p["candidates"] + p["lines"] + p.get("by_tool", 0))
    reconciled = getattr(run, "reconciled", None) or {}
    unresolved = list(run.unresolved)
    for s in run.steps:
        if s["step"] in (5, 6, 7):      # decisions, quantity notes and reconcile rows have their own sections
            continue
        for u in s.get("unresolved") or []:
            if u not in unresolved and u.get("kind") not in ("tool_needs", "withheld", "network_unassigned",
                                                              "sheet_rejected"):
                unresolved.append(u)
    methods: dict = {}
    for it in booked:
        m = it["assignment"].get("method")
        methods[m] = methods.get(m, 0) + 1
    out = {"procedure": run.spec.name, "label": run.spec.label, "dedicated": run.spec.dedicated, "status": status,
           "project_id": run.project_id, "sheets": [{"sheet_id": s, "label": run.record.sheet_label(s)} for s in run.sheets],
           "steps": run.steps, "quantities": q.get("rows") or [], "lines": q.get("lines") or [],
           "measured_without_shapes": run.measured_without_shapes, "per_room": run.per_room,
           "assigned_by": methods, "excluded": run.excluded, "decisions": run.decisions, "unresolved": unresolved,
           "reconcile": reconciled, "schedule_matched": getattr(run, "schedule_matched", None) or {},
           "door_model_line": getattr(run, "door_model_line", "") or "", "door_sources": getattr(run, "door_sources", None) or {}, "proposed_count": proposed_count, "revised": p["revised"],
           "decisions_raised": p["decisions"], "refused": run.refused, "errors": run.errors,
           "already_on_canvas": already, "scale_offers": run.scale_offers,
           "items": len(run.items), "elapsed_s": round(time.monotonic() - run.t0, 1),
           **({"suite": _suite(run)} if _suite(run) else {})}
    out["next_actions"] = next_actions(out)
    return out


def model_view(r: dict, limit: int) -> str | None:
    """The receipt as the Assistant reads it when the whole dict is over its allowance: the rendered reply (`text`) whole,
    every quantity row, the scale and where it came from, the counts and the next steps; the bulky parts (each step's
    facts, every item, per-room detail) stay in the run's result card. The generic sampler cut `text` at 500 characters
    and kept 4 of 7 quantity rows (UI run 2026-12-03, clinic A101 walls: the reply said the receipt "came back cut down"
    and never said where its 1/8" scale came from, though the receipt had both). None when it is not a receipt."""
    import json
    if not isinstance(r, dict) or not isinstance(r.get("steps"), list) or "procedure" not in r:
        return None
    rows = [{k: q.get(k) for k in ("code", "qty", "unit", "order_qty", "waste_pct", "squares", "items", "basis") if q.get(k) is not None}
            for q in r.get("quantities") or [] if isinstance(q, dict)]
    extra = [{k: q.get(k) for k in ("code", "what", "qty", "unit", "items") if q.get(k) is not None}
             for q in r.get("lines") or [] if isinstance(q, dict)]
    view = {k: r[k] for k in ("procedure", "label", "status", "sheets", "proposed_count", "revised", "already_on_canvas",
                              "decisions_raised", "suite", "joined") if k in r}
    view.update(scale=scale_lines(r), quantities=rows, lines=extra,
                open_items=len(r.get("unresolved") or []), questions=len(r.get("decisions") or []),
                refused=(r.get("refused") or [])[:10], errors=(r.get("errors") or [])[:10],
                next_actions=[a.get("text") for a in r.get("next_actions") or [] if isinstance(a, dict) and a.get("text")],
                text=r.get("text") or render(r),
                note="The whole receipt, in full: text is the reply to give, every quantity row and the scale are here. "
                     "Each step's detail and every item are on the run's result card.")
    def dump(v):
        return json.dumps(v, ensure_ascii=False, separators=(",", ":"), default=str)
    out = dump(view)
    if len(out) <= limit:
        return out
    # the text carries the same rows and scale as a table: keep it whole, drop the duplicated data first
    for key in ("lines", "quantities", "refused", "errors"):
        view.pop(key, None)
        view["only_in_text"] = [*view.get("only_in_text", []), key]
        out = dump(view)
        if len(out) <= limit:
            return out
    return None


def _sheet_list(r: dict) -> list[str]:
    return [s.get("sheet_id") for s in r.get("sheets") or [] if s.get("sheet_id")]


def _suite(run) -> str:
    """The suite screen the run's result opens: the doors and windows takeoff opens the Doors suite (the door schedule in
    the split, each door's swing on the plan; the Windows tab beside it), a plan model's read its own (Walls / Windows)."""
    if getattr(getattr(run, "spec", None), "name", "") == "doors_windows":
        return "doors"
    kind = getattr(run, "read_by_model", None) or ""
    # only the models with a panel of their own (walls, windows, floors): a catalogue model's finds are its conditions
    return kind if kind in ("walls", "windows", "floors") else ""


def next_actions(r: dict) -> list[dict]:
    """The run's next steps: `action` is what the app does on a click (frontend lib/assistantRun.js nextAction), `label`
    the button, `text` the sentence the reply ends with."""
    acts = []
    st = r.get("status")
    if st == "needs_scale":
        for o in r.get("scale_offers") or []:
            name = o.get("sheet") or o.get("sheet_id")
            acts.append({"action": "confirm_scale", "sheet_id": o.get("sheet_id"), "scale": o.get("label"), "label": o.get("label"),
                         "button": f"Use {o.get('label')} on {name}" + (f" ({o['view']})" if o.get("view") else ""),
                         "text": f"Set the scale of {name} to {o.get('label')}"})
        if not acts:
            sheet = next((u.get("sheet_id") for s in r.get("steps") or [] if s.get("step") == 2
                          for u in s.get("unresolved") or [] if u.get("sheet_id")), None)
            acts.append({"action": "calibrate", **({"sheet_id": sheet} if sheet else {}), "button": "Set the scale",
                         "text": "Set the sheet's scale on the canvas, then run it again"})
    if st == "still_running":
        acts.append({"action": "run_again", "button": "Check again", "text": "Check again in a few minutes to collect the result"})
    if st == "needs_model_ok":
        ask = _step(r, 4).get("facts") or {}
        est = ask.get("estimate_usd")
        # the launcher's confirm: one click runs it with the price the person saw as the cap (StartBody models_ok/max_usd)
        acts.append({"action": "approve_model", "button": (f"Run it: ${float(est):.2f}" if est is not None else "Go ahead"),
                     **({"estimate_usd": float(est)} if est is not None else {}), "title": ask.get("title") or "",
                     "text": "Say go ahead to run it"})
    if r.get("suite") and st in ("done", "none_proposed"):
        sheets = _sheet_list(r)
        acts.append({"action": "open_suite", "kind": r["suite"], **({"sheet_id": sheets[0]} if sheets else {}),
                     "button": f"Open the {r['suite'].capitalize()} panel",
                     "text": f"Open the {r['suite'].capitalize()} panel to check each find against the "
                             + {"walls": "wall types", "doors": "door schedule"}.get(r["suite"], "window schedule")})
    if st == "failed" and not r.get("joined"):
        acts.append({"action": "run_again", "button": "Try again", "text": "Try the takeoff again"})
    if r.get("decisions_raised"):
        n = int(r["decisions_raised"])
        acts.append({"action": "open_decisions", "button": f"Review {n} question{'s' if n != 1 else ''}",
                     "text": f"Answer {n} question{'s' if n != 1 else ''} in Decisions"})
    if r.get("proposed_count") or r.get("revised"):
        sheets = _sheet_list(r)
        acts.append({"action": "review_suggestions", **({"sheet_id": sheets[0]} if sheets else {}),
                     "button": "Review the suggestions",
                     "text": "Review the suggestions on the canvas and keep the ones that are right"})
    return acts


def scale_lines(r: dict) -> list[str]:
    """Each sheet's scale as the run used it, with where it came from and who confirmed it (step 2's "said"): '1/4" =
    1'-0", printed on A-101, confirmed by the Assistant'. Only scales this run set or relied on; none for a count that
    needed no scale."""
    by = (_step(r, 2).get("facts") or {}).get("by_sheet") or {}
    return [str(st["said"]) for st in by.values() if isinstance(st, dict) and st.get("said")]


def scale_rows(r: dict) -> list[dict]:
    """scale_lines per sheet, for the card: {sheet_id, said, auto} (auto: applied by itself from the printed scale, the
    card offers "change")."""
    by = (_step(r, 2).get("facts") or {}).get("by_sheet") or {}
    return [{"sheet_id": s, "said": str(st["said"]), "auto": bool(st.get("auto"))}
            for s, st in by.items() if isinstance(st, dict) and st.get("said")]


def _qty(v: float, unit: str) -> str:
    return f"{v:,.0f} {unit}" if abs(v) >= 10 or unit == "EA" else f"{v:,.1f} {unit}"


def _sheets(r: dict) -> str:
    rows = r.get("sheets") or []
    return ", ".join(s["label"] for s in rows[:8]) + (f" and {len(rows) - 8} more" if len(rows) > 8 else "")


def _step(r: dict, n: int) -> dict:
    return next((s for s in r.get("steps") or [] if s.get("step") == n), {})


def _n(n: int, one: str, many: str | None = None) -> str:
    return f"{n:,} {one if n == 1 else (many or one + 's')}"


# How an item found its condition, in the estimator's words (procedures.assign methods).
METHOD = {"room_tag": "room tag + finish schedule", "hatch": "hatch + legend", "callout": "callout on the plan",
          "symbol": "legend symbol", "mark": "schedule mark", "linetype": "legend line type",
          "legend_hatch": "wall-type legend hatch", "tool": "the takeoff tool", "single_code": "the trade's only code", "scope_key": "the plan's scope key"}

# The documents-vs-takeoff checks (procedures.reconcile), in the estimator's words.
RECONCILE = (("rows_without_quantity", "in the documents, nothing measured"),
             ("quantity_without_row", "measured, no schedule row or legend"),
             ("rooms_without_finish", "rooms with no code of this trade"),
             ("printed_vs_measured", "printed area differs from measured"),
             ("schedule_qty", "schedule quantity differs from the count"))


def door_source_lines(r: dict) -> list[str]:
    """Which source found the doors, and whether the Kentucky AI door model ran (said either way)."""
    out = []
    src = {k: v for k, v in (r.get("door_sources") or {}).items() if v}
    if src:
        out.append("Doors by source: " + ", ".join(f"{n} from the {k}" for k, n in src.items()))
    if r.get("door_model_line"):
        out.append(str(r["door_model_line"]).rstrip("."))
    return out


def schedule_matched_text(sm: dict) -> str:
    """"N of M doors matched to door schedule rows": only a run where nothing matched may say none did."""
    n, m = int(sm.get("matched") or 0), int(sm.get("of") or 0)
    return (f"{n} of {m} door{'' if m == 1 else 's'} matched to door schedule rows" if n
            else f"none of the {m} door{'' if m == 1 else 's'} matched a door schedule row")


def _not_saved(r: dict) -> tuple[int, list[tuple[str, int]]]:
    """Items a save refused or a step failed on: one plain reason per distinct cause, with a count, never the raw
    server text per item."""
    bad = (r.get("refused") or []) + (r.get("errors") or [])
    reasons: dict = {}
    for b in bad:
        why = str(b.get("why") or "it could not be saved")
        # a tool error reads "<tool>: <status> <METHOD> <path> — <server's reason>": the reason is the cause, the
        # route is not (live 12-04: "propose_candidates: 422 POST …/propose" hid why every pipe run went unsaved)
        if " — " in why:
            head, _, reason = why.partition(" — ")
            why = f"{head.split(':')[0]}: {reason}" if reason.strip() else head
        why = why.split(". ")[0].strip().rstrip(".")
        reasons[why] = reasons.get(why, 0) + 1
    return len(bad), list(reasons.items())[:3]


def _open_rows(r: dict) -> list[dict]:
    """What the run leaves open, one row per distinct reason (a per-place transition row folds into its summary)."""
    unr = [u for u in r.get("unresolved") or [] if u.get("why")]
    if any(u.get("kind") == "transition" for u in unr):
        unr = [u for u in unr if u.get("kind") != "transition_withheld"]
    seen, keep = set(), []
    for u in unr:
        if u["why"] not in seen:
            seen.add(u["why"])
            keep.append(u)
    return keep


def render(r: dict) -> str:
    label = r.get("label") or r.get("procedure") or "takeoff"
    st = r.get("status")
    if st == "unknown_trade":
        err = (r.get("errors") or [{}])[0]
        known = str(err.get("known") or "").split(", or ")[0].replace("_", " ")
        return err.get("why", "There is no AI takeoff for that trade yet.") + (f" Trades with one: {known}." if known else "")
    if r.get("joined"):
        return (f"The {label} takeoff is already running for this project (started {r.get('started_s_ago', 0):.0f} s ago). "
                "Nothing new was started; ask again when it finishes and the answer comes from that run.")
    lines = []
    s1 = _step(r, 1)
    for row in (s1.get("facts") or {}).get("sheets") or []:
        if row.get("why"):
            lines.append(f"_{row['why'][0].upper()}{row['why'][1:]}._")
    for row in (s1.get("facts") or {}).get("rejected") or []:
        lines.append(f"_{row.get('label') or row.get('sheet')} was not used: {row['why']}._")
    if st == "failed" and not r.get("sheets"):
        why = next((u.get("why") for u in s1.get("unresolved") or []), None) or \
            next((e.get("why") for e in r.get("errors") or []), "it could not start")
        return "\n".join(lines + [f"The {label} takeoff did not run: {why}."])
    where = _sheets(r)
    if st == "needs_scale":
        miss = [u for u in _step(r, 2).get("unresolved") or [] if u.get("kind") != "scales_needed"]
        names = ", ".join(u.get("label") or u.get("sheet_id") for u in miss) or where
        asked = next((u.get("why") for u in _step(r, 2).get("unresolved") or [] if u.get("kind") == "scales_needed"), "")
        if asked:
            return "\n".join(lines + [f"The {label} takeoff did not run. {asked}. "
                                      + ("Pick each one below (one click each) and run it again." if r.get("scale_offers")
                                         else "Set each on the canvas and run it again. Nothing was measured or guessed.")])
        return "\n".join(lines + [f"The {label} takeoff did not run: {names} has no confirmed scale yet. "
                                  + ("Confirm the printed scale (button below) and run it again." if r.get("scale_offers")
                                     else "Set the scale on the canvas and run it again. Nothing was measured or guessed.")])
    if st == "needs_model_ok":
        ask = (_step(r, 4).get("facts") or {})
        cost = (f"${ask['estimate_usd']:.2f} ({ask.get('sheets')} sheet(s) at ${float(ask['price_usd']):.2f})"
                if ask.get("estimate_usd") is not None else "billed per sheet")
        return "\n".join(lines + [f"The {label} takeoff on {where} reads the plans with your company's **{ask.get('title')}**: "
                                  f"{cost}. Nothing has run or been charged yet. Say go ahead to run it."])
    if st == "still_running":
        return "\n".join(lines + [f"The {label} takeoff on {where} is **still reading** (a first read of these sheets). "
                                  "It keeps running on the server; nothing is counted or suggested from it yet, so there is "
                                  "no partial number to give. Check again in a few minutes."])
    if st == "stopped":
        done = [s["name"] for s in r.get("steps") or []]
        return "\n".join(lines + [f"Stopped. The {label} takeoff ended after {', '.join(done) or 'no step'}; anything "
                                  "already suggested stays on the canvas for your review."])
    n = int(r.get("proposed_count") or 0)
    head = (f"**{label[0].upper()}{label[1:]}** on {where}: " +
            (f"{_n(n, 'suggestion')} added for your review" if n else "nothing new suggested")
            + (f", {r['revised']} moved to their condition" if r.get("revised") else "")
            + (f", {r['already_on_canvas']} already on the canvas" if r.get("already_on_canvas") else "") + ".")
    lines.append(head)
    # the walls takeoff's existing-to-remain walls: drawn, never priced (owner option A 2026-12-04), said in the reply
    notes4 = (_step(r, 4).get("facts") or {}).get("notes") or []
    lines += [f"{_plain(x)}." for x in notes4 if "existing-to-remain" in str(x)][:1]
    lines += [f"{_plain(x)}." for x in (_step(r, 4).get("facts") or {}).get("notes") or [] if "probably not a wall" in str(x)][:1]
    # runs the documents call a fur-down / soffit: booked under their own priced framing condition, said in the reply
    lines += [f"{_plain(x).rstrip('.')}." for x in notes4 if "'Fur-down / soffit framing'" in str(x)][:2]
    # a re-run that reused the stored model read says so, and a wall under two conditions is named (punch list 2026-12-04)
    lines += [f"{_plain(x)}." for x in notes4 if "nothing charged" in str(x) or "Read fresh as you asked" in str(x)][:1]
    lines += [f"{_plain(x)}." for x in notes4 if "double count" in str(x) or "existing condition wins" in str(x)][:3]
    said = scale_lines(r)
    if said:
        lines.append("Scale: " + "; ".join(said) + ".")
    rows = r.get("quantities") or []
    extra = r.get("lines") or []
    if rows or extra:
        lines += ["", "| Condition | Quantity | Order qty | Items | Notes |", "|---|---:|---:|---:|---|"]
        for q in rows:
            order = _qty(q["order_qty"], q["unit"]) + f" ({q.get('waste_pct', 0):g}% waste)" if q.get("order_qty") is not None else ""
            if q.get("squares"):
                order += f", {q['squares']:g} sq"
            lines.append(f"| {q.get('code') or 'unnamed'} | {_qty(q['qty'], q['unit'])} | {order} | {q['items']} | "
                         f"{'; '.join(q.get('basis') or []) or 'as measured'} |")
        for q in extra:
            lines.append(f"| {q.get('code')} ({q.get('what')}) | {_qty(q['qty'], q['unit'])} | | {q.get('items', 0)} | "
                         f"{'; '.join(q.get('basis') or [])} |")
    for kind, row in (r.get("measured_without_shapes") or {}).items():
        lines.append(f"- {kind}: {_qty(row['sf'], 'SF')} measured, not drawn")
    by = r.get("assigned_by") or {}
    if by:
        lines += ["", "Matched to a condition by " + ", ".join(f"{METHOD.get(k, str(k).replace('_', ' '))} {v}"
                                                             for k, v in sorted(by.items(), key=lambda kv: -kv[1])) + "."]
    exc = r.get("excluded") or []
    if exc:
        sf = sum(float((e.get("qty") or {}).get("sf") or 0) for e in exc)
        why = exc[0].get("scope_key") or exc[0].get("why")
        lines.append(f"Left out as outside the scope: {_n(len(exc), 'area')}" + (f", {_qty(sf, 'SF')}" if sf else "")
                     + f" ({why}).")
    per_room = r.get("per_room") or {}
    if per_room:
        top = sorted(per_room.items(), key=lambda kv: -sum(kv[1].values()))[:8]
        lines.append("Per room: " + "; ".join(f"{room}: " + ", ".join(f"{n} {c}" for c, n in codes.items())
                                               for room, codes in top) + ("; …" if len(per_room) > 8 else ""))
    dec = r.get("decisions") or []
    if dec:
        raised = int(r.get("decisions_raised") or 0)
        lines += ["", f"**{_n(len(dec), 'question')} for you**" + (f", {raised} in Decisions" if raised else "") + ":"]
        groups: dict = {}
        for d in dec:
            groups.setdefault(d["kind"], []).append(d)
        for kind, ds in groups.items():
            lines.append(f"- {len(ds)} × {_plain(ds[0]['why'])}" + (f" (e.g. {_plain(ds[0]['title'])})" if len(ds) > 1 else f": {_plain(ds[0]['title'])}"))
    rec = r.get("reconcile") or {}
    rec_lines = []
    for key, text in RECONCILE:
        rows_ = rec.get(key) or []
        if rows_:
            names_ = ", ".join(str(x.get("code") or x.get("room") or x.get("condition")) for x in rows_[:8])
            rec_lines.append(f"- {text}: {len(rows_)} ({names_}{', …' if len(rows_) > 8 else ''})")
    sm = r.get("schedule_matched") or {}
    if sm.get("of"):
        rec_lines.insert(0, f"- {schedule_matched_text(sm)}")
    for k, line in enumerate(door_source_lines(r)):
        rec_lines.insert(k, f"- {line}")
    if rec_lines:
        lines += ["", "Checked against the documents:"] + rec_lines
    keep = _open_rows(r)
    if keep:
        lines += ["", "Still open:"] + [f"- {_plain(u['why'])}" for u in keep[:8]] + ([f"- … {len(keep) - 8} more"] if len(keep) > 8 else [])
    count, reasons = _not_saved(r)
    if count:
        lines += ["", f"**{_n(count, 'item')} {'was' if count == 1 else 'were'} not saved** (a save problem, not something "
                      "missing from the drawings):"]
        lines += [f"- {why}" + (f" ({n}×)" if n > 1 else "") for why, n in reasons]
    acts = r.get("next_actions") or []
    if acts:
        lines += ["", "Next: " + "; ".join(a["text"] for a in acts) + "."]
    return "\n".join(lines).strip()


# ── the result card ─────────────────────────────────────────────────────────

_INTERNAL = re.compile(r"\b(pencil|procedure|receipt|the record|record links?|agent:mcp)\b", re.I)


def _plain(text) -> str:
    """One line of card copy: whitespace folded, bounded, and never an internal word (they are rephrased upstream; this
    is the belt that keeps a stray one out of the card)."""
    t = " ".join(str(text or "").split())[:300]
    return _INTERNAL.sub(lambda m: {"pencil": "suggestion", "procedure": "takeoff", "receipt": "result",
                                    "agent:mcp": "OpenTakeoff"}.get(m.group(0).lower(), "the documents"), t)


def _box(at):
    """A region on the sheet (page fractions) from a box or a point (a point gets a small box around it)."""
    if not isinstance(at, (list, tuple)) or not all(isinstance(v, (int, float)) for v in at):
        return None
    if len(at) == 4:
        return [round(float(v), 4) for v in at]
    if len(at) == 2:
        x, y = float(at[0]), float(at[1])
        return [round(max(0.0, x - .015), 4), round(max(0.0, y - .015), 4), round(min(1.0, x + .015), 4), round(min(1.0, y + .015), 4)]
    return None


def _sheet_label(r: dict, sheet_id) -> str:
    return next((s.get("label") for s in r.get("sheets") or [] if s.get("sheet_id") == sheet_id), "") or \
        str(sheet_id or "").replace(".pdf", "")


def _cap(t: str) -> str:
    return t[:1].upper() + t[1:]


def _open_groups(r: dict) -> list[dict]:
    """What the run leaves open, one item per reason, each with every spot it sits on (a transition's places fold into
    its pair's line; the same kept-shape note on three rooms is one item with three spots)."""
    groups: dict = {}
    for k, u in enumerate(r.get("unresolved") or []):
        if not u.get("why"):
            continue
        kind = str(u.get("kind") or "open")
        key = ("transition", u.get("pair")) if kind.startswith("transition") and u.get("pair") else (kind, u["why"])
        g = groups.setdefault(key, {"kind": "transition" if key[0] == "transition" else kind, "text": "", "fallback": "",
                                    "spots": [], "shape_ids": [], "count": 0, "first": k})
        if kind == "transition_withheld":
            g["fallback"] = g["fallback"] or u["why"]
        else:
            g["text"] = g["text"] or u["why"]
            g["count"] += 1
        box = _box(u.get("at"))
        if u.get("sheet_id") and box and len(g["spots"]) < 40:
            g["spots"].append({"sheet_id": u["sheet_id"], "sheet_label": _sheet_label(r, u["sheet_id"]), "at": box})
        if u.get("shape_id"):
            g["shape_ids"].append(u["shape_id"])
    out = []
    for key, g in groups.items():
        text = _cap(_plain(g["text"] or g["fallback"]))
        if g["count"] > 1 and g["kind"] != "transition":
            text = f"{text} ({g['count']}×)"
        first = g["spots"][0] if g["spots"] else {}
        out.append({"id": f"open:{g['kind']}:{g['first']}", "kind": g["kind"], "text": text,
                    "sheet_id": first.get("sheet_id", ""), "sheet_label": first.get("sheet_label", ""), "at": first.get("at"),
                    "spots": g["spots"], **({"shape_ids": g["shape_ids"][:40]} if g["shape_ids"] else {})})
    return out


def view(r: dict) -> dict:
    """The receipt as the run's result card reads it. Every number is the receipt's own; the card adds the live
    kept / suggested split per condition from the canvas (GET /ai-takeoff/tally)."""
    label = r.get("label") or r.get("procedure") or "takeoff"
    st = r.get("status") or "failed"
    sheets = [{"sheet_id": s.get("sheet_id"), "label": s.get("label") or s.get("sheet_id")} for s in r.get("sheets") or []]
    rows = []
    for q in (r.get("quantities") or [])[:MAX_ROWS]:
        rows.append({"code": q.get("code") or "unnamed", "condition_id": q.get("condition_id") or "", "unit": q.get("unit"),
                     "qty": q.get("qty"), "order_qty": q.get("order_qty"), "waste_pct": q.get("waste_pct"),
                     "items": q.get("items"), "notes": [_plain(b) for b in q.get("basis") or []][:3]})
    for q in (r.get("lines") or [])[:MAX_ROWS]:
        rows.append({"code": q.get("code"), "what": q.get("what"), "condition_id": q.get("condition_id") or "",
                     "unit": q.get("unit"), "qty": q.get("qty"), "items": q.get("items", 0),
                     "notes": [_plain(b) for b in q.get("basis") or []][:3]})
    open_items = []
    for k, d in enumerate(r.get("decisions") or []):
        box = _box(d.get("at"))
        open_items.append({"id": f"question:{d.get('item') or k}", "kind": "question", "text": _plain(d.get("title")),
                           "why": _plain(d.get("why")), "sheet_id": d.get("sheet_id") or "",
                           "sheet_label": _sheet_label(r, d.get("sheet_id")), "at": box,
                           "spots": [{"sheet_id": d["sheet_id"], "sheet_label": _sheet_label(r, d["sheet_id"]), "at": box}]
                                    if d.get("sheet_id") and box else [],
                           **({"question_id": d["question_id"]} if d.get("question_id") else {}),
                           **({"shape_id": d["shape_id"]} if d.get("shape_id") else {}),
                           "options": [_plain(o.get("label")) for o in d.get("options") or [] if o.get("label")][:6]})
    open_items += _open_groups(r)
    # why the measure found nothing (no detector for the trade, nothing drawn, no scheduled marks): on the card, not only
    # in the receipt's steps (real-set check 2026-11-21: a concrete run on a blank project said "Nothing new suggested")
    measure_notes = [_plain(x) for x in (_step(r, 4).get("facts") or {}).get("notes") or [] if x]
    for k, note in enumerate(measure_notes[:8]):
        open_items.append({"id": f"open:measure:{k}", "kind": "measure", "text": _cap(note), "sheet_id": "", "sheet_label": "",
                           "at": None, "spots": []})
    count, reasons = _not_saved(r)
    rec = r.get("reconcile") or {}
    checks = [{"kind": key, "text": text, "count": len(rec.get(key) or []),
               "names": [str(x.get("code") or x.get("room") or x.get("condition")) for x in (rec.get(key) or [])[:8]]}
              for key, text in RECONCILE if rec.get(key)]
    for k, line in enumerate(door_source_lines(r)):
        checks.insert(k, {"kind": "door_source", "text": line, "count": 0, "names": []})
    sm = r.get("schedule_matched") or {}
    if sm.get("of"):
        checks.insert(0, {"kind": "schedule_matched", "text": schedule_matched_text(sm), "count": int(sm.get("matched") or 0),
                          "names": []})
    n = int(r.get("proposed_count") or 0)
    summary = (f"{_n(n, 'suggestion')} added for your review" if n else "Nothing new suggested") + \
        (f", {r['revised']} moved to their condition" if r.get("revised") else "") + \
        (f", {r['already_on_canvas']} already on the canvas" if r.get("already_on_canvas") else "")
    measure = _step(r, 4)
    if st == "none_proposed" and not n and not r.get("already_on_canvas") and measure.get("status") == "nothing_measured":
        # it looked and found nothing: said as such, never read as "everything is already on the canvas"
        tools = sorted({t.get("tool") for t in (measure.get("facts") or {}).get("tools") or [] if t.get("tool")})
        summary = ("Looked and found nothing on these sheets" + (f" ({', '.join(tools)})" if tools else "")
                   + ". Nothing was guessed.")
    if not n and not r.get("already_on_canvas") and measure_notes and st in ("done", "none_proposed"):
        summary = f"Nothing measured: {_plain(measure_notes[0])}"
    if st == "needs_scale":
        summary = "Not run yet: a sheet has no confirmed scale. Nothing was measured or guessed."
    elif st == "still_running":
        summary = "Still reading these sheets on the server. Nothing is counted yet."
    elif st == "needs_model_ok":
        summary = "Waiting for your go-ahead to run your company's model on these sheets. Nothing is charged yet."
    elif st == "stopped":
        summary = "Stopped. Anything already suggested stays on the canvas for your review."
    elif st == "failed":
        why = next((u.get("why") for u in _step(r, 1).get("unresolved") or []), None) or \
            next((e.get("why") for e in r.get("errors") or []), "it could not start")
        summary = f"The takeoff did not finish: {_plain(why)}."
    elif r.get("joined"):
        summary = "This takeoff is already running; its result comes from that run."
    rejected = [{"sheet_id": x.get("sheet"), "label": x.get("label") or x.get("sheet"), "why": _plain(x.get("why"))}
                for x in (_step(r, 1).get("facts") or {}).get("rejected") or []]
    return {"trade": r.get("procedure") or "", "label": _cap(str(label)), "status": st, "summary": summary, "sheets": sheets,
            "rejected_sheets": rejected, "conditions": rows, "open_items": open_items[:MAX_OPEN_ITEMS],
            "open_count": len(open_items),
            "questions": {"raised": int(r.get("decisions_raised") or 0),
                          "ids": [d["question_id"] for d in r.get("decisions") or [] if d.get("question_id")][:MAX_OPEN_ITEMS]},
            "checks": checks, "not_saved": {"count": count, "reasons": [{"why": _plain(w), "count": c} for w, c in reasons]},
            "measured_without_shapes": [{"kind": k, "sf": v.get("sf")} for k, v in (r.get("measured_without_shapes") or {}).items()],
            "matched_by": [{"how": METHOD.get(k, str(k).replace("_", " ")), "count": v}
                           for k, v in sorted((r.get("assigned_by") or {}).items(), key=lambda kv: -kv[1])],
            "proposed_count": n, "revised": int(r.get("revised") or 0), "already_on_canvas": int(r.get("already_on_canvas") or 0),
            "scale_offers": [{k: o.get(k) for k in ("sheet_id", "sheet", "label", "why", "view")} for o in r.get("scale_offers") or []][:12],
            "next_actions": [{k: v for k, v in a.items() if k in ("action", "kind", "button", "text", "sheet_id", "scale")}
                             for a in r.get("next_actions") or []],
            "scales": scale_lines(r), "scale_rows": scale_rows(r), "elapsed_s": r.get("elapsed_s")}
