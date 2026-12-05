"""One engine, eight fixed steps, every trade (docs/plans/2026-10-27-project-record.md, "Trade procedures"):

  1 sheets      from the record by discipline, sheet type, level and title; named sheets honoured when valid, else the
                sheet on screen when valid for the trade, else the levels the ask names. A launcher run (strict_sheets)
                runs on exactly the sheets the person chose: no level-twin swap, no fallback pick
  2 scale      from the record / canvas; unconfirmed -> stop with the one-click scale offer, never a guess
  3 scope       the trade's codes from schedule rows, legend entries and specs; conditions in its work package
  4 measure     the trade's own server tool or model (procedures.measure): the only step that reads drawings
  5 assign      each item to a condition through record links (procedures.assign); anything else is a decision
  6 quantities  units, deductions, slope, faces, laps, volume, waste, base / transitions, counts per room
  7 reconcile   rows with no quantity, quantities with no row, rooms with no finish, printed vs measured
  8 propose     pencil proposals and reassignments, decisions raised, the record refreshed; the receipt

Every step leaves {step, name, status, facts, sources, unresolved} in the receipt. Stop is honoured between steps (and
between a step's calls); a measure still running past the wait cap ends the run as still_running, honestly. One run
per (project, trade, sheet set) at a time."""
from __future__ import annotations

import logging
import re
import threading
import time

from project_record.schema import canonical

from . import assign as assign_mod, measure as measure_mod, quantities, reconcile as reconcile_mod, receipt as receipt_mod
from .record_view import RecordView
from .spec import TradeSpec

log = logging.getLogger("spline.procedures")

MAX_SHEETS = 12
MAX_DECISIONS = 25
PROPOSE_BATCH = 200
REVISE_BATCH = 100
_ACTIVE: dict = {}
_ACTIVE_GUARD = threading.Lock()


class Stopped(Exception):
    pass


class Run:
    def __init__(self, project_id: str, spec: TradeSpec, platform, options: dict, asked: list[str]):
        self.project_id, self.spec, self.platform, self.options = project_id, spec, platform, options
        self.asked = [s for s in asked or [] if isinstance(s, str) and s]
        self.steps: list = []
        self.errors: list = []
        self.refused: list = []
        self.tool_results: list = []
        self.tool_needs: list = []
        self.measure_notes: list = []
        self.quantity_notes: list = []
        self.withheld: list = []
        self.unassigned_networks: list = []
        self.measured_without_shapes: dict = {}
        self.unresolved: list = []
        self.decisions: list = []
        self.excluded: list = []
        self.per_room: dict = {}
        self.items: list = []
        self.sheets: list = []
        self.scope: dict = {}
        self.scale_offers: list = []
        self.proposed = {"shapes": 0, "revised": 0, "candidates": 0, "lines": 0, "decisions": 0}
        self.wait_s = float(options.get("wait_s", measure_mod.WAIT_S))
        self.poll_s = float(options.get("poll_s", measure_mod.POLL_S))
        self.record = RecordView(None)
        self._ann = None
        self._swatches: dict = {}
        self._callouts: dict = {}
        self.t0 = time.monotonic()

    # ── plumbing ─────────────────────────────────────────────────────────

    def stopped(self) -> bool:
        fn = self.options.get("should_stop")
        try:
            return bool(fn and fn())
        except Exception:   # noqa: BLE001
            return False

    def progress(self, stage, **kw):
        fn = self.options.get("on_progress")
        if fn:
            try:
                fn({"stage": stage, "s": round(time.monotonic() - self.t0, 1), **kw})
            except Exception:   # noqa: BLE001 - progress is a courtesy
                pass

    def canvas(self, fresh: bool = False) -> dict:
        if self._ann is None or fresh:
            self._ann = self.platform.canvas() or {}
        return self._ann

    def condition(self, cid) -> dict | None:
        """The canvas condition; one not in the cached canvas is looked up again on a fresh read: the trade tools create
        their own conditions during the run (live 2026-10-29, demo doors: doors_windows_takeoff's DR- conditions were
        missing from the canvas cached before the measure, and all 26 markers it had assigned were raised as decisions)."""
        def find(ann):
            return next((c for c in ann.get("conditions") or [] if isinstance(c, dict) and c.get("id") == cid), None)
        return find(self.canvas()) or (find(self.canvas(fresh=True)) if cid else None)

    def condition_is_trade(self, cond: dict) -> bool:
        trade = str(cond.get("trade") or "").strip().lower()
        want = self.spec.condition_trade
        if not want:            # flooring: a condition with no trade is a flooring one (document-built)
            return trade in ("", "flooring")
        if trade == want or trade in self.spec.also_trades:
            return True
        return bool(trade) and trade == self.spec.package_trade

    # ── scope questions (assign / measure / quantities ask these) ────────

    def in_scope(self, code_id) -> bool:
        return code_id in self.scope

    def scope_codes(self) -> list[dict]:
        return list(self.scope.values())

    def scope_code_for(self, text) -> dict | None:
        k = canonical(text)
        if not k:
            return None
        for c in self.scope.values():
            if canonical(c["label"]) == k or c["key"] == k or k in c.get("aliases", ()):
                return self.record.get(c["id"])
        return None

    def scope_legends(self, kinds=()) -> list[dict]:
        out = []
        for c in self.scope.values():
            for lid in c.get("legends") or []:
                lg = self.record.get(lid)
                if lg and (not kinds or (lg.get("facts") or {}).get("kind") in kinds):
                    out.append(lg)
        for lg in self.record.legends(self.spec.legend_kinds, self.spec.legend_title) if self.spec.legend_kinds else []:
            if lg not in out and (not kinds or (lg.get("facts") or {}).get("kind") in kinds) and self._legend_in_scope(lg):
                out.append(lg)
        return out

    def _legend_in_scope(self, lg) -> bool:
        f = lg.get("facts") or {}
        text = f"{f.get('code') or ''} {f.get('description') or ''}"
        if self.spec.code_not and re.search(self.spec.code_not, text, re.I):
            return False
        return not self.spec.code_words or bool(re.search(self.spec.code_words, text, re.I)) or bool(self.spec.legend_title)

    def code_of_legend(self, lg) -> dict | None:
        for lk, other in self.record.linked(lg["id"], "defined_by", direction="in"):
            if other["kind"] == "code" and other["id"] in self.scope:
                return other
        return self.scope_code_for((lg.get("facts") or {}).get("code"))

    def code_text(self, code_id) -> str:
        c = self.record.get(code_id or "")
        return self.record.code_text(c) if c else ""

    def row_dims(self, code_id) -> tuple:
        for r in self.record.code_rows(code_id):
            cells = (r.get("facts") or {}).get("cells") or {}
            w = next((quantities.feet(v) for k, v in cells.items() if re.search(r"\bWIDTH\b|\bW\b", k, re.I)), None)
            h = next((quantities.feet(v) for k, v in cells.items() if re.search(r"\bHEIGHT\b|\bH\b|\bHT\b", k, re.I)), None)
            if not (w and h):
                size = next((v for k, v in cells.items() if re.search(r"\bSIZE\b", k, re.I)), "")
                dims = re.findall(r"\d{1,2}\s*'\s*-?\s*\d{0,2}\s*\"?", str(size))
                if len(dims) >= 2:
                    w, h = quantities.feet(dims[0]), quantities.feet(dims[1])
            if w and h:
                return w, h
        return None, None

    def has_swatches(self, sheet) -> bool:
        if sheet not in self._swatches:
            rows = self.record.legends_on(sheet, ("hatch", "ceiling", "scope")) + self.record.scope_keys_on(sheet)
            self._swatches[sheet] = any(((e.get("facts") or {}).get("swatch") or {}).get("signature") for e in rows) \
                or bool(self.options.get("hatch_everywhere"))
        return self._swatches[sheet]

    def callouts(self, sheet) -> list:
        if sheet not in self._callouts:
            try:
                self._callouts[sheet] = self.platform.callouts(sheet) or []
            except Exception:   # noqa: BLE001
                self._callouts[sheet] = []
        return self._callouts[sheet]

    def waste_pct(self, condition_id) -> tuple[float, str]:
        cond = self.condition(condition_id) if condition_id else None
        if cond:
            import waste_rules
            row = waste_rules.primary_row(cond.get("buildup") or [], cond.get("flooring_type") or "")
            if isinstance(row, dict) and row.get("waste_pct") is not None:
                # a buildup row stores waste as a FRACTION (0.05); the run carries a PERCENT, as the company rung is
                return round(float(row["waste_pct"]) * 100.0, 6), str(row.get("waste_src") or "condition")
        return float(self.platform.company_waste_pct() or 0.0), "company default"

    def room_polygons(self, sheets) -> list[dict]:
        """Floor outlines on these sheets named by the room tag inside them (the record's tag positions)."""
        from shapely.geometry import Point, Polygon
        out = []
        for s in self.canvas(fresh=True).get("shapes") or []:
            if not isinstance(s, dict) or s.get("sheet_id") not in sheets or s.get("measure_role") != "floor_area" \
                    or len(s.get("verts_norm") or []) < 3:
                continue
            try:
                poly = Polygon([tuple(v) for v in s["verts_norm"]]).buffer(0)
            except Exception:   # noqa: BLE001
                continue
            tags = [r["key"] for r, b in self.record.rooms_on(s["sheet_id"])
                    if poly.contains(Point((b[0] + b[2]) / 2, (b[1] + b[3]) / 2))]
            out.append({"sheet_id": s["sheet_id"], "room": "/".join(sorted(set(tags))) or s.get("label") or s["id"],
                        "verts": s["verts_norm"]})
        return out

    def sheets_with_items(self) -> list[str]:
        have = {it["sheet_id"] for it in self.items if (it.get("assignment") or {}).get("status") == "booked"}
        return [s for s in self.sheets if s in have] or ([s for s in self.sheets] if have else [])

    # ── steps ────────────────────────────────────────────────────────────

    def step(self, n: int, name: str, status: str, facts=None, sources=None, unresolved=None):
        row = {"step": n, "name": name, "status": status, "facts": facts or {}, "sources": sources or [],
               "unresolved": unresolved or []}
        self.steps.append(row)
        self.progress(name, state="done", status=status)
        return row


