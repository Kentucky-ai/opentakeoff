## What and why

## Evidence
<!-- Screenshots/video for visible changes; commands + output for backend/engine changes. -->

## Checklist
- [ ] `cd backend && python -m pytest -q` (no new failures)
- [ ] `cd frontend && npm run build`; node suites pass
- [ ] New `/api/*` route is authenticated (or deliberately added to the public allowlist in `backend/tests/test_route_auth.py`)
- [ ] No customer data, vendor prices, real company/person names, keys or `.env` files in the diff
- [ ] Docs updated (`docs/`) if deploy, security or operations behavior changed
- [ ] I have signed the [Contributor License Agreement](../CLA.md) (the CLA bot asks on your first pull request)
