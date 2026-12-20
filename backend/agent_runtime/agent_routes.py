"""The routes the agent principal may call: an allow-list. Everything else answers 403 (``RequestPolicy``).

"The agent" is the MCP server's token and the in-app assistant's turn token (role ``agent``). It reaches the app through the
tool registry (``agent_tools.TOOLS``, which is also the MCP server's) and through a few calls the MCP client makes itself. So
the routes it may use are exactly those the registry's tool specs, handlers and contracts name, plus ``EXTRA`` below.

``ALLOWED`` is checked in (reviewable in a diff). ``derive()`` reads the same sources with ``ast`` and the contract JSON; a
test fails when a tool's route is not in ``ALLOWED`` (a new tool would be blocked) and when an entry of ``ALLOWED`` is neither
derived nor in ``EXTRA`` (a route would be open with no tool behind it). To change it: edit the tool, then run
``python -m agent_runtime.agent_routes`` from ``backend/`` and paste the output into ``ALLOWED``.

Paths only, not methods: the routes' own handlers keep their per-method rules (pencil-only writes, approvals, locks).
``{x}`` is one path segment.
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
# The modules whose specs and handlers build tool requests (agent_tools imports the rest of the registry from these).
TOOL_SOURCES = ("agent_tools.py", "reading/tool_specs.py", "learning_agent_tools.py", "specifications/tool_specs.py",
                "estimating_workspace_tools.py", "library_intake_tools.py", "inbox_tools.py", "trade_suites_tools.py")
CONTRACTS = ("agent_runtime/estimating_workspace_contracts.json", "agent_runtime/trade_suite_contracts.json",
             "agent_runtime/domain_contracts.json")

# What the agent calls that is not a registry tool's route, and why.
EXTRA = {
    "/api/health": "the MCP client's reachability probe",
    "/api/me": "who the token acts for",
    "/api/mcp/hello": "MCP discovery",
    "/api/mcp/whoami": "MCP identity",
    "/api/mcp/tools": "the tool list (the registry itself)",
    "/api/mcp/tools/{x}": "running a registry tool",
    "/api/mcp/ka/status": "Kentucky AI tools through the app",
    "/api/mcp/ka/tools": "Kentucky AI tools through the app",
    "/api/mcp/ka/call": "Kentucky AI tools through the app",
    "/api/reading/health": "the MCP client's Plan Indexer status probe",
    "GET /api/projects/{x}": "reading the project record it was given (an entry may name a method: \"GET /path\")",
    "GET /api/projects/{x}/model/rev": "the estimate revision an agent edit is based on (MCP modelRevision.js)",
    "GET /api/projects/{x}/agent-approvals/{x}": "the agent reads its own approval request's state; only a person decides it",
    "GET /api/projects/{x}/canvas/plan-scale": "the cache-only scale read at the start of a turn",
    "GET /api/projects/{x}/canvas/systems-snap": "the systems tracer's snap read (systems tools)",
    "GET /api/projects/{x}/canvas/systems-network": "the systems tracer's network read (systems tools)",
    "GET /api/projects/{x}/canvas/floor-model-open-areas": "the floor model's completion check (floor_auto.py)",
    "GET /api/projects/{x}/floor-model/jobs/{x}": "following a floor-model job (floor_auto.py)",
    "GET /api/projects/{x}/canvas/floor-model/{x}/events": "following a floor-model job's progress (floor_auto.py)",
    "PATCH /api/projects/{x}/questions/{x}": "withdrawing or revising the agent's own open question (the questions tools)",
    "DELETE /api/projects/{x}/questions/{x}": "withdrawing the agent's own open question (the questions tools)",
    "POST /api/projects/{x}/attachments": "MCP upload_documents kind=attachment: a proposal or bid sheet kept for the record, never parsed, free",
}

# Routes whose other methods the agent must never reach (DELETE /api/projects/{x} deletes the project): a tool spec naming
# one is allowed for its own method only ("PATCH /api/projects/{x}", rename_project), and a bare mention opens nothing.
METHOD_SCOPED = frozenset({"/api/projects/{x}"})

_SEGMENT = re.compile(r"\{[^}]*\}")


def normalise(path: str) -> str | None:
    """A route template with every ``{name}`` as ``{x}``; None for a bare prefix (``/api/projects/``)."""
    path = re.split(r"[?#]", path)[0]
    if not path.startswith("/api/") or path in ("/api/projects/",):
        return None
    return _SEGMENT.sub("{x}", path)


def derive() -> set[str]:
    out: set[str] = set()
    for name in TOOL_SOURCES:
        for node in ast.walk(ast.parse((BACKEND / name).read_text(encoding="utf-8"))):
            text = None
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                text = node.value
            elif isinstance(node, ast.JoinedStr):
                text = "".join(v.value if isinstance(v, ast.Constant) else "{x}" for v in node.values)
            if text and text.startswith("/api/") and (norm := normalise(text)) and norm not in METHOD_SCOPED:
                out.add(norm)
            if isinstance(node, ast.Dict):
                # a tool spec {"method": ..., "path": ...} naming a method-scoped route: that method only
                spec = {k.value: v.value for k, v in zip(node.keys, node.values)
                        if isinstance(k, ast.Constant) and isinstance(v, ast.Constant) and isinstance(v.value, str)}
                norm = normalise(spec.get("path") or "")
                if norm in METHOD_SCOPED and spec.get("method"):
                    out.add(f"{spec['method']} {norm}")

    def walk(value):
        if isinstance(value, dict):
            if isinstance(value.get("path"), str) and (norm := normalise(value["path"])):
                out.add(norm)
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)
    for name in CONTRACTS:
        walk(json.loads((BACKEND / name).read_text(encoding="utf-8")))
    return out


def compile_pattern(template: str) -> tuple[str | None, re.Pattern]:
    """Template -> regex. A ``{x}`` that is a whole segment is one segment; one glued to text (``parse{x}``) is any suffix
    inside the segment; a template ending in ``/`` is a prefix."""
    method, _, template = template.rpartition(" ")
    parts = []
    for segment in template.split("/"):
        if segment == "{x}":
            parts.append("[^/]+")
        elif "{x}" in segment:
            parts.append("[^/]*".join(re.escape(piece) for piece in segment.split("{x}")))
        else:
            parts.append(re.escape(segment))
    pattern = "/".join(parts)
    return (method or None), re.compile(pattern + ("(?:.*)" if template.endswith("/") else "/?"))


ALLOWED: tuple[str, ...] = (
    "/api/assistant/tool-catalog",
    "/api/inbox",
    "/api/inbox/{x}",
    "/api/inbox/{x}/action",
    "/api/inbox/{x}/quote",
    "/api/library",
    "/api/library/assistance/{x}",
    "/api/library/assistance/{x}/suggestion",
    "/api/library/costbook/records",
    "/api/library/intake/attachment",
    "/api/library/intake/{x}",
    "/api/library/intake/{x}/assemblies",
    "/api/library/intake/{x}/keep",
    "/api/library/intake/{x}/preview",
    "/api/materials/for-category",
    "/api/projects",
    "/api/projects/{x}/addenda",
    "/api/projects/{x}/addenda/{x}/changes",
    "/api/projects/{x}/addenda/{x}/item-suggestions",
    "/api/projects/{x}/ai-settings",
    "/api/projects/{x}/alternates",
    "/api/projects/{x}/assistant-notes",
    "/api/projects/{x}/bidsheet",
    "/api/projects/{x}/canvas/add-condition",
    "/api/projects/{x}/canvas/agent-candidate-analyses/{x}",
    "/api/projects/{x}/canvas/agent-candidates-image",
    "/api/projects/{x}/canvas/agent-candidates/analyze/{x}",
    "/api/projects/{x}/canvas/agent-candidates/combine",
    "/api/projects/{x}/canvas/agent-candidates/propose",
    "/api/projects/{x}/canvas/agent-candidates/propose-analysis",
    "/api/projects/{x}/canvas/agent-candidates/{x}",
    "/api/projects/{x}/canvas/agent-candidates/{x}/image",
    "/api/projects/{x}/canvas/agent-condition-trade",
    "/api/projects/{x}/canvas/agent-detect-rooms",
    "/api/projects/{x}/canvas/agent-markups",
    "/api/projects/{x}/canvas/agent-markups/edit",
    "/api/projects/{x}/canvas/agent-markups/link",
    "/api/projects/{x}/canvas/agent-one-click",
    "/api/projects/{x}/canvas/agent-open-sheet",
    "/api/projects/{x}/canvas/agent-operations/{x}",
    "/api/projects/{x}/canvas/agent-scale",
    "/api/projects/{x}/canvas/agent-shapes",
    "/api/projects/{x}/canvas/agent-shapes-from-walls",
    "/api/projects/{x}/canvas/agent-shapes/correct",
    "/api/projects/{x}/canvas/agent-shapes/revise",
    "/api/projects/{x}/canvas/agent-shapes/withdraw",
    "/api/projects/{x}/canvas/agent-symbol-count",
    "/api/projects/{x}/canvas/agent-trace-room",
    "/api/projects/{x}/canvas/agent-verdicts",
    "/api/projects/{x}/canvas/agent-verdicts/withdraw",
    "/api/projects/{x}/canvas/annotations",
    "/api/projects/{x}/canvas/ceiling-grid",
    "/api/projects/{x}/canvas/ceiling-takeoff",
    "/api/projects/{x}/canvas/commit",
    "/api/projects/{x}/canvas/concrete-card",
    "/api/projects/{x}/canvas/condition-height",
    "/api/projects/{x}/canvas/count-takeoff",
    "/api/projects/{x}/canvas/derive-base",
    "/api/projects/{x}/canvas/derive-transitions",
    "/api/projects/{x}/canvas/detect-pours",
    "/api/projects/{x}/canvas/doors-windows-takeoff",
    "/api/projects/{x}/canvas/drawn-doors",
    "/api/projects/{x}/canvas/duplicate-condition",
    "/api/projects/{x}/canvas/dxf",
    "/api/projects/{x}/canvas/earthwork-takeoff",
    "/api/projects/{x}/canvas/electrical-rollup",
    "/api/projects/{x}/canvas/elevation-wall-area",
    "/api/projects/{x}/canvas/export",
    "/api/projects/{x}/canvas/find-doors",
    "/api/projects/{x}/canvas/floor-model/start",
    "/api/projects/{x}/canvas/floor-model/{x}",
    "/api/projects/{x}/canvas/floor-model/{x}/click",
    "/api/projects/{x}/canvas/floor-takeoff",
    "/api/projects/{x}/canvas/framing-takeoff",
    "/api/projects/{x}/canvas/glazing-takeoff",
    "/api/projects/{x}/canvas/masonry-card",
    "/api/projects/{x}/canvas/painter-trim-takeoff",
    "/api/projects/{x}/canvas/plan-finishes",
    "/api/projects/{x}/canvas/plan-scale",
    "/api/projects/{x}/canvas/plan-search",
    "/api/projects/{x}/canvas/plumbing-rollup",
    "/api/projects/{x}/canvas/propose-condition-edit",
    "/api/projects/{x}/canvas/propose-condition-edit/withdraw",
    "/api/projects/{x}/canvas/quantity-check",
    "/api/projects/{x}/canvas/quantity-check{x}",
    "/api/projects/{x}/canvas/reconcile-rooms",
    "/api/projects/{x}/canvas/riser-diagram",
    "/api/projects/{x}/canvas/roll-setup",
    "/api/projects/{x}/canvas/roof-accessories",
    "/api/projects/{x}/canvas/roof-takeoff",
    "/api/projects/{x}/canvas/room-finish-schedule",
    "/api/projects/{x}/canvas/run-takeoff",
    "/api/projects/{x}/canvas/set-multiplier",
    "/api/projects/{x}/canvas/shape-review",
    "/api/projects/{x}/canvas/sheet-compare",
    "/api/projects/{x}/canvas/sheet-image",
    "/api/projects/{x}/canvas/sheet-lines",
    "/api/projects/{x}/canvas/sheet-text",
    "/api/projects/{x}/canvas/sheet-vectors",
    "/api/projects/{x}/canvas/siding-takeoff",
    "/api/projects/{x}/canvas/soffit-fascia-takeoff",
    "/api/projects/{x}/canvas/source-evidence",
    "/api/projects/{x}/canvas/split-condition",
    "/api/projects/{x}/canvas/stitches",
    "/api/projects/{x}/canvas/stitches/{x}/align",
    "/api/projects/{x}/canvas/symbol-sweep",
    "/api/projects/{x}/canvas/systems",
    "/api/projects/{x}/canvas/systems-image",
    "/api/projects/{x}/canvas/systems-measure",
    "/api/projects/{x}/canvas/systems-stops",
    "/api/projects/{x}/canvas/trace-line",
    "/api/projects/{x}/canvas/trace-open-area",
    "/api/projects/{x}/canvas/trade-takeoff",
    "/api/projects/{x}/canvas/wall-finish-takeoff",
    "/api/projects/{x}/canvas/wall-model",
    "/api/projects/{x}/condition-report",
    "/api/projects/{x}/corrections",
    "/api/projects/{x}/coverage-edit",
    "/api/projects/{x}/coverage-lookup",
    "/api/projects/{x}/cross-reference",
    "/api/projects/{x}/edit",
    "/api/projects/{x}/estimate",
    "/api/projects/{x}/estimate-changes",
    "/api/projects/{x}/estimate-proposals",
    "/api/projects/{x}/estimate-review/context",
    "/api/projects/{x}/estimate-review/evidence",
    "/api/projects/{x}/estimate-review/proposals",
    "/api/projects/{x}/estimate-template/apply",
    "/api/projects/{x}/estimate-template/preview",
    "/api/projects/{x}/estimating-rules",
    "/api/projects/{x}/exports/takeoff.{x}",
    "/api/projects/{x}/floor-model",
    "/api/projects/{x}/learning-agent/memory",
    "/api/projects/{x}/learning-agent/review",
    "/api/projects/{x}/learning-agent/workflows",
    "/api/projects/{x}/library",
    "/api/projects/{x}/model-records",
    "/api/projects/{x}/parse",
    "/api/projects/{x}/parse-estimate",
    "/api/projects/{x}/parse-status",
    "/api/projects/{x}/parse{x}",
    "/api/projects/{x}/plan-index",
    "/api/projects/{x}/priced-estimate",
    "/api/projects/{x}/project-info",
    "/api/projects/{x}/project-info/from-plans",
    "/api/projects/{x}/proposal",
    "/api/projects/{x}/proposal/email-draft",
    "/api/projects/{x}/purchase-orders",
    "/api/projects/{x}/quantity-edit",
    "/api/projects/{x}/questions",
    "/api/projects/{x}/reading/",
    "/api/projects/{x}/reading/query-table",
    "/api/projects/{x}/record-answer",
    "/api/projects/{x}/record/correct-request",
    "/api/projects/{x}/resolve-tag",
    "/api/projects/{x}/rfi",
    "/api/projects/{x}/rfi-package",
    "/api/projects/{x}/rfi/{x}",
    "/api/projects/{x}/rfi/{x}/email",
    "/api/projects/{x}/rfis",
    "/api/projects/{x}/rfq",
    "/api/projects/{x}/scope/duplicates",
    "/api/projects/{x}/scope/merge",
    "/api/projects/{x}/hvac-model/review",
    "/api/projects/{x}/sheet-graph",
    "/api/projects/{x}/sheet-revisions/link",
    "/api/projects/{x}/specifications",
    "/api/projects/{x}/specifications/clause",
    "/api/projects/{x}/specifications/coverage",
    "/api/projects/{x}/specifications/index",
    "/api/projects/{x}/specifications/instructions",
    "/api/projects/{x}/specifications/instructions/{x}/context",
    "/api/projects/{x}/specifications/quote",
    "/api/projects/{x}/specifications/requirements",
    "/api/projects/{x}/specifications/requirements/{x}/context",
    "/api/projects/{x}/specifications/search",
    "/api/projects/{x}/specifications/section",
    "/api/projects/{x}/specifications/sections",
    "/api/projects/{x}/specifications/article",
    "/api/projects/{x}/specifications/trade",
    "/api/projects/{x}/specifications/trades",
    "/api/projects/{x}/takeoff-method",
    "/api/projects/{x}/takeoff-sheets/preview",
    "/api/projects/{x}/tool-catalog",
    "/api/projects/{x}/upload",
    "/api/settings",
    "PATCH /api/projects/{x}",
)

_COMPILED: list[tuple[str | None, re.Pattern]] = []


def allowed(path: str, method: str = "GET") -> bool:
    """May the agent call this path? Only ``/api/`` paths are gated (the app's pages and files are not the API)."""
    if not path.startswith("/api/"):
        return True
    if not _COMPILED:
        _COMPILED.extend(compile_pattern(t) for t in (*ALLOWED, *EXTRA))
    return any((m is None or m == method) and p.fullmatch(path) for m, p in _COMPILED)


if __name__ == "__main__":
    print("ALLOWED: tuple[str, ...] = (")
    for route in sorted(derive()):
        print(f'    "{route}",')
    print(")")