def _rx(p):
    return re.compile(p, re.I) if p else None


_MEP_DISCIPLINES = frozenset({"plumbing", "mechanical", "electrical", "fire_protection", "telecommunications"})


def sheet_ok(spec: TradeSpec, sheet: dict, asked: bool = False) -> tuple[bool, str]:
    """asked: the person picked this sheet. A picked sheet whose titles could not be read at all (a scan, a redacted or
    title-less sheet) is theirs to call, not refused for a title nobody could read (Kamai AEC-Geometric-Bench sheets,
    2026-10-31: "its titles (no title read) do not name a floor finishes sheet", the turn came back empty), whatever its
    sheet number suggests. A picked sheet whose titles name something else is still refused."""
    f = sheet.get("facts") or {}
    titles = RecordView.titles(sheet)
    any_, not_ = _rx(spec.title_any), _rx(spec.title_not)
    good = [t for t in titles if (any_ is None or any_.search(t)) and not (not_ and not_.search(t))]
    if asked and not titles:
        # nothing on the sheet says what it is: a discipline or type here is a guess from the sheet number alone (Kamai
        # bench sheet_09, 2026-11-01: "H-1" read as hazardous materials, the person's floor plan refused, 0 proposed)
        return True, ""
    disc = f.get("discipline") or ""
    if spec.disciplines and disc and disc not in spec.disciplines:
        return False, f"its discipline is {disc.replace('_', ' ')}, not {' / '.join(d.replace('_', ' ') for d in spec.disciplines)}"
    # a record built before c17 typed a finish plan numbered A6xx by its digit alone: its view titles decide here too
    from project_record.sheets import sheet_type
    stype = sheet_type(f.get("sheet_type") or "", *titles) if f.get("sheet_type") else ""
    digit_only = (disc in _MEP_DISCIPLINES and stype in ("elevations", "sections", "large_scale_views")
                  and not any(re.search(r"\b(?:ELEVATIONS?|SECTIONS?|DETAILS?|ENLARGED|ISOMETRIC|RISER)\b", t, re.I)
                              for t in titles))
    if spec.sheet_types and stype and stype not in spec.sheet_types and not digit_only:
        # an MEP sheet typed by its number's digit alone (a plumbing plan 'PLUMBING WASTE AND VENT PLAN' read as elevations,
        # live 2026-12-04): MEP offices number plans 1-2-3, nothing on the sheet says it is not a plan
        kind = stype.replace('_', ' ')
        why = f"it is {'an' if kind[:1] in 'aeiou' else 'a'} {kind} sheet, not {' / '.join(t.replace('_', ' ') for t in spec.sheet_types)}"
        if stype == "elevations" and "wall" in spec.families:
            # the wall faces drawn on interior elevations are measured there, by elevation_wall_area (live 2026-11-06)
            why += "; its wall faces are measured with elevation_wall_area, not this room-by-room procedure"
        return False, why
    if (any_ or not_) and not good and disc in _MEP_DISCIPLINES and titles and all(
            re.fullmatch(r"\s*(?:PLUMBING|MECHANICAL|ELECTRICAL|HVAC|FIRE\s+PROTECTION|POWER|LIGHTING)\s*", t, re.I) for t in titles):
        return True, ""     # the title read is only the discipline word (a plumbing plan "PLUMBING"): nothing says it is not a plan
    if (any_ or not_) and not good:
        if asked and not (not_ and any(not_.search(t) for t in titles)):
            # a picked sheet whose title is only something that does not say what it is (Kamai bench sheet_14, 2026-11-01:
            # the title read was "Unit-B", a label inside the plan) runs; one whose title names what it is not still doesn't
            return True, ""
        shown = "; ".join(titles[:2]) or "no title read"
        return False, f"its titles ({shown}) do not name a {spec.label} sheet"
    return True, ""


