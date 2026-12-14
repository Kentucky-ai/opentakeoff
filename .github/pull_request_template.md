<!-- Read CONTRIBUTING.md first. A PR shows that it works: fill in every section. Delete these comments. -->

## What and why
<!-- What changed, and the problem it solves. Link the issue: Closes #123 -->

## How I verified it
<!-- Which checks you ran, on which plans, and what you looked at in the running app. -->

## Evidence
<!-- Visible change: a screenshot of each surface you changed, a recording for a flow.
     Engine, reader or MCP change: the exact-output check, a before/after table, and the command that reproduces it. -->

## Notes for the reviewer
<!-- Coordinate spaces, limits chosen on purpose, and anything you did NOT verify (write "unverified"). -->

## Checklist
- [ ] One change in this PR (a feature, a fix or a refactor, not several)
- [ ] `cd backend && python -m pytest -q -n auto` passes with no new failures
- [ ] `cd frontend && npm run build` passes, and the Node suites (`for f in scripts/test_*.mjs; do node "$f"; done`) pass
- [ ] `cd mcp && npm test` passes, if I touched `mcp/`
- [ ] No test was weakened, skipped or deleted to make it pass
- [ ] A new `/api/*` route is authenticated, or deliberately added to the public allowlist in `backend/tests/test_route_auth.py`
- [ ] No customer data, vendor prices, real client/company/person names, keys, private hostnames or `.env` files in the diff or the evidence
- [ ] New dependencies have AGPL-compatible licences and a line in `THIRD-PARTY-NOTICES.md`
- [ ] Docs updated if the steps a user follows changed
- [ ] I have agreed to the [Contributor License Agreement](../CLA.md) (link: )
