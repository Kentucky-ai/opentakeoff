#!/usr/bin/env python3
"""Mint / revoke / list personal agent tokens (backend/agent_tokens.py).

Run on the machine that holds the workspace:

    python scripts/agent_token.py mint "Sam Estimator"    # prints the token ONCE
    python scripts/agent_token.py revoke "Sam Estimator"
    python scripts/agent_token.py list

The token goes in that person's MCP install as SPLINE_AGENT_TOKEN. Minting again
for the same name replaces their old token.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

import agent_tokens  # noqa: E402


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    name = argv[2].strip() if len(argv) > 2 else ""
    if cmd == "list":
        for h in agent_tokens.holders():
            print(f"{h['name']}\t{h['created']}")
        return 0
    if cmd == "mint" and name:
        try:
            print(agent_tokens.mint(name))
        except ValueError as e:
            print(e, file=sys.stderr)
            return 1
        return 0
    if cmd == "revoke" and name:
        print("revoked" if agent_tokens.revoke(name) else "no token for that name")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