def select_sheets(run) -> None:
    spec, rec = run.spec, run.record
    pref = _rx(spec.prefer)
    current = rec.sheets()
    passing = [s for s in current if sheet_ok(spec, s)[0]]
    used = set()
    for c in run.scope.values() if run.scope else []:
        used |= c["sheets"]

    def rank(s):
        return (0 if pref and any(pref.search(t) for t in RecordView.titles(s)) else 1, 0 if s["key"] in used else 1,
                s["facts"].get("number") or "~")
    passing.sort(key=rank)
    if spec.one_per_level:
        by_level: dict = {}
        for s in passing:
            by_level.setdefault(tuple(s["facts"].get("levels") or ()) or ("?", s["key"]), []).append(s)
        kept = []
        for group in by_level.values():
            preferred = [s for s in group if pref and any(pref.search(t) for t in RecordView.titles(s))]
            kept += preferred or group
        passing = sorted(kept, key=rank)
    chosen, rejected, why = [], [], {}
    # the AI takeoff launcher (ai_takeoff_api): the person chose these sheets on screen, so the run never swaps one for
    # its level twin or falls back to the record's own pick; a chosen sheet that is not one for the trade is rejected
    strict = bool(run.options.get("strict_sheets")) and bool(run.asked)
    if run.asked:
        for key in run.asked:
            s = rec.sheet(key)
            if s is None:
                rejected.append({"sheet": key, "why": "this plan set has no such sheet"})
                continue
            ok, reason = sheet_ok(spec, s, asked=True)
            if s["facts"].get("superseded_by"):
                ok, reason = False, f"it is superseded by {s['facts']['superseded_by']}"
            if not ok:
                rejected.append({"sheet": s["key"], "label": s["facts"].get("number") or s["key"], "why": reason})
                continue
            if not strict and spec.one_per_level and pref and not any(pref.search(t) for t in RecordView.titles(s)):
                twin = next((p for p in passing if p["key"] != s["key"] and set(p["facts"].get("levels") or ())
                             == set(s["facts"].get("levels") or ()) and p["facts"].get("levels")
                             and any(pref.search(t) for t in RecordView.titles(p))), None)
                if twin is not None:
                    why[twin["key"]] = (f"asked for {s['facts'].get('number') or s['key']}; the {spec.label} of that level "
                                        f"are defined on {twin['facts'].get('number') or twin['key']} "
                                        f"({'; '.join(RecordView.titles(twin)[:1])})")
                    s = twin
            if s["key"] not in [c["key"] for c in chosen]:
                chosen.append(s)
    screen = str(run.options.get("screen_sheet") or "")
    if not chosen and screen and not strict:
        # the sheet on screen, when it is one for this trade (the person is looking at it); else silently the record's
        # pick: an architectural sheet on screen is no reason to reject a plumbing count
        s = rec.sheet(screen)
        if s is not None and sheet_ok(spec, s)[0] and not s["facts"].get("superseded_by"):
            chosen.append(s)
            why[s["key"]] = f"the sheet on screen ({s['facts'].get('number') or s['key']})"
    levels = [str(x) for x in run.options.get("levels") or [] if x]
    if not chosen and levels and not strict:
        # the levels the ask names ("the second floor plumbing plan"): that level's sheets for the trade
        on = [s for s in passing if set(s["facts"].get("levels") or ()) & set(levels)]
        if not run.options.get("demolition"):
            on = [s for s in on if s["facts"].get("role") != "demolition"] or on
        if on:
            chosen = on[: int(run.options.get("max_sheets", MAX_SHEETS))]
            for s in chosen:
                why.setdefault(s["key"], f"the {', '.join(levels)} sheet{'s' if len(chosen) > 1 else ''} for this trade")
    if not chosen and not strict:
        chosen = passing[: int(run.options.get("max_sheets", MAX_SHEETS))]
        if run.asked and chosen:
            for s in chosen:
                why.setdefault(s["key"], "the sheet asked for is not one for this trade, so the record's own pick")
    fallback = FALLBACK_PLAN_TYPES.get(spec.name, ())
    if not chosen and not strict and fallback:
        # no sheet of the trade's discipline: the plans the Plan Indexer typed as where this trade's items are drawn
        # (plumbing fixtures on the enlarged and floor plans: A/B 2026-12-03 found 12 on A401). A trade with its own plans
        # only (HVAC on HVAC plans, electrical on lighting / power plans) finds none in an architectural set and says so
        # (owner 2026-12-03: "base it on the indexer's plan types, so HVAC/electrical don't grab architectural
        # sheets")
        not_rx = _rx(spec.title_not)
        rank = {t: i for i, t in enumerate(fallback)}
        plans = [s for s in current if not s["facts"].get("superseded_by")
                 and set(s["facts"].get("plan_types") or ()) & set(fallback)
                 and not (not_rx and any(not_rx.search(t) for t in RecordView.titles(s)))]
        plans.sort(key=lambda s: min(rank[t] for t in s["facts"]["plan_types"] if t in rank))
        chosen = plans[: int(run.options.get("max_sheets", MAX_SHEETS))]
        for s in chosen:
            kinds = " / ".join(t for t in fallback if t in (s["facts"].get("plan_types") or ()))
            why.setdefault(s["key"], f"no {spec.label} sheet in this set: the {kinds}, where they are drawn")
    run.sheets = [s["key"] for s in chosen]
    facts = {"sheets": [{"sheet_id": s["key"], "number": s["facts"].get("number"), "title": (RecordView.titles(s) or [""])[0],
                         "discipline": s["facts"].get("discipline"), "levels": s["facts"].get("levels"),
                         **({"why": why[s["key"]]} if s["key"] in why else {})} for s in chosen],
             "rejected": rejected, "candidates": len(passing)}
    sources = [{"sheet_id": s["key"], "text": (RecordView.titles(s) or [""])[0]} for s in chosen]
    if not chosen:
        run.step(1, "sheets", "failed", facts, sources,
                 [{"kind": "no_sheet", "why": (f"none of the chosen sheets is a {spec.label} sheet" if strict else
                                               f"no current sheet in this plan set is a {spec.label} sheet")
                   + (f" (and {', '.join(r.get('label') or r['sheet'] for r in rejected)} is not: {rejected[0]['why']})"
                      if rejected else "")
                   # the sheets that are, so "on this sheet" on the wrong sheet ends in where to run it (owner 2026-12-02)
                   + (f"; the {spec.label} sheets in this set: "
                      + ", ".join(str(s["facts"].get("number") or s["key"]) for s in passing[:8])
                      if strict and passing else "")}])
    else:
        run.step(1, "sheets", "done", facts, sources, [{"kind": "sheet_rejected", **r} for r in rejected])


# where a trade's items are drawn when the set has no sheet of its own discipline (the Plan Indexer's plan types, best
# first); a trade not listed finds no sheet and says so
FALLBACK_PLAN_TYPES = {
    "plumbing_fixtures": ("enlarged plan", "floor plan"),
    "doors_windows": ("floor plan", "enlarged plan"),
    "mechanical": ("hvac plan",),
    "electrical": ("lighting plan", "power plan"),
}


def _say_scales(run, facts: dict) -> None:
    """Each set scale's provenance as the reply says it (facts[sheet]["said"]): the scale printed on the sheet, and who
    confirmed it — the reply never says only "set and confirmed" (UI run 2026-12-03, multifamily walls)."""
    import scale_labels
    for s, st in facts.items():
        if st.get("state") in ("set", "set_now") and st.get("label") and st.get("auto_said"):
            # applied by itself from the printed scale: where it was read, and the change link on the card
            st["said"] = st["auto_said"]
        elif st.get("state") in ("set", "set_now") and st.get("label"):
            st["said"] = scale_labels.provenance(st["label"], run.record.sheet_label(s), printed=bool(st.get("printed")),
                                                 confirmed=st.get("confirmed", True) is not False,
                                                 by=st.get("confirmed_by"), why=st.get("why") or "")


def _door_scale(run) -> None:
    """A doors takeoff counts tags with no scale, but the door model and the drawn-door read measure the doors at a known
    size: the sheet the takeoff runs on gets its printed scale (a printed read its dimensions confirm, never a guess) when
    it has none, and the run goes on either way (a multifamily A-101, 2026-12-03: "Scale step skipped (counts need no scale)", the
    door model never ran and the only two markers sat on grid bubbles)."""
    facts = {}
    for s in measure_mod.model_sheets(run):
        try:
            st = run.platform.scale(s) or {}
        except Exception as error:   # noqa: BLE001 - the tag count still runs
            st = {"state": "missing", "error": str(error)[:200]}
        facts[s] = st
    _say_scales(run, facts)
    unresolved = [{"kind": "door_model_needs_scale", "sheet_id": s, "label": run.record.sheet_label(s),
                   "why": "no scale set or printed that its dimensions confirm: the tags are counted, the door model and "
                          "the drawn doors need the scale (set it, then run the doors takeoff again)"}
                  for s, st in facts.items() if st.get("state") == "missing"]
    run.step(2, "scale", "done" if not unresolved else "partial",
             {"by_sheet": facts, "why": "the door model and the drawn doors read at the sheet's scale; the tag count needs none"},
             [], unresolved)


def check_scale(run) -> bool:
    if not run.spec.needs_scale:
        if run.spec.name == "doors_windows" and str(run.options.get("object") or "") != "windows" and run.sheets:
            _door_scale(run)
            return True
        run.step(2, "scale", "skipped", {"why": "counts need no scale"})
        return True
    ok, missing, facts = [], [], {}
    for s in run.sheets:
        if run.stopped():
            raise Stopped()
        try:
            st = run.platform.scale(s) or {}
        except Exception as error:   # noqa: BLE001
            st = {"state": "missing", "error": str(error)[:200]}
        facts[s] = st
        (missing if st.get("state") == "missing" else ok).append(s)
    _say_scales(run, facts)
    asked = []
    for s in missing:
        offer = run.platform.scale_offer(s)
        if offer:
            run.scale_offers.append(offer)
        got = run.platform.scale_choices(s) if hasattr(run.platform, "scale_choices") else {}
        name = run.record.sheet_label(s)
        if got:
            asked.append({"sheet": name, **got})
        # a sheet with several scales never gets one value from a click here: its views are confirmed each at its own
        # scale ("Confirm all printed scales" boxes them) or boxed by the person
        for c in ((got or {}).get("choices") or []) if (got or {}).get("reason") not in ("several", "views") else []:
            if not any((o.get("sheet_id") == s and o.get("label") == c.get("label")) for o in run.scale_offers):
                run.scale_offers.append({"sheet_id": s, "sheet": name, "label": c.get("label"), "view": c.get("title") or "",
                                         "why": f"printed under {c['title']}" if c.get("title") else "printed on the sheet"})
    unresolved = [{"kind": "sheet_without_scale", "sheet_id": s, "label": run.record.sheet_label(s),
                   "why": "no confirmed scale" + (" (a one-click scale is offered)" if any(
                       (o.get("sheet_id") or o.get("sheet")) in (s, run.record.sheet_label(s)) for o in run.scale_offers) else
                       ": calibrate it on the canvas")} for s in missing]
    # a printed scale set now but not confirmed by the drawing's dimensions: the run goes on; the person confirms it
    # (owner 2026-12-03: "set the printed scale but mark it unconfirmed ... don't stop the run for it")
    unresolved += [{"kind": "scale_unconfirmed", "sheet_id": s, "label": run.record.sheet_label(s),
                    "why": (f"its scale was set to the printed {facts[s].get('label') or 'scale'}, not yet confirmed: check "
                            "one dimension on the sheet and confirm the scale before the numbers go out"
                            if facts[s].get("printed", True) else
                            f"its scale was set to {facts[s].get('label') or 'a scale'}, which the sheet does not print: not "
                            "confirmed; check one dimension on the sheet and confirm the scale before the numbers go out")}
                   for s in ok if facts.get(s, {}).get("state") == "set_now" and facts[s].get("confirmed") is False]
    if len(asked) > 1 or (asked and not ok):
        # one question for the set, not one sheet at a time (owner 2026-12-05)
        import auto_scale
        unresolved.insert(0, {"kind": "scales_needed", "why": auto_scale.ask_summary(asked), "sheets": [a["sheet"] for a in asked]})
    if not ok:
        run.step(2, "scale", "needs_scale", {"by_sheet": facts}, [], unresolved)
        return False
    run.sheets = ok
    run.step(2, "scale", "done" if not missing else "partial", {"by_sheet": facts}, [], unresolved)
    return True


