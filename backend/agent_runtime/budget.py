"""Bound tool attempts and nested backend requests within one assistant turn."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
import time
import json
import hashlib
from typing import Callable


class BudgetExceeded(RuntimeError):
    # 2026-10-18 (Office, turn 410f5c): a call refused only because the per-turn deadline or tool budget was already
    # spent never ran and is safe to repeat next round. The trace shows it as "deferred", not as a red error.
    deferred = False


class BudgetDeferred(BudgetExceeded):
    deferred = True


@dataclass
class ExecutionBudget:
    deadline: float
    max_tool_calls: int
    max_operations: int
    clock: Callable[[], float] = field(default=time.monotonic, repr=False)
    stopped: Callable[[], bool] = field(default=lambda: False, repr=False)
    tool_calls: int = 0
    operations: int = 0
    attempts: dict = field(default_factory=dict)
    # set when a slow write tool was deferred to the next time segment (agent_tools._defer_if_too_late): that segment's
    # end does not count against the turn's continuation segments (assistant._run_loop_body)
    deferred_tool: str = ""
    # the stream route (keep-alives, no proxy ceiling): floor_takeoff may wait there until the floor model is done
    streamed: bool = False
    floor_until: float = 0.0    # while floor_takeoff collects a running job on the stream route: when it stops collecting

    def remaining(self) -> float:
        return max(0.0, self.deadline - self.clock())

    def exhausted(self) -> bool:
        return (self.remaining() <= 0 or self.tool_calls >= self.max_tool_calls
                or self.operations >= self.max_operations)

    def _check(self) -> None:
        if self.stopped():
            raise BudgetExceeded("stopped by the person before this operation ran")
        if self.remaining() <= 0:
            raise BudgetDeferred("execution deadline spent; this operation did not run")

    def begin_tool(self, name=None, arguments=None, project_id=None) -> None:
        self._check()
        if name in {'detect_rooms','trace_room','trace_line','symbol_sweep','query_table',
                    'search_drawings','find_text','schedule_plan_match','start_parse',
                    'search_specifications','read_spec_section','read_spec_clause','read_spec_article','get_spec_trade_packet'}:
            identity=hashlib.sha256(json.dumps([project_id,name,arguments],sort_keys=True,
                separators=(',',':'),default=str).encode()).hexdigest()
            attempts=self.attempts.get(identity,0)
            if attempts>=2:
                raise BudgetExceeded('identical analysis input already attempted twice; use a smaller region, another method or the manual tool')
            self.attempts[identity]=attempts+1
        if self.tool_calls >= self.max_tool_calls or self.operations >= self.max_operations:
            raise BudgetDeferred("tool or operation budget spent; this call did not run")
        self.tool_calls += 1

    def begin_operation(self, timeout: float) -> float:
        self._check()
        if self.operations >= self.max_operations:
            raise BudgetDeferred("backend operation budget spent; this request did not run")
        self.operations += 1
        return min(timeout, self.remaining())


_CURRENT: ContextVar[ExecutionBudget | None] = ContextVar("agent_execution_budget", default=None)


def current_budget() -> ExecutionBudget | None:
    return _CURRENT.get()


@contextmanager
def budget_scope(budget: ExecutionBudget):
    token = _CURRENT.set(budget)
    try:
        yield
    finally:
        _CURRENT.reset(token)
