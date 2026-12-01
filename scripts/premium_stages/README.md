# PR0 controls and Stage 4 acceptance

## Stage 6 controls

The comparison is isolated from production dependencies:

```bash
cd scripts/premium_stages/grid_spike
npm ci --ignore-scripts
./node_modules/.bin/vite build --manifest
./node_modules/.bin/vite preview --host 127.0.0.1 --port 5010
```

From the repository root, set `OTP_GRID_SPIKE_DIST` to that spike's absolute
`dist` directory and run `node e2e/grid-component-comparison.mjs`. It reports
synthetic component rendering/state-update measurements, not human task times.
Only the selected RDG package is installed in `frontend/`.

For the production surface in a disposable local tenant:

```bash
backend/.venv/bin/python e2e/bootstrap.py /tmp/new-grid-tenant
backend/.venv/bin/python scripts/premium_stages/grid_browser_seed.py /tmp/new-grid-tenant
backend/.venv/bin/python scripts/premium_stages/legacy_browser_fixtures.py /tmp/new-grid-tenant/fixtures
```

Use the server command below with `SPLINE_WORKSPACE` pointing at that tenant's
`workspace` directory and `OTP_PREMIUM_COSTBOOK_GRID=1`. The import integration
also uses `OTP_PREMIUM_LEGACY_SPREADSHEET_IMPORTS=1`; shadow uses
`OTP_PREMIUM_DIMENSION_SHADOW=1`. All three now default to `1`, so omitting them
is the activation acceptance case. Explicit `0` remains the rollback control. Start an OFF control server on port 8004 with
only the grid flag `0`, against the same workspace, for read-only control checks.

```bash
OTP_E2E_SEATS_FILE=/tmp/new-grid-tenant/seats.json node e2e/costbook-grid.mjs
OTP_E2E_SEATS_FILE=/tmp/new-grid-tenant/seats.json \
  OTP_E2E_FIXTURE_DIR=/tmp/new-grid-tenant/fixtures node e2e/costbook-grid-import.mjs
```

Use a fresh second bootstrap tenant with `grid_browser_seed.py --rows 10000`
for `e2e/costbook-grid-stress.mjs`. The generator refuses a nonempty costbook.
The stress script never applies its edits. Stop all temporary servers afterwards.
See [Stage 6 validation](../../docs/implementation/stage-6-usability-results.md).

## Stage 5 controls

Install `backend/requirements.txt` and `backend/requirements-dev.txt` for the
property tests. Hypothesis is test-only; the runtime Dockerfile does not install
the development file. Run the bounded or extended profile documented in
[Stage 5 validation](../../docs/implementation/stage-5-validation-results.md).
No Actions dispatch or nightly schedule is needed.

```bash
backend/.venv/bin/python scripts/premium_stages/benchmark_dimensions.py \
  --repetitions 30 --output /tmp/stage5-benchmark
```

This runs the existing engine OFF/ON in separate disposable processes, writes
timing samples, and asserts exact synthetic saved model, pricing and XLSX cell
parity. It is not a real customer/estimator study. To test the existing Stage 4
browser with the additional observations, add `OTP_PREMIUM_DIMENSION_SHADOW=1`
to the disposable local server command below.

The default benchmark measures existing formats. `--formats ods xlsm` explicitly
enables the Stage 4 reader in disposable child workspaces only. The tools do not
install packages, enable live tenants, or use Pint/Hypothesis/grid code. All
values are fictional.

Use the repository's Python 3.12 environment with existing backend requirements:

```bash
backend/.venv/bin/python scripts/premium_stages/benchmark_imports.py \
  --output /tmp/premium-stages-benchmark --trials 3
```

The parent starts one bounded fresh process per format/size/trial. All temporary
workspaces are removed. 50k rows should be refused. Output `samples.csv` and
`summary.json` are technical baseline evidence, not end-user performance.
They contain no raw cells, credentials or model responses.

After installing the pinned backend requirements, compare all four formats with
`--formats csv xlsx ods xlsm`. CSV output separately records parent and reader
peak RSS/CPU; process RSS values are not summed into a simultaneous peak claim.

For new-format browser acceptance, create a **different fresh tenant** with the
bootstrap command below, then generate its inputs:

```bash
OTP_COLLAB_STORE=files OTP_MULTI_REPLICA=0 \
  backend/.venv/bin/python e2e/bootstrap.py /tmp/stage4-browser
backend/.venv/bin/python scripts/premium_stages/legacy_browser_fixtures.py /tmp/stage4-browser/fixtures
```

Start the same local server configuration below with
`OTP_PREMIUM_LEGACY_SPREADSHEET_IMPORTS=1`, and optionally a second server on
port 8004 with the flag `0` against that same disposable workspace (read-only
control requests). Run:

```bash
OTP_E2E_URL=http://127.0.0.1:8003 OTP_E2E_OFF_URL=http://127.0.0.1:8004 \
  OTP_E2E_SEATS_FILE=/tmp/stage4-browser/seats.json \
  OTP_E2E_FIXTURE_DIR=/tmp/stage4-browser/fixtures \
  OTP_E2E_EVIDENCE=/tmp/stage4-browser/evidence node e2e/legacy-costbook-imports.mjs
```

Omit `OTP_E2E_OFF_URL` when only testing the enabled server. The test requires a
fresh empty costbook. Its separate contexts perform only synthetic local writes.

To reproduce the existing browser control on a **fresh** local tenant:

```bash
npm ci --prefix frontend
npm run build --prefix frontend
npm ci --prefix e2e
OTP_COLLAB_STORE=files OTP_MULTI_REPLICA=0 \
  backend/.venv/bin/python e2e/bootstrap.py /tmp/premium-pr0-browser
backend/.venv/bin/python - <<'PY'
import openpyxl
w = openpyxl.Workbook()
w.active.title = 'Cover'
w.active.append(['Synthetic PR0 cost library'])
s = w.create_sheet('Wages')
s.append(['Synthetic reviewed wages'])
s.append(['Name', 'Base wage', 'Burden %', 'Fringe'])
s.append(['Fictional installer', 20, .25, 2])
s['C3'].number_format = '0%'
w.save('/tmp/premium-pr0-browser/wages.xlsx')
w.close()
PY
SPLINE_WORKSPACE=/tmp/premium-pr0-browser/workspace \
  SPLINE_PRODUCT=opentakeoff OTP_COLLAB_STORE=files OTP_MULTI_REPLICA=0 \
  backend/.venv/bin/python -m uvicorn main:app --app-dir backend \
  --host 127.0.0.1 --port 8003
```

In another terminal, with system Chromium installed (or `OTP_CHROMIUM_PATH` set):

```bash
OTP_E2E_URL=http://127.0.0.1:8003 \
  OTP_E2E_SEATS_FILE=/tmp/premium-pr0-browser/seats.json \
  OTP_E2E_WAGE_FILE=/tmp/premium-pr0-browser/wages.xlsx \
  OTP_E2E_EVIDENCE=/tmp/premium-pr0-browser/evidence \
  node e2e/estimating-library-imports.mjs
```

Keep the generated seat file private and outside Git. Stop the local server after
testing. Do not reuse this fixture tenant for the next test run: the browser
control expects an empty costbook. Existing API tests cover authorization and
stale previews; this files-mode browser does not prove PostgreSQL collaboration,
replica behavior, candidate grid accessibility or legacy format support.