def _creates_own_conditions(spec) -> bool:
    names = {spec.measure} | {p[0] for p in spec.measure_args.get("parts") or []}
    return not (names & {"legend_symbols", "systems"})


def build_scope(run) -> None:
    spec, rec = run.spec, run.record
    fam = set(spec.families)
    kinds = set(spec.schedule_kinds)
    words, not_ = _rx(spec.code_words), _rx(spec.code_not)
    sheets = set(run.sheets)
    scope = {}
    for c in rec.of_kind("code"):
        if c["facts"].get("type_kind"):
            continue    # a door / frame type is an attribute of the openings that name it, never a condition of its own
        rows = rec.code_rows(c["id"])
        legends = rec.code_legends(c["id"])
        row_kinds = {(rec.row_schedule(r) or {}).get("facts", {}).get("kind") for r in rows}
        text = rec.code_text(c)
        family = c["facts"].get("family")
        by_kind = bool(row_kinds & kinds)
        by_legend = bool(spec.legend_kinds) and any(
            lg["facts"].get("kind") in spec.legend_kinds and
            (not spec.legend_title or re.search(spec.legend_title, lg["facts"].get("legend_title") or "", re.I))
            for lg in legends) and (not words or bool(words.search(text)))
        by_words = bool(words and words.search(text))
        if fam:     # a trade of record families: its family, or a legend / word hit on a code of no finer family
            hit = family in fam or ((by_legend or by_words) and family in fam | {"other"})
        else:
            hit = by_kind or by_legend or by_words
        if not hit or (not_ and not_.search(text)):
            continue
        rooms = rec.code_rooms(c["id"])
        here = rec.code_sheets(c["id"]) & sheets
        rooms_here = [r["key"] for r in rooms if any(s.get("sheet_id") in sheets for s in r.get("sources") or [])]
        desc = next((" ".join(str(v) for k, v in (r["facts"].get("cells") or {}).items() if v and canonical(v) != c["key"])
                     for r in rows), "") or next((lg["facts"].get("description") for lg in legends), "") or ""
        scope[c["id"]] = {"id": c["id"], "key": c["key"].split("@")[0], "label": c["label"], "family": c["facts"].get("family"),
                          "description": desc[:200], "rows": [r["id"] for r in rows], "legends": [lg["id"] for lg in legends],
                          "sheets": rec.code_sheets(c["id"]), "rooms": len(rooms), "rooms_here": rooms_here,
                          "used_here": bool(here or rooms_here),
                          "aliases": tuple(canonical(a) for a in c["facts"].get("aliases") or ())}
    run.scope = scope
    # conditions: the existing one of this trade per code; created now only for codes used on these sheets when the
    # measure tool does not create its own (symbol counts, drawn networks), else on booking (step 8)
    conds = [c for c in run.canvas().get("conditions") or [] if isinstance(c, dict)]
    created, failed = [], []
    for info in scope.values():
        same = [c for c in conds if canonical(c.get("finish_tag") or c.get("tag")) == canonical(info["label"])
                and run.condition_is_trade(c)]
        if same:
            info["condition_id"] = same[0]["id"]
    if not _creates_own_conditions(run.spec) and run.options.get("propose", True):
        for info in scope.values():
            if info.get("condition_id") or not info["used_here"] or not documented(info):
                continue
            cid = ensure_condition(run, info, created, failed)
            if cid:
                info["condition_id"] = cid
    keys = []
    for s in run.sheets:
        for k in rec.scope_keys_on(s):
            keys.append({"sheet_id": s, "description": k["facts"].get("description"), "id": k["id"]})
    unresolved = []
    if not scope:
        unresolved.append({"kind": "no_scope", "why": f"the documents name no {spec.label} codes (no schedule row, legend "
                           "entry or spec product of this trade): measured items keep the takeoff tool's own conditions, "
                           "else become questions for you"})
    unresolved += [{"kind": "condition_not_created", **f} for f in failed]
    run.step(3, "scope", "done" if scope else "empty",
             {"codes": [{"code": i["label"], "family": i["family"], "description": i["description"][:80],
                         "rows": len(i["rows"]), "legends": len(i["legends"]), "used_here": i["used_here"],
                         "condition_id": i.get("condition_id")} for i in scope.values()],
              "scope_keys": keys, "conditions_created": created,
              "package": run.platform.package_id(spec.package_trade) if spec.package_trade else ""},
             [{"entity": i["id"], "rows": i["rows"][:3], "legends": i["legends"][:3]} for i in list(scope.values())[:40]],
             unresolved)


def documented(info: dict) -> bool:
    """A code earns a condition of its own only when a schedule row or legend entry of the documents names it: a bare
    family hit (a catalog / keynote / equipment code such as C-951, F-043, U-900) is not a tag the person would know
    (UI review 2026-12-04: 26 empty electrical conditions from codes with no row or legend)."""
    return bool(info.get("rows") or info.get("legends"))


def ensure_condition(run, info: dict, created: list, failed: list) -> str | None:
    if info.get("condition_id"):
        return info["condition_id"]
    spec = run.spec
    body = {"tag": info["label"]}
    if spec.condition_trade:
        mk = info.get("measure_kind") or spec.measure_kind
        body.update(trade=info.get("trade") or spec.condition_trade, measure_kind={"volume": "volume"}.get(mk, mk))
    if info.get("not_priced"):
        body["not_priced"] = True
    pkg = run.platform.package_id(spec.package_trade or ("flooring" if not spec.condition_trade else ""))
    if pkg:
        body["work_package_id"] = pkg
    if info.get("description"):
        body["product"] = info["description"][:120]
    try:
        try:
            res = run.platform.add_condition(body) or {}
        except Exception as error:   # noqa: BLE001
            if "work_package_id" not in body or "does not match the selected work package" not in str(error):
                raise
            # the package of another trade (plumbing_piping conditions, the Plumbing package: 90 refused live
            # 2026-12-04): unnamed, the server files the condition under its own trade's package
            res = run.platform.add_condition({k: v for k, v in body.items() if k != "work_package_id"}) or {}
    except Exception as error:   # noqa: BLE001 - _trade_condition: the reason goes to the receipt
        failed.append({"code": info["label"], "why": str(error)[:200]})
        run.errors.append({"step": "add_condition", "code": info["label"], "why": str(error)[:200]})
        return None
    cid = res.get("condition_id")
    if cid and not res.get("already"):
        created.append(info["label"])
        run.__dict__.setdefault("created_conditions", []).append((cid, info["label"], body.get("trade", "")))
    info["condition_id"] = cid
    run._ann = None
    return cid


def do_measure(run) -> bool:
    try:
        run.items = measure_mod.measure(run)
    except measure_mod.NeedsModelOk as ask:
        price = ask.status.get("price_usd")
        each = f"${float(price):.2f} a sheet" if price not in (None, "") else "billed per sheet"
        noun = ask.status.get("title") or f"{ask.kind[:-1]} model"
        run.model_ask = {"model": ask.status.get("model"), "title": noun, "kind": ask.kind, "sheets": ask.sheets,
                         "price_usd": price, "estimate_usd": round(float(price) * ask.sheets, 2) if price not in (None, "") else None}
        run.step(4, "measure", "needs_model_ok", {**run.model_ask}, [],
                 [{"kind": "needs_model_ok", "why": f"your company's {noun} reads these {ask.sheets} sheet(s) ({each}); "
                                                     "say go ahead to run it"}])
        return "needs_model_ok"
    except measure_mod.StillRunning as running:
        r = running.result or {}
        run.step(4, "measure", "still_running", {"tool": running.tool, "waited_s": round(run.wait_s),
                                                  "elapsed_s": r.get("elapsed_s")}, [],
                 [{"kind": "still_running", "why": "the takeoff is still reading these sheets; it keeps running on the server"}])
        return False
    if run.stopped():
        raise Stopped()
    by_via: dict = {}
    for it in run.items:
        by_via[it.get("via")] = by_via.get(it.get("via"), 0) + 1
    status = "done" if run.items or run.measured_without_shapes else ("failed" if run.errors else "nothing_measured")
    run.step(4, "measure", status, {"items": len(run.items), "by_tool": by_via, "tools": run.tool_results,
                                    "measured_without_shapes": run.measured_without_shapes,
                                    "notes": run.measure_notes},
             [{"tool": t["tool"], "args": t["args"]} for t in run.tool_results],
             [{"kind": "tool_needs", **n} for n in run.tool_needs[:20]] + [{"kind": "withheld", **w} for w in run.withheld[:20]]
             + [{"kind": "network_unassigned", **n} for n in run.unassigned_networks])
    return True


