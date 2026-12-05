"""What a procedure needs from the rest of the server, behind one small interface so a test can stand it in:
the record, the canvas, the scale, conditions, the agent tools (loopback, the person's own authorization), the legend
matcher, the floor callouts, base / transitions, and the record refresh.

Writes go through the agent routes (propose_takeoff, revise_proposal, raise_decision, propose_candidates and the
add-condition route): the same auth, sheet scope, metering and pencil contract as every other takeoff write."""
from __future__ import annotations

import logging
import time
from pathlib import Path

log = logging.getLogger("spline.procedures")


class ToolFailed(RuntimeError):
    pass


class Platform:
    """The interface (the server's implementation is ServerPlatform; tests use their own)."""

    project_id: str = ""
    project_dir: Path | None = None

    def record(self) -> dict | None: ...
    def canvas(self) -> dict: ...
    def scale(self, sheet: str) -> dict: ...           # {"state": "set" | "set_now" | "missing", "label"?}
    def scale_offer(self, sheet: str) -> dict | None: ...
    def package_id(self, trade: str) -> str: ...
    def add_condition(self, body: dict) -> dict: ...    # {"condition_id", "already"?} or raises ToolFailed
    def tool(self, name: str, args: dict) -> dict: ...  # raises ToolFailed
    def match_hatch(self, sheet: str, polygon) -> list: ...
    def callouts(self, sheet: str) -> list: ...
    def base_step(self, sheets: list) -> dict: ...
    def transitions_step(self, sheets: list) -> tuple: ...
    def refresh(self) -> bool: ...
    def company_waste_pct(self) -> float: ...
    def sleep(self, s: float) -> None:
        time.sleep(s)


class ServerPlatform(Platform):
    def __init__(self, project_id: str, caller, *, project_dir: Path | None = None):
        import store
        self.project_id = project_id
        self.caller = caller                # floor_auto.TurnCaller / Loopback: .tool(name, args), .post(name, path, body)
        self.project_dir = Path(project_dir) if project_dir else store.PROJECTS_DIR / project_id

    def record(self) -> dict | None:
        from project_record import storage
        try:
            return storage.ensure(self.project_dir)
        except Exception:   # noqa: BLE001 - stated in the receipt, never a crash
            log.warning("procedures: record unreadable for %s", self.project_id, exc_info=True)
            return None

    def canvas(self) -> dict:
        import main
        with main.project_write_lock(self.project_id), main._ANN_LOCK:
            return main._read_annotations(self.project_id)

    def scale(self, sheet: str) -> dict:
        """{"state", "label"?, "confirmed"?, "printed"?, "confirmed_by"?, "why"?}: where the scale came from rides along so
        the reply can say it ("1/4\" = 1'-0\", printed on A-101, confirmed by the Assistant"), never just "confirmed"."""
        import floor_auto
        import main
        if not floor_auto.scale_missing(self.project_id, sheet):
            return {"state": "set", **self._origin(sheet)}
        got = main.ensure_verified_scale(self.project_id, sheet)      # a printed / verified read, never a guess
        if not got:
            return {"state": "missing"}
        return {"state": "set_now", "label": got.get("label"), "confirmed": got.get("confirmed", True),
                "printed": bool(got.get("printed", True)), "confirmed_by": got.get("confirmed_by") or None,
                "why": got.get("why") or "",
                **({"auto": True, "origin": got.get("origin"), "auto_said": got.get("said"), "view_title": got.get("view_title"),
                    "single_source": bool(got.get("single_source"))} if got.get("auto") else {})}

    def _origin(self, sheet: str) -> dict:
        """What the canvas records of a sheet's set scale: its label, whether it is confirmed and by whom, printed or not."""
        try:
            from procedures.measure import _keys
            entry = next((x for x in self.canvas().get("sheets") or [] if isinstance(x, dict) and x.get("sheet_id") in _keys(sheet)), None)
        except Exception:   # noqa: BLE001 - provenance is a courtesy
            entry = None
        o = (entry or {}).get("scale_origin") if isinstance((entry or {}).get("scale_origin"), dict) else {}
        if not o:
            return {}
        by = ("agent" if o.get("actor") == "agent" or o.get("via") == "mcp/agent" else "assistant" if o.get("actor") == "assistant"
              else "person") if o.get("confirmed", True) is not False else None
        printed = bool(o.get("printed")) or o.get("via") in ("verified_read", "printed_unconfirmed")
        auto = o.get("auto_read") if o.get("via") == "auto_printed" and isinstance(o.get("auto_read"), dict) else None
        if auto:
            import auto_scale
            return {"label": o.get("selected_label"), "confirmed": True, "confirmed_by": "assistant", "printed": True,
                    "auto": True, "origin": auto_scale.ORIGIN_SAID, "view_title": auto.get("view_title") or "",
                    "single_source": bool(auto.get("single_source")),
                    "auto_said": auto_scale.said(o.get("selected_label") or "", auto.get("sheet") or sheet,
                                                 {"title": auto.get("view_title"), "single_source": auto.get("single_source"),
                                                  "agree": next((w for w in str(auto.get("why") or "").split("; ")
                                                                 if "dimension lines agree" in w), "")}),
                    "why": auto.get("why") or ""}
        return {"label": o.get("selected_label"), "confirmed": o.get("confirmed", True) is not False, "confirmed_by": by,
                "printed": printed, "why": str(((o.get("verified") or o.get("read") or {}) if isinstance(o.get("verified") or o.get("read"), dict) else {}).get("why") or "")}

    def scale_choices(self, sheet: str) -> dict:
        """Why the sheet's printed scale was not applied by itself, and the one-click choices from the views it prints
        (auto_scale.decide): {"reason", "why", "choices": [{label, title}]}."""
        try:
            import auto_scale
            d = auto_scale.decide(self.project_id, sheet)
        except Exception:   # noqa: BLE001
            return {}
        return {"reason": d.get("reason"), "why": d.get("why") or "", "choices": d.get("choices") or []}

    def scale_offer(self, sheet: str) -> dict | None:
        try:
            import scale_offers
            return scale_offers.scale_offer(self.project_id, sheet, cached_only=True)
        except Exception:   # noqa: BLE001
            return None

    def package_id(self, trade: str) -> str:
        if not trade:
            return ""
        import main
        return main._trade_package_id(self.project_id, trade)

    def add_condition(self, body: dict) -> dict:
        import floor_auto
        try:
            return self.caller.post("add_condition", "/canvas/add-condition", body)
        except floor_auto.ToolFailed as error:
            raise ToolFailed(str(error)) from error

    def tool(self, name: str, args: dict) -> dict:
        import floor_auto
        try:
            return self.caller.tool(name, args)
        except floor_auto.ToolFailed as error:
            raise ToolFailed(str(error)) from error

    def match_hatch(self, sheet: str, polygon) -> list:
        import legend_index
        return legend_index.match_hatch(self.project_dir, sheet, polygon)

    def callouts(self, sheet: str) -> list:
        import floor_auto
        return floor_auto.floor_callouts(self.project_dir, sheet)

    def base_step(self, sheets: list) -> dict:
        import floor_auto
        return floor_auto.base_step(self.project_id, sheets, self.caller)

    def transitions_step(self, sheets: list) -> tuple:
        import floor_auto
        return floor_auto.transitions_step(self.project_id, sheets, self.caller)

    def refresh(self) -> bool:
        import project_record
        return project_record.refresh(self.project_id, "canvas")

    def company_waste_pct(self) -> float:
        import waste_rules
        try:
            return float(waste_rules.company_default_pct() or 0.0)
        except Exception:   # noqa: BLE001
            return 0.0
