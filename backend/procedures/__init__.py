"""Trade procedures: every trade's takeoff as the same 8 fixed steps in code (procedures.engine), each trade declaring
only its pieces (procedures.trades), the reply rendered from the receipt (procedures.receipt).

    run(project_id, trade, sheets=None, user=None, options=None) -> receipt (+ "text")

The agent only starts a procedure (agent tool run_takeoff) and recites its receipt."""
from .engine import run
from .receipt import render, view
from .trades import REGISTRY, names, resolve, table

__all__ = ["REGISTRY", "names", "render", "resolve", "run", "table", "view"]