def do_assign(run) -> None:
    counts: dict = {}
    for i, it in enumerate(run.items):
        if i % 25 == 0 and run.stopped():
            raise Stopped()
        a = ({"status": "existing", "why": f"existing to remain: drawn under '{measure_mod.EXISTING_TAG}', not priced"}
             if it.get("existing") else
             {"status": "check", "why": f"{it['not_a_wall']}: drawn under '{measure_mod.CHECK_TAG}', not priced"}
             if it.get("not_a_wall") else
             assign_mod.booked(None, "fur_down", 0.9, f"the documents name it a fur-down / soffit: {it['fur_down']['reason']}",
                               condition_label=measure_mod.FURDOWN_TAG, model_class=True, fur_down=True)
             if it.get("fur_down") else
             assign_mod.booked(None, "legend_hatch", 0.85, it["legend_type"]["reason"], condition_label=it["legend_type"]["label"],
                               model_class=True, legend_type=it["legend_type"]["text"])
             if it.get("legend_type") else assign_mod.assign(run, it))
        it["assignment"] = a
        it.pop("_hatch", None)
        key = a["status"] if a["status"] != "booked" else f"booked:{a['method']}"
        counts[key] = counts.get(key, 0) + 1
        if a["status"] == "excluded":
            run.excluded.append({"item": it["id"], "sheet_id": it["sheet_id"], "qty": it.get("qty"), "why": a["why"],
                                 "scope_key": a.get("scope_key"), "shape_id": it.get("shape_id")})
            if it.get("shape_id") and canonical(it.get("condition_tag")) not in assign_mod.UNASSIGNED_TAGS:
                # left as it is (never withdrawn by the procedure): the canvas still carries it under that condition
                run.unresolved.append({"kind": "excluded_still_on_canvas", "item": it["id"], "sheet_id": it["sheet_id"],
                                       "shape_id": it.get("shape_id"), "at": assign_mod.bbox(it),
                                       "why": f"an area outside the scope is still suggested under "
                                              f"{it.get('condition_tag')}: dismiss it on the canvas"})
        elif a["status"] == "decision":
            run.decisions.append({"item": it["id"], "sheet_id": it["sheet_id"], "kind": a["kind"], "title": a["title"],
                                  "options": a["options"], "carried": a.get("carried", 0), "why": a["why"],
                                  "at": assign_mod.bbox(it), "rooms": it.get("rooms"), "qty": it.get("qty"),
                                  "shape_id": it.get("shape_id")})
    for n in run.unassigned_networks:
        run.decisions.append({"item": f"network:{n['sheet_id']}:{n['network']}", "sheet_id": n["sheet_id"],
                              "kind": "network_unassigned",
                              "title": f"Which system is network {n['network']} ({n.get('length_ft')} ft"
                                       + (f", tagged {n['hint']}" if n.get("hint") else "") + ")?",
                              "options": [{"label": c["label"], "code_id": c["id"]} for c in run.scope_codes()[:3]]
                                         + [{"label": "Not this trade"}], "carried": 0,
                              "why": "its linetype matches no legend entry of the trade", "at": n.get("bbox")})
    run.step(5, "assign", "done", {"by": counts, "decisions": len(run.decisions), "excluded": len(run.excluded)},
             [{"item": it["id"], "method": (it.get("assignment") or {}).get("method"),
               "code": (it.get("assignment") or {}).get("code")} for it in run.items
              if (it.get("assignment") or {}).get("status") == "booked"][:60],
             [{"kind": d["kind"], "item": d["item"], "why": d["why"]} for d in run.decisions[:40]])


def do_quantities(run) -> dict:
    q = quantities.compute(run)
    run.unresolved += q["unresolved"]
    run.step(6, "quantities", "done", {"rows": q["rows"], "lines": q["lines"], "per_room": run.per_room,
                                       "notes": run.quantity_notes}, [], q["unresolved"])
    return q


def do_reconcile(run, q) -> dict:
    r = reconcile_mod.reconcile(run, q)
    n = sum(len(v) for v in r.values())
    run.step(7, "reconcile", "done" if not n else "differences", r, [],
             [{"kind": k, **row} for k, rows in r.items() for row in rows[:30]])
    return r


def _citation(run, sheet, box, text):
    if not box:
        box = [0.45, 0.45, 0.55, 0.55]
    x0, y0, x1, y1 = box
    return {"sheet_id": sheet, "sheet_label": run.record.sheet_label(sheet),
            "bbox_norm": [max(0, x0 - .02), max(0, y0 - .02), min(1, x1 + .02), min(1, y1 + .02)],
            "highlights": [[max(0, x0), max(0, y0), min(1, x1), min(1, y1)]], "text": text[:200]}


def _role(run, it) -> str:
    if it["kind"] == "count":
        return "count"
    if it["kind"] == "linear":
        return "linear"
    return "floor_area" if run.spec.name in ("floors", "ceilings") or not run.spec.condition_trade else "surface_area"


_LEAVE_OUT = re.compile(r"^(not this trade|not in scope|no work here|leave it out)", re.I)


def _option_code(run, o: dict) -> str:
    """The code an answer books the item to (its tag), "-" when the answer leaves the item out, "" otherwise."""
    if _LEAVE_OUT.search(str(o.get("label") or "")):
        return "-"
    if o.get("condition_id") and not o.get("code_id"):
        return str(o.get("label") or "")      # a condition of this run (a 'no type' one): its tag
    info = run.scope.get(o.get("code_id")) if o.get("code_id") else None
    return str((info or {}).get("label") or "")


def _option_condition(run, o: dict) -> str:
    if o.get("condition_id"):
        return str(o["condition_id"])
    info = run.scope.get(o.get("code_id")) if o.get("code_id") else None
    return str((info or {}).get("condition_id") or "")


