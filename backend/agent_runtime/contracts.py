"""Canonical contracts for the ID proposal/recovery family, consumed by Python and MCP."""
import json
from pathlib import Path

from agent_runtime.validation import _validate, ContractViolation

TOOLS = json.loads(Path(__file__).with_name("domain_contracts.json").read_text())["tools"]


def schema(name: str, mode: str) -> dict:
    return TOOLS[name][mode]


def validate_domain(name: str, value) -> None:
    contract = TOOLS.get(name, {}).get("output")
    if contract:
        _validate(contract, value, "result.json")
    if name == "combine_candidates" and ("repair" in value) == ("linear_repair" in value):
        raise ContractViolation("result.json: exactly one area or linear repair receipt is required")
    if name == "propose_candidates":
        size = value["proposed"]
        if any(len(value[k]) != size for k in ("shape_ids", "candidate_ids", "quantities")):
            raise ContractViolation("result.json: proposal count, IDs and quantities must agree")
