"""What a server takeoff tool read to produce its result, in a few hundred characters (`read` on the tool result).

Live 2026-10-18 (test workspace, 30 h, 55 assistant runs): after floor_takeoff said "done", runs still looked at the sheet
image, searched the drawings, read the room finish schedule and queried its table (run 410f5c: 8 reading/looking calls
before the first add_condition) because the result never said which schedule the server used, which rows matched which
rooms, or what was left. This note says that, so the model has nothing to re-read: `settled` is true when nothing is
unresolved and the result can be reported as is. It reads the plan index only (no PDF, no model) and never raises."""
from __future__ import annotations

import logging
from pathlib import Path

log = logging.getLogger("spline")

MAX_ROOMS = 40            # rooms listed by name; the rest are counted
TOOLS = frozenset({"floor_takeoff", "wall_finish_takeoff", "count_takeoff", "trade_takeoff", "derive_base",
                   "derive_transitions"})
_WALL_HEADS = ("WALLS", "WALL", "WALL FINISH", "WALL FINISHES")
_COMPASS_HEADS = ("NORTH", "EAST", "SOUTH", "WEST")   # one column per wall, keyed by the compass word
_HEIGHT_HEADS = ("CLG. HT. A.F.F.", "CLG HT", "CLG. HT.", "CEILING HEIGHT", "CLG HEIGHT", "HEIGHT", "CLG. HGT.")


def _title(t: dict) -> str:
    title = t.get("title")
    return str((title or {}).get("text") if isinstance(title, dict) else title or "")


def _room_tables(graph: dict) -> list[dict]:
    try:
        import wall_openings
        is_door = wall_openings._is_door_table
    except Exception:   # noqa: BLE001
        is_door = lambda t: False   # noqa: E731
    return [t for t in graph.get("tables") or [] if t.get("kind") == "room-finish" and not is_door(t)]


def sources(graph: dict) -> list[dict]:
    """The room finish schedules the server reads: [{sheet, title, rows}]."""
    return [{"sheet": t.get("sheet"), "title": _title(t)[:40] or "room finish schedule", "rows": len(t.get("rows") or [])}
            for t in _room_tables(graph)]


def _cells(row: dict) -> dict:
    return {str(k).strip().upper(): str((v or {}).get("text") or "").strip() if isinstance(v, dict) else ""
            for k, v in (row.get("cells") or {}).items()}


def rows_by_room(graph: dict) -> dict:
    """room number -> {floor, base, walls, height} (first row wins, as the takeoff tools do)."""
    out: dict = {}
    for t in _room_tables(graph):
        for r in t.get("rows") or []:
            key = str(r.get("key") or "").strip().upper()
            if not key or key in out:
                continue
            cells = _cells(r)
            pick = lambda *heads: next((cells[h] for h in heads if cells.get(h)), "")   # noqa: E731
            starts = lambda p: next((v for h, v in cells.items() if h.startswith(p) and v), "")   # noqa: E731
            walls = pick(*_WALL_HEADS) or " / ".join(dict.fromkeys(cells[h] for h in _COMPASS_HEADS if cells.get(h)))
            out[key] = {"floor": starts("FLOOR")[:30], "base": starts("BASE")[:30], "walls": walls[:30],
                        "height": pick(*_HEIGHT_HEADS)[:12]}
    return out


def _listing(matches: list[str]) -> str:
    shown = matches[:MAX_ROOMS]
    return ";".join(shown) + (f";+{len(matches) - MAX_ROOMS} more" if len(matches) > MAX_ROOMS else "")


def _plan_tags(project_dir: Path, sheet: str, graph: dict) -> list[str]:
    import floor_model_check
    index = floor_model_check.sheet_index(project_dir, sheet, graph=graph)
    seen = []
    for t in (index or ([], [], {}))[0]:
        tag = str(t["tag"]).strip().upper()
        if tag not in seen:
            seen.append(tag)
    return seen


def _needs(payload: dict) -> list[str]:
    out = []
    for n in payload.get("needs_you") or []:
        if isinstance(n, dict):
            out.append(str(n.get("room") or n.get("why") or "")[:60])
    return [x for x in out if x]


def note(project_dir: Path, name: str, args: dict, payload) -> dict | None:
    """The `read` block for one successful takeoff result, or None when there is nothing to add."""
    if name not in TOOLS or not isinstance(payload, dict) or payload.get("is_error"):
        return None
    try:
        return _note(Path(project_dir), name, args or {}, payload)
    except Exception:   # noqa: BLE001 - a note is a convenience; the result stands without it
        log.warning("takeoff read note failed for %s", name, exc_info=True)
        return None