def do_propose(run, q) -> None:
    write = run.options.get("propose", True)
    created, failed = [], []
    new_shapes, revisions, cand_groups = [], [], {}
    held = {}
    # no description: add_condition would make it a material line ("schedule row Existing to remain") on a condition
    # that is never priced
    existing_info = {"label": measure_mod.EXISTING_TAG, "measure_kind": "linear", "not_priced": True}
    check_info = {"label": measure_mod.CHECK_TAG, "measure_kind": "linear", "not_priced": True}
    for it in run.items:
        a = it.get("assignment") or {}
        if it.get("not_a_wall") and not it.get("existing"):
            # two signals say it is not a wall the GC builds (wall_checks): drawn, unpriced, one move from put back
            if write and not it.get("shape_id") and len(it.get("verts") or []) >= 2:
                cid = ensure_condition(run, check_info, created, failed)
                if cid:
                    a["condition_id"] = cid
                    shape = {"sheet_id": it["sheet_id"], "condition_id": cid, "measure_role": "linear", "verts_norm": it["verts"],
                             "label": f"check: {it['not_a_wall']}"[:120],
                             **({"wall_band": dict(it["wall_band"])} if it.get("wall_band") else {})}
                    new_shapes.append((it, shape))
            continue
        if it.get("existing"):
            # owner option A (2026-12-04): an existing-to-remain wall is drawn under its own condition, never priced
            if write and not it.get("shape_id") and len(it.get("verts") or []) >= 2:
                cid = ensure_condition(run, existing_info, created, failed)
                if cid:
                    a["condition_id"] = cid
                    shape = {"sheet_id": it["sheet_id"], "condition_id": cid, "measure_role": "linear", "verts_norm": it["verts"],
                             "label": f"existing to remain · {it.get('label') or 'wall'}"[:120],
                             **({"wall_band": dict(it["wall_band"])} if it.get("wall_band") else {})}
                    new_shapes.append((it, shape))
            continue
        if a.get("status") == "decision" and it.get("model_kind") and write and not it.get("shape_id"):
            # a wall / window the company's model found that the documents do not type: drawn under its printed tag or a
            # "no type" condition so the person sees it on the plan, its question kept beside it (live 2026-12-01, a
            # clinic A101: 10 exterior walls found by the wall model, the 104.6 LF north wall among them, became
            # questions and were never drawn)
            kind = str(it["model_kind"]).replace("_", " ")
            tag = str(it.get("code") or (f"{kind} wall - no type" if run.read_by_model == "walls" else f"{kind} - no mark")).upper()
            info = held.setdefault(tag, {"label": tag[:40], "description": "Found by your company's model; its type is a question in Decisions"})
            cid = ensure_condition(run, info, created, failed)
            if cid and len(it.get("verts") or []) >= 1:
                shape = {"sheet_id": it["sheet_id"], "condition_id": cid, "measure_role": _role(run, it), "verts_norm": it["verts"],
                         **({"wall_band": dict(it["wall_band"])} if it.get("wall_band") else {})}
                if it.get("label"):
                    shape["label"] = str(it["label"])[:120]
                it["held_as"] = info["label"]
                new_shapes.append((it, shape))
            continue
        if a.get("status") != "booked":
            continue
        cid = a.get("condition_id")
        if not cid and a.get("code_id"):
            info = run.scope.get(a["code_id"])
            cid = ensure_condition(run, info, created, failed) if info and write else (info or {}).get("condition_id")
        if not cid and a.get("model_class") and write:
            # a catalogue model's class: its own condition, measured the way its finds are (EA / LF / SF)
            info = held.setdefault(("class", a["condition_label"]), {
                "label": a["condition_label"], "measure_kind": {"count": "count", "linear": "linear"}.get(it["kind"], "area"),
                "description": a.get("class_description") or f"Found by your company's {run.spec.label}"})
            if a.get("fur_down"):
                # owner 2026-12-04: a fur-down / soffit is overhead framing, priced by the LF under the framing trade
                info.update(trade="framing", measure_kind="linear",
                            description="Overhead framing the documents call a fur-down / soffit (keynote or label)")
            if a.get("legend_type"):
                # 12-04: a type the WALL TYPES legend defines by its hatch only, named by its build-up, framing LF
                info.update(trade="framing", measure_kind="linear", description=str(a["legend_type"])[:300])
            cid = ensure_condition(run, info, created, failed)
        if not cid:
            continue
        a["condition_id"] = cid
        if it.get("shape_id"):
            if it.get("condition_id") != cid:
                if it.get("reviewed") is False:
                    revisions.append({"shape_id": it["shape_id"], "condition_id": cid})
                else:
                    run.unresolved.append({"kind": "accepted_shape_differs", "item": it["id"], "sheet_id": it["sheet_id"],
                                           "shape_id": it["shape_id"], "at": assign_mod.bbox(it),
                                           "why": f"a kept shape sits under another condition than {a.get('code')}: "
                                                  "your Keep stands; change it on the canvas if it is wrong"})
        elif it.get("candidate_id"):
            cand_groups.setdefault(cid, []).append(it["candidate_id"])
        elif len(it.get("verts") or []) >= 1:
            shape = {"sheet_id": it["sheet_id"], "condition_id": cid, "measure_role": _role(run, it), "verts_norm": it["verts"],
                     **({"wall_band": dict(it["wall_band"])} if it.get("wall_band") else {})}
            if it.get("label"):
                shape["label"] = str(it["label"])[:120]
            new_shapes.append((it, shape))
    landed_by_tool = sum(1 for it in run.items if it.get("new") and it.get("shape_id"))
    lines_proposed = sum(int(r.get("proposed") or 0) for r in q.get("lines") or [])
    if write:
        for i in range(0, len(new_shapes), PROPOSE_BATCH):
            batch = new_shapes[i:i + PROPOSE_BATCH]
            try:
                res = run.platform.tool("propose_takeoff", {"shapes": [s for _, s in batch]}) or {}
                ids = res.get("input_shape_ids") or res.get("shape_ids") or []
                run.proposed["shapes"] += int(res.get("proposed") or 0) if "proposed" in res else len(ids)
                dup = {d.get("index") for d in res.get("duplicates") or []}
                for k, ((it, _), sid) in enumerate(zip(batch, ids)):
                    it["shape_id"] = sid
                    if k in dup:
                        it["new"] = False     # already on the canvas: counted as already_on_canvas, not a new proposal
                for row in res.get("refused") or []:
                    run.refused.append(row if isinstance(row, dict) else {"why": str(row)})
            except Exception as error:   # noqa: BLE001
                run.refused.append({"step": "propose", "count": len(batch), "why": str(error)[:300]})
        for cid, ids in cand_groups.items():
            try:
                res = run.platform.tool("propose_candidates", {"candidate_ids": ids[:200], "condition_id": cid}) or {}
                run.proposed["candidates"] += int(res.get("proposed") or len(res.get("shape_ids") or []))
            except Exception as error:   # noqa: BLE001
                if "proposed: does not satisfy minimum" in str(error):
                    # every ID was already proposed by an earlier run (the route's repeat check): on the canvas,
                    # not a save problem (live 2026-12-04, a second plumbing run: 9 groups read "not saved")
                    for it in run.items:
                        if it.get("candidate_id") in ids and (it.get("assignment") or {}).get("condition_id") == cid:
                            it["new"] = False
                    continue
                run.refused.append({"step": "propose_candidates", "count": len(ids), "why": str(error)[:300]})
        for i in range(0, len(revisions), REVISE_BATCH):
            batch = revisions[i:i + REVISE_BATCH]
            try:
                res = run.platform.tool("revise_proposal", {"revisions": batch}) or {}
                run.proposed["revised"] += len(batch) - len(res.get("refused") or [])
                for row in res.get("refused") or []:
                    run.refused.append(row if isinstance(row, dict) else {"why": str(row)})
            except Exception as error:   # noqa: BLE001
                run.refused.append({"step": "revise", "count": len(batch), "why": str(error)[:300]})
        _existing_wins(run, existing_info)
        _furdown_heights(run)
        drawn = {it["id"]: it["shape_id"] for it in run.items if it.get("held_as") and it.get("shape_id")}
        for d in run.decisions:   # the question about a drawn find points at its shape (answering it moves the shape)
            if d.get("item") in drawn and not d.get("shape_id"):
                d["shape_id"] = drawn[d["item"]]
        if drawn:
            run.measure_notes.append(f"{len(drawn)} find(s) the documents do not type are drawn under a 'no type' condition "
                                     "(or their printed tag); answer their questions to book them")
            _held_choices(run, held)
            _held_rows(run, q, drawn, held)
            _collapse_held(run)
        raised = 0
        for d in run.decisions[: int(run.options.get("max_decisions", MAX_DECISIONS))]:
            opts = [o for o in d["options"] if o.get("label")]
            while len(opts) < 2:
                opts.append({"label": "Something else (set it on the canvas)"})
            cite = _citation(run, d["sheet_id"], d.get("at"), d["title"])
            opts = opts[:6]
            # relates_to keeps only lists of strings (questions.validate_raise): what the Decisions tab needs to apply an
            # answer to the takeoff — the item's shape, and per option the code / condition it books the item to ("-" =
            # leave it out, "" = nothing to apply automatically)
            body = {"title": receipt_mod._plain(d["title"])[:200], "context": receipt_mod._plain(d["why"]),
                    "options": [{"label": o["label"][:160], "citations": [cite]} for o in opts],
                    "recommended": "A", "carried": "A", "audience": "estimator",
                    "relates_to": {"sheets": [d["sheet_id"]], "procedures": [run.spec.name],
                                   "items": [str(x) for x in (d.get("items") or [d["item"]])],
                                   **({"shapes": d.get("shape_ids") or [d["shape_id"]]} if d.get("shape_ids") or d.get("shape_id") else {}),
                                   "option_codes": [_option_code(run, o) for o in opts],
                                   "option_conditions": [_option_condition(run, o) for o in opts]}}
            try:
                res = run.platform.tool("raise_decision", body) or {}
                raised += 1
                d["raised"] = True
                qid = ((res.get("question") or {}).get("id") if isinstance(res, dict) else None) or ""
                if qid:
                    d["question_id"] = qid
            except Exception as error:   # noqa: BLE001
                run.errors.append({"step": "raise_decision", "item": d["item"], "why": str(error)[:200]})
        run.proposed["decisions"] = raised
        try:
            run.platform.refresh()
        except Exception:   # noqa: BLE001 - a refresh never breaks the run
            log.warning("procedures: record refresh failed", exc_info=True)
    run.proposed["lines"] = lines_proposed
    run.proposed["by_tool"] = landed_by_tool
    run.step(8, "propose", "done" if write else "dry_run",
             {"proposed": dict(run.proposed), "would_propose": len(new_shapes) if not write else 0,
              "revisions": len(revisions), "conditions_created": created,
              "decisions_raised": run.proposed["decisions"], "refused": run.refused},
             [], [{"kind": "condition_not_created", **f} for f in failed])


