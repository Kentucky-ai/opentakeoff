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
        import floor_auto
        import main
        if not floor_auto.scale_missing(self.project_id, sheet):
            return {"state": "set"}
        got = main.ensure_verified_scale(self.project_id, sheet)      # a printed / verified read, never a guess
        return {"state": "set_now", "label": got.get("label")} if got else {"state": "missing"}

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
