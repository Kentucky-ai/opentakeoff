"""Read-only questions a procedure asks the project record (backend/project_record): sheets with their meta, codes in
a trade's scope with their rows and legends, rooms with their tags on a sheet and the finish codes linked to them,
legends and scope keys of a sheet. Nothing here reads a drawing."""
from __future__ import annotations

import re

from project_record.schema import canonical


def center(b):
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


class RecordView:
    def __init__(self, record: dict | None):
        self.record = record or {}
        self.entities: dict = self.record.get("entities") or {}
        self.links: dict = self.record.get("links") or {}
        self._by_kind: dict = {}
        for e in self.entities.values():
            self._by_kind.setdefault(e.get("kind"), []).append(e)

    @property
    def ready(self) -> bool:
        return bool(self.entities) and self.record.get("state") != "failed"

    def of_kind(self, kind: str) -> list[dict]:
        return self._by_kind.get(kind, [])

    def get(self, eid: str) -> dict | None:
        return self.entities.get(eid)

    def linked(self, eid: str, rel: str | None = None, *, direction: str = "any") -> list[tuple[dict, dict]]:
        """[(link, other entity)] of an entity, by relation and direction (out: eid is `from`)."""
        e = self.entities.get(eid)
        out = []
        for lid in (e or {}).get("links") or []:
            lk = self.links.get(lid)
            if not lk or (rel and lk["rel"] != rel):
                continue
            if direction == "out" and lk["from"] != eid or direction == "in" and lk["to"] != eid:
                continue
            other = self.entities.get(lk["to"] if lk["from"] == eid else lk["from"])
            if other:
                out.append((lk, other))
        return out

    # ── sheets ──────────────────────────────────────────────────────────────

    def sheets(self, current: bool = True) -> list[dict]:
        rows = [e for e in self.of_kind("sheet") if not (current and (e.get("facts") or {}).get("superseded_by"))]
        return sorted(rows, key=lambda e: ((e["facts"].get("number") or "~"), e["key"]))

    def sheet(self, key: str) -> dict | None:
        for k in (key, key.removesuffix("#1"), key + "#1" if "#" not in key else key):
            e = self.entities.get(f"sheet:{k}")
            if e:
                return e
        return None

    def sheet_label(self, key: str) -> str:
        e = self.sheet(key)
        return ((e or {}).get("facts") or {}).get("number") or key

    @staticmethod
    def titles(sheet: dict) -> list[str]:
        f = sheet.get("facts") or {}
        return [t for t in [f.get("title") or "", *(f.get("view_titles") or [])] if t]

    # ── codes ───────────────────────────────────────────────────────────────

    def code_rows(self, code_id: str) -> list[dict]:
        return [o for lk, o in self.linked(code_id, "defined_by", direction="out") if o["kind"] == "row"]

    def code_legends(self, code_id: str) -> list[dict]:
        return [o for lk, o in self.linked(code_id, "defined_by", direction="out") if o["kind"] == "legend"]

    def row_schedule(self, row: dict) -> dict | None:
        return self.entities.get((row.get("facts") or {}).get("schedule") or "")

    def code_text(self, code: dict) -> str:
        """The code's printed words: its label, its rows' cells and its legends' descriptions."""
        parts = [code.get("label") or ""]
        for r in self.code_rows(code["id"]):
            parts += [str(v) for v in ((r.get("facts") or {}).get("cells") or {}).values()]
            parts.append((r.get("facts") or {}).get("table_title") or "")
        for lg in self.code_legends(code["id"]):
            parts += [(lg.get("facts") or {}).get("description") or "", (lg.get("facts") or {}).get("legend_title") or ""]
        return " ".join(p for p in parts if p)

    def code_sheets(self, code_id: str) -> set[str]:
        e = self.entities.get(code_id) or {}
        out = set(e.get("sheet_ids") or [])
        out |= {o["key"] for lk, o in self.linked(code_id, "shown_on") if o["kind"] == "sheet"}
        return out

    def code_rooms(self, code_id: str) -> list[dict]:
        return [o for lk, o in self.linked(code_id, "located_in", direction="out") if o["kind"] == "room"]

    def code_for_key(self, key: str, families=()) -> dict | None:
        """The code entity a printed mark names (CPT-1, CPT1), within ``families`` when several homonyms exist."""
        k = canonical(key)
        if not k:
            return None
        hits = [e for e in self.of_kind("code") if e["key"].split("@")[0] == k
                or k in [canonical(a) for a in (e["facts"].get("aliases") or [])]]
        if families:
            fam = [e for e in hits if e["facts"].get("family") in families]
            hits = fam or hits
        return hits[0] if len(hits) == 1 else (hits[0] if hits and families else None)

    def conditions_of_code(self, code_id: str) -> list[str]:
        return [o["key"] for lk, o in self.linked(code_id, "for_code") if o["kind"] == "condition"]

    # ── rooms ───────────────────────────────────────────────────────────────

    def rooms_on(self, sheet_key: str) -> list[tuple[dict, list]]:
        """[(room entity, tag bbox)] for every room tag the record places on this sheet."""
        keys = {sheet_key, sheet_key.removesuffix("#1"), sheet_key + "#1"}
        out = []
        for room in self.of_kind("room"):
            for src in room.get("sources") or []:
                if src.get("sheet_id") in keys and src.get("bbox_norm") and str(src.get("via") or "") != "room_finish_row":
                    out.append((room, src["bbox_norm"]))
        return out

    def room_codes(self, room_id: str, families=()) -> list[tuple[dict, dict]]:
        """[(code, link)] of the finish codes linked to a room (schedule cell, finish plan stack, person)."""
        out = []
        for lk, o in self.linked(room_id, "located_in", direction="in"):
            if o["kind"] == "code" and (not families or o["facts"].get("family") in families):
                out.append((o, lk))
        return out

    # ── legends and scope keys ─────────────────────────────────────────────

    def legends_on(self, sheet_key: str, kinds=()) -> list[dict]:
        keys = {sheet_key, sheet_key.removesuffix("#1"), sheet_key + "#1"}
        return [e for e in self.of_kind("legend") if set(e.get("sheet_ids") or []) & keys
                and (not kinds or (e.get("facts") or {}).get("kind") in kinds)]

    def legends(self, kinds=(), title: str = "") -> list[dict]:
        rx = re.compile(title, re.I) if title else None
        return [e for e in self.of_kind("legend") if (not kinds or (e.get("facts") or {}).get("kind") in kinds)
                and (rx is None or rx.search((e.get("facts") or {}).get("legend_title") or ""))]

    def scope_keys_on(self, sheet_key: str) -> list[dict]:
        keys = {sheet_key, sheet_key.removesuffix("#1"), sheet_key + "#1"}
        return [e for e in self.of_kind("scope_key") if set(e.get("sheet_ids") or []) & keys]

    def unresolved(self, kinds=()) -> list[dict]:
        return [u for u in self.record.get("unresolved") or [] if not kinds or u.get("kind") in kinds]