EXISTING_OVERLAP = 0.5     # share of the shorter run lying on the other within canvas_dupes.TOL: the same wall


def _existing_wins(run, existing_info: dict) -> None:
    """A wall drawn under "Existing to remain" is not priced; a priced run on the same sheet along the same line (any
    condition) would price it anyway. The existing condition wins: a pending (pencil) priced copy is withdrawn, an
    accepted one is never touched but named as a likely double count (punch list 2026-12-04, the A1.0 restroom: the
    west and south walls sat under both 'Existing to remain' and the priced exterior run). Then the existing condition
    takes the height of the walls it sits with (3D is not nominal)."""
    cid = existing_info.get("condition_id")
    if not cid:
        return
    import canvas_dupes
    ann = run.canvas(fresh=True)
    conds = {c.get("id"): c for c in ann.get("conditions") or [] if isinstance(c, dict)}
    sheets = {it["sheet_id"] for it in run.items if it.get("existing")}
    shapes = [sh for sh in ann.get("shapes") or [] if isinstance(sh, dict) and sh.get("sheet_id") in sheets]
    existing = [sh for sh in shapes if sh.get("condition_id") == cid and sh.get("measure_role") == "linear"]
    if existing:
        withdraw, named = [], []
        trade = (conds.get(cid) or {}).get("trade") or run.spec.condition_trade
        for sh in shapes:
            c = conds.get(sh.get("condition_id")) or {}
            if sh.get("condition_id") == cid or sh.get("measure_role") != "linear" or c.get("not_priced"):
                continue
            # a wall run only (its band drawn, or a condition of the walls' own trade): a base or transition line along
            # the same wall is another trade's work, not the wall twice (live A1.0: B-M1 base runs were named)
            if not (sh.get("wall_band") or (trade and c.get("trade") == trade)):
                continue
            hit = next((e for e in existing if canvas_dupes.overlap_share(sh.get("verts_norm") or [], e.get("verts_norm") or [])
                        >= EXISTING_OVERLAP), None)
            if hit is None:
                continue
            tag = (conds.get(sh.get("condition_id")) or {}).get("finish_tag") or (conds.get(sh.get("condition_id")) or {}).get("tag") or "a priced condition"
            if (sh.get("origin") or {}).get("reviewed") is False:
                withdraw.append(sh["id"])
            else:
                named.append((sh["id"], tag, sh.get("label") or ""))
                run.unresolved.append({"kind": "likely_double_count", "sheet_id": sh.get("sheet_id"), "shape_id": sh["id"],
                                       "same_as": hit.get("id"),
                                       "why": f"your kept run under {tag} lies on a wall drawn under '{measure_mod.EXISTING_TAG}': "
                                              "likely a double count; your Keep stands, change it on the canvas if the wall is existing"})
        if withdraw:
            try:
                run.platform.tool("withdraw_proposal", {"shape_ids": withdraw[:200], "reason":
                                  f"the same wall is drawn under '{measure_mod.EXISTING_TAG}' (existing, not priced)"})
                run.measure_notes.append(f"{len(withdraw)} suggested priced run(s) on walls drawn under "
                                         f"'{measure_mod.EXISTING_TAG}' withdrawn: the existing condition wins")
            except Exception as error:   # noqa: BLE001
                run.errors.append({"step": "propose", "why": f"withdrawing priced copies of existing walls failed: {str(error)[:200]}"})
        if named:
            run.measure_notes.append(f"{len(named)} kept priced run(s) lie on walls drawn under '{measure_mod.EXISTING_TAG}', "
                                     "likely a double count: " + ", ".join(f"{t}{(' (' + lbl + ')') if lbl else ''} [{i}]"
                                                                          for i, t, lbl in named[:4]))
    _existing_height(run, cid, conds, shapes)


def _furdown_heights(run) -> None:
    """The fur-down condition's bottom elevation from its note ("FINISHES AT 6'-8" A.F.F."), stored as a documented
    bottom_ft (origin source) so 3D shows a soffit band from there up; its top is the ceiling height when the set prints
    one. Nothing is set from a guess: a note with no height leaves it unset."""
    fds = [it for it in run.items if it.get("fur_down") and (it.get("assignment") or {}).get("condition_id")]
    if not fds:
        return
    cid = fds[0]["assignment"]["condition_id"]
    with_h = [it for it in fds if it["fur_down"].get("bottom_ft")]
    if with_h:
        fd = with_h[0]["fur_down"]
        src = f"{run.record.sheet_label(with_h[0]['sheet_id'])} {fd.get('source') or fd['reason']}"
        try:
            run.platform.tool("set_condition_height", {"condition_id": cid, "height_ft": round(float(fd["bottom_ft"]), 4),
                                                       "param": "bottom_ft", "source": src[:200]})
            run.furdown_height = {"bottom_ft": fd["bottom_ft"], "source": src}
            run.measure_notes.append(f"'{measure_mod.FURDOWN_TAG}' bottom at {fd['bottom_ft']:.2f} ft AFF, from {src}"[:300])
        except Exception:   # noqa: BLE001 - a 3D elevation is cosmetic, never a failed takeoff
            log.warning("procedures: fur-down bottom elevation failed", exc_info=True)
    try:
        import main
        got = (run.options.get("ceiling_height") or main._rcp_ceiling_height)(run.project_id)
    except Exception:   # noqa: BLE001
        got = None
    if got:
        try:
            run.platform.tool("set_condition_height", {"condition_id": cid, "height_ft": round(float(got[0]), 2),
                                                       "source": f"the ceiling height printed on {got[1]}"[:200]})
        except Exception:   # noqa: BLE001
            log.warning("procedures: fur-down top failed", exc_info=True)
    run._ann = None


def _existing_height(run, cid: str, conds: dict, shapes: list) -> None:
    """The existing condition's height: the walls it sits with (the tallest wall height among the other linear wall
    conditions on the same sheets), else the set's printed ceiling height when read; never a guess. A height the person
    set stays."""
    me = conds.get(cid) or {}
    if (me.get("params") or {}).get("height_ft"):
        return
    used = {sh.get("condition_id") for sh in shapes if sh.get("measure_role") == "linear" and sh.get("condition_id") != cid}
    hs = [float(((conds.get(c) or {}).get("params") or {}).get("height_ft") or 0) for c in used]
    hs = [h for h in hs if 0 < h <= 60]
    height, source = (max(hs), "the walls it sits with on this sheet") if hs else (None, "")
    if height is None:
        try:
            import main
            got = (run.options.get("ceiling_height") or main._rcp_ceiling_height)(run.project_id)
        except Exception:   # noqa: BLE001 - no ceiling height read: left without one, as before
            got = None
        if got:
            height, source = float(got[0]), f"the ceiling height printed on {got[1]}"
    if not height:
        return
    try:
        run.platform.tool("set_condition_height", {"condition_id": cid, "height_ft": round(height, 2), "source": source[:200]})
        run.existing_height = {"height_ft": round(height, 2), "source": source}
        run._ann = None
    except Exception:   # noqa: BLE001 - a nominal 3D height is cosmetic, never a failed takeoff
        log.warning("procedures: existing condition height failed", exc_info=True)


def _held_choices(run, held: dict) -> None:
    """The question about a find drawn under a 'no type' condition offers the real choices: the condition it is drawn
    under first (what the canvas carries), the trade's other conditions of this run and its codes, then "Not this trade"
    (UI run 2026-12-03, multifamily walls: 25 questions "Which framing and drywall condition does this item belong to?" offered
    only "Not this trade", while the finds sat under EXTERIOR / INTERIOR WALL - NO TYPE)."""
    conds = [(info["label"], info["condition_id"]) for key, info in held.items()
             if isinstance(key, str) and info.get("condition_id")]
    by_item = {it["id"]: it for it in run.items}
    for d in run.decisions:
        it = by_item.get(d.get("item"))
        if not it or not it.get("held_as"):
            continue
        mine = next(((lbl, cid) for lbl, cid in conds if lbl == it["held_as"]), None)
        others = [c for c in conds if c != mine]
        opts = ([{"label": mine[0], "condition_id": mine[1]}] if mine else []) + \
            [{"label": lbl, "condition_id": cid} for lbl, cid in others] + \
            [o for o in d["options"] if o.get("code_id")] + [{"label": "Not this trade"}]
        seen, keep = set(), []
        for o in opts:
            k = str(o["label"]).upper()
            if k not in seen:
                seen.add(k)
                keep.append(o)
        if len(keep) > 6:      # the trade's codes give way; "Not this trade" always stays last
            keep = keep[:5] + [keep[-1]]
        d["options"] = keep
        d["carried"] = 0