def _note(project_dir: Path, name: str, args: dict, payload: dict) -> dict | None:
    status = payload.get("status")
    if name in ("floor_takeoff", "wall_finish_takeoff"):
        if status != "done":
            return None     # running / fallback / no_rooms already say what to do next
        import plan_index
        try:
            graph = plan_index.graph(project_dir) or {}
        except Exception as exc:
            if type(exc).__name__ == "PaidFeatureLocked":
                return None
            raise
        srcs = sources(graph)
        table = rows_by_room(graph)
        tags = _plan_tags(project_dir, str(args.get("sheet_id") or payload.get("sheet_id") or ""), graph)
        wall = name == "wall_finish_takeoff"
        matched, no_row = [], []
        for tag in tags:
            row = table.get(tag) or {}
            if wall and row.get("walls"):
                matched.append(f"{tag}={row['walls']}" + (f"@{row['height']}" if row.get("height") else ""))
            elif not wall and row.get("floor"):
                matched.append(f"{tag}={row['floor']}" + (f"/{row['base']}" if row.get("base") else ""))
            else:
                no_row.append(tag)
        unresolved = _needs(payload) + ([f"no {'wall' if wall else 'floor'} code in the schedule: " + ",".join(no_row[:12])]
                                        if no_row else [])
        return {"schedule": srcs, "room_tags_on_sheet": len(tags), "matched": _listing(matched),
                "unresolved": unresolved[:12], "settled": not unresolved,
                "use": "server's reading; re-read or re-view only what is unresolved"}
    if name == "count_takeoff":
        if status != "done":
            return None
        rows = payload.get("counts") or []
        unresolved = [f"{m} not on this sheet" for m in payload.get("marks_not_on_sheet") or []][:12]
        unresolved += (payload.get("schedule_differences") or [])[:6]
        return {"marks": len(rows), "counted": ";".join(f"{r['mark']}={r['tags']}" for r in rows if r.get("tags"))[:300],
                "unresolved": unresolved, "settled": not unresolved,
                "use": "tag hits per mark; look only at unresolved"}
    if name == "trade_takeoff":
        if status != "done":
            return None
        unresolved = [f"{m} not tagged" for m in payload.get("marks_not_tagged") or []][:12]
        unresolved += (payload.get("schedule_differences") or [])[:6]
        return {"unresolved": unresolved, "settled": not unresolved,
                "use": "schedules and counts above are what the server read; look only at unresolved"}
    if name == "derive_base":
        rooms = payload.get("rooms") or []
        withheld = payload.get("withheld") or []
        return {"basis": f"{len(rooms)} room ring(s) from floor shapes, {payload.get('total_lf')} LF net",
                "unresolved": [str(w.get("reason") or w.get("why") or w)[:80] if isinstance(w, dict) else str(w)[:80]
                               for w in withheld][:8], "settled": not withheld,
                "use": "Derived from the rooms already on the canvas: report it; look at the sheet only for a withheld room."}
    if name == "derive_transitions":
        return {"basis": f"{payload.get('proposed', 0)} butt-joint run(s) from adjacent floor shapes",
                "withheld_across_walls": len(payload.get("withheld") or []), "settled": True,
                "use": "Withheld runs are adjacency across a wall (door-threshold scope): report them; no sheet image needed."}
    return None


_VERIFY = "Verify with a get_sheet_image overlay — "


def soften(name: str, payload: dict) -> dict:
    """derive_base's own note tells the model to verify with a sheet-image overlay after every call; the read block says
    when a look is warranted, so the standing instruction goes (the rest of the note stays)."""
    note_text = payload.get("note")
    if name == "derive_base" and isinstance(note_text, str) and _VERIFY in note_text:
        return {**payload, "note": note_text.replace(_VERIFY, "Look at the sheet only for a withheld room — ")}
    return payload


def line(project_dir: Path, sheet: str, needs: int = 0) -> str:
    """The floor read block as one plain line (for notes that are text, not a tool result)."""
    n = note(project_dir, "floor_takeoff", {"sheet_id": sheet}, {"status": "done", "needs_you": [{"room": f"{needs} needs_you row(s) above"}] if needs else []})
    if not n:
        return ""
    src = "; ".join(f"{x['sheet']} {x['title']!r} {x['rows']} rows" for x in n["schedule"]) or "no room finish schedule indexed"
    state = "settled: report it, do not re-search, re-read the schedule or re-view the sheet" if n["settled"] else \
        "unresolved (look/read only for these): " + " | ".join(n["unresolved"])
    return f"- read ({sheet}): schedule {src}; room=floor/base {n['matched'] or 'none matched'}; {state}"