def _collapse_held(run) -> None:
    """ONE question per 'no type' condition, not one per run (live 2026-12-03, a restaurant A1.0: 23 wall runs drawn under
    EXTERIOR / INTERIOR WALL - NO TYPE raised 23 identical "which type" questions). The merged question carries every run's
    item and shape, so answering it moves them all (decision_apply.plan moves every shape in relates_to.shapes)."""
    by_item = {it["id"]: it for it in run.items}
    merged, out = {}, []
    for d in run.decisions:
        it = by_item.get(d.get("item"))
        key = it.get("held_as") if it else None
        if not key:
            out.append(d)
            continue
        m = merged.get(key)
        if m is None:
            m = merged[key] = {**d, "items": [d["item"]], "shape_ids": [d["shape_id"]] if d.get("shape_id") else [],
                               "_qty": float(quantities._unit(it["kind"], it.get("qty") or {})[1] or 0), "_unit":
                               quantities._unit(it["kind"], it.get("qty") or {})[0], "_n": 1}
            out.append(m)
            continue
        m["items"].append(d["item"])
        if d.get("shape_id"):
            m["shape_ids"].append(d["shape_id"])
        m["_qty"] += float(quantities._unit(it["kind"], it.get("qty") or {})[1] or 0)
        m["_n"] += 1
    for key, m in merged.items():
        n, qty, unit = m.pop("_n"), m.pop("_qty"), m.pop("_unit")
        if n > 1:
            m["title"] = (f"Which type are the {n} runs drawn under {key} ({round(qty):g} {str(unit).upper()})?"
                          if run.read_by_model == "walls" else f"Which condition do the {n} finds under {key} belong to?")
            m["why"] = f"{m.get('why') or ''} One answer applies to all {n}; move single runs on the canvas.".strip()
    run.decisions = out


def _held_rows(run, q, drawn: dict, held: dict) -> None:
    """The finds drawn under a 'no type' condition, summed per condition into the receipt's quantities: the canvas shows
    EXTERIOR WALL - NO TYPE 200 LF, so the reply says the same, typed or not (UI run 2026-12-03: the reply said the walls
    were untyped with no quantity while the Conditions panel showed 200 / 188 LF)."""
    rows: dict = {}
    cids = {info["label"]: info.get("condition_id") for key, info in held.items() if isinstance(key, str)}
    for it in run.items:
        if it.get("id") not in drawn or not it.get("held_as"):
            continue
        unit, v = quantities._unit(it["kind"], it.get("qty") or {})
        cid = cids.get(it["held_as"])
        row = rows.setdefault((it["held_as"], unit), {"code": it["held_as"], "condition_id": cid, "unit": unit, "qty": 0.0,
                                                      "items": 0, "held": True,
                                                      "basis": ["drawn, type not in the documents: a question in Decisions"]})
        row["qty"] += v
        row["items"] += 1
    for row in rows.values():
        row["qty"] = round(row["qty"], 2)
    if rows:
        q.setdefault("rows", [])
        q["rows"] += list(rows.values())


def _key(project_id, spec, sheets):
    # a Doors run and a Windows run (one procedure held to each object) are different runs
    return (project_id, spec.name, spec.condition_trade, tuple(sorted(sheets or [])) or ("*",))


def run(project_id: str, trade, sheets=None, user=None, options: dict | None = None) -> dict:
    """Run the trade's procedure; -> the receipt (procedures.receipt.build) with its rendered text under "text"."""
    from .trades import resolve
    options = dict(options or {})
    spec = trade if isinstance(trade, TradeSpec) else resolve(str(trade or ""), options.get("measure_kind", ""))
    if spec is not None and spec.name == "doors_windows":
        # the Doors or the Windows trade: the run reads that object only and books it to that trade
        from .trades import doors_windows as _dw
        import re as _re
        obj = str(options.get("object") or "") or _dw.object_of(_re.sub(r"[^a-z0-9]+", "_", str(trade or "").lower()).strip("_")
                                                                   if not isinstance(trade, TradeSpec) else "")
        if obj in ("doors", "windows"):
            options["object"] = obj
            spec = _dw.narrowed(spec, obj)
    if spec is None:
        from .trades import names
        out = {"procedure": str(trade), "status": "unknown_trade", "steps": [], "errors": [
            {"why": f"There is no AI takeoff for {str(trade or 'that trade')!r} yet.",
             "known": f"{', '.join(names())}, or generic:<family / schedule kind>"}]}
        out["text"] = receipt_mod.render(out)
        return out
    platform = options.get("platform")
    if platform is None:
        from .platform import ServerPlatform
        caller = options.get("caller")
        if caller is None:
            import floor_auto
            caller = floor_auto.TurnCaller(project_id, options.get("base_url") or "", options.get("token") or "")
        platform = ServerPlatform(project_id, caller)
    key = _key(project_id, spec, sheets)
    with _ACTIVE_GUARD:
        if key in _ACTIVE:
            out = {"procedure": spec.name, "label": spec.label, "status": "still_running", "joined": True, "steps": [],
                   "errors": [], "refused": [], "proposed_count": 0, "already_on_canvas": 0,
                   "started_s_ago": round(time.monotonic() - _ACTIVE[key], 1)}
            out["text"] = receipt_mod.render(out)
            return out
        _ACTIVE[key] = time.monotonic()
    r = Run(project_id, spec, platform, options, list(sheets or []))
    r.user = user
    try:
        status = _steps(r)
    except Stopped:
        status = "stopped"
    except Exception as error:   # noqa: BLE001 - a crash is a receipt that says so, never a silent failure
        log.warning("procedures: %s on %s failed", spec.name, project_id, exc_info=True)
        # the person reads `why`; the exception stays in the log and, for a developer, under `detail`
        r.errors.append({"step": len(r.steps) + 1, "why": "the takeoff stopped on a server error",
                         "detail": f"{type(error).__name__}: {str(error)[:300]}"})
        status = "failed"
    finally:
        with _ACTIVE_GUARD:
            _ACTIVE.pop(key, None)
    _drop_empty_created(r)
    out = receipt_mod.build(r, status)
    out["text"] = receipt_mod.render(out)
    return out


def _drop_empty_created(r) -> None:
    """A condition this run created and left with no takeoff is removed at the end: an equipment-schedule code with
    nothing counted (P-925, U-900...) is not a line the person asked for (UI review 2026-12-04: 24 empty conditions
    reappeared after every electrical run)."""
    made = {cid for cid, _tag, _trade in (getattr(r, "created_conditions", None) or []) if cid}
    if not made:
        return
    try:
        import main
        pid = r.project_id
        with main.project_write_lock(pid), main._ANN_LOCK:
            ann = main._read_annotations(pid)
            used = {sh.get("condition_id") for sh in ann.get("shapes") or [] if isinstance(sh, dict)}
            drop = made - used
            if drop:
                ann["conditions"] = [c for c in ann.get("conditions") or [] if c.get("id") not in drop]
                ann["removed_conditions"] = sorted(set(ann.get("removed_conditions") or []) | drop)[-2000:]
                main._write_annotations(pid, ann)
        r._ann = None
    except Exception:   # noqa: BLE001 - an empty condition left over is clutter, never a failed takeoff
        log.warning("procedures: empty-condition cleanup failed", exc_info=True)


def _steps(r: Run) -> str:
    def gate():
        if r.stopped():
            raise Stopped()
    record = r.options.get("record")
    r.record = RecordView(record if record is not None else r.platform.record())
    if not r.record.ready:
        r.step(1, "sheets", "failed", {}, [], [{"kind": "no_record", "why": "the plans are not read yet (or reading "
                                                "them failed), so there is nothing to take off from"}])
        return "failed"
    gate()
    select_sheets(r)
    if not r.sheets:
        return "failed"
    gate()
    if not check_scale(r):
        return "needs_scale"
    gate()
    build_scope(r)
    gate()
    measured = do_measure(r)
    if measured == "needs_model_ok":
        return "needs_model_ok"
    if not measured:
        return "still_running"
    gate()
    do_assign(r)
    gate()
    q = do_quantities(r)
    r.quantities = q
    gate()
    r.reconciled = do_reconcile(r, q)
    gate()
    do_propose(r, q)
    p = r.proposed
    if p["shapes"] or p["revised"] or p["candidates"] or p["lines"] or p.get("by_tool"):
        return "done"
    return "none_proposed"
