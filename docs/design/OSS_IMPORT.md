# Import projects from OpenTakeoff (open source)

Part of "OpenTakeoff: one local app from Premium and open source": every project a user has today opens in Premium
with nothing lost. Service: `backend/oss_import.py`. UI: Projects → ⋯ → **Import projects**
(`frontend/src/components/ImportProjectsDialog.jsx`), and **Import from OpenTakeoff** on a new workspace.

Formats were read from verbatim copies of the open-source writer on branch `claude/oss-reference`
(`docs/oss-reference/`: `browserExport.js`, `profile.js`, `store.js`, `cloudStore.js`, `companySetup.js`,
`templates.js`, `assemblies.js`, protocol `INVENTORY.md`). The test fixtures (`backend/tests/oss_fixtures.py`) are
written to that code; they were not produced by running it.

## Formats

| File | Schema | Becomes |
|---|---|---|
| `.otkx` browser backup | `opentakeoff.browser_export.v1` | one project per `annotations` / `annotations:<folderId>` meta record; libraries |
| `.otk` archive | `opentakeoff.project_archive.v1` / `v2` | one project (read through `project_archive.Archive`, without its whitelist) |
| `.takeoff.json` | `opentakeoff.takeoff_canvas.v1` | one project; shapes wait for their PDFs |
| `.otprofile` | `opentakeoff.profile.v1` | company library only |
| Drive project folder (folder upload or `.zip`) | `.opentakeoff/annotations.json`, `sheets.json`, `snapshots/`; or a legacy loose `annotations.json` | one project |

Flow: `POST /api/project-import/preview` stages the upload under `WORKSPACE/import_staging/<token>` and returns the
summary (nothing written); `POST /api/project-import/commit {token, projects?, library?}` writes; the stage is
removed after commit or after 6 h. Only the person who staged an import can commit it.

## Mapping

| Source | Premium |
|---|---|
| `$otkx` values | undefined dropped (null in arrays), NaN/±Infinity → null (counted), bigint → int, Date → ISO string, numeric typed arrays → numbers, Blob/ArrayBuffer/DataView → copied to `takeoff_canvas/oss_files/` |
| takeoff keys the canvas has (`units, sheets, conditions, shapes, markups, approvals, palette, shape_labels, sheet_group, last_group, sheet_tabs, sheet_levels, sheet_names, stitches, rules, rejected_proposals, removed_buildup, scale_reads, …`) | `takeoff_canvas/annotations.json`, every field of every item as it was |
| shape `origin` (actor, method, author, reviewed, agent_correction, evidence …), approvals | kept; imported work is never turned into pencil. Pending AI shapes stay pending. |
| `computed` quantities | kept as computed (no recompute at import; same scale ⇒ same numbers). The canvas's next save recomputes through the shared ruler as for any save. |
| sheet `scale_confirmed: false` | `scale_origin {actor: "imported", confirmed: false}`: the canvas asks to confirm it. Confirmed / absent: stamped as the importing person's. `scale_source`, `scale_confirmed` stay on the row. |
| `"<file>#1"` sheet keys | `"<file>"` (Premium keys a plan's first page by the file name) |
| `pdfs` store, plan files, folder PDFs | `source/` + `source_files` (sha256, `oss_hash`, rev) |
| `pdf_revs` | older files `<stem>.rev<n>.pdf` with `superseded_by` / `revises` lineage |
| `snapshots` (`{id, ts, label, project, payload}`), folder `snapshots/` | `takeoff_canvas/revisions/` (restorable, diffable); `source_created_at` kept |
| `estimate_settings` (`tax_pct`, `overhead_pct`, `profit_pct`, `profit_mode`) | `model.json` `markup_stack` in estimate.js's order: tax = tax_pct of material **cost**, carried in the material (`cost_marked_up`, so it prints inside the material, not as its own row); overhead (`sell`) over the work's price, which then holds material + labor + tax; profit (`sell`) over that plus overhead; a margin p becomes the equal markup p/(1−p). Premium's labor/material margins, freight, contingency, bond and rounding are 0; money rounds per line. |
| condition `pricing` (`unit`, `material`, `labor`, `by_unit`), `materials[].price` / `labor_price` | `model.json` `addons`: one typed line per priced OpenTakeoff estimate line part (main/other units, each supporting row's material and labor) at its OpenTakeoff quantity (order qty with waste for material, measured for labor, packages rounded up) and rate; a line this app would round to other cents is carried as its cents (lump sum, quantity and rate in its name). Quantities come from a Python port of `totals.js conditionTotals` + `estimate.js priceEstimate` that reads only stored `computed` quantities. |
| (rounding) | When this app's exact-decimal rounding of a markup lands on the other side of a half cent from estimate.js's floating-point `round2`, one typed line "Rounding carried from OpenTakeoff" (≤ 2¢, in the `other` category, which no markup takes) makes the bid total exactly OpenTakeoff's. About 1 project in 40 of generated ones needs it. |
| `bid_proposal.inclusions` / `exclusions` (text) | `model.json` inclusions / exclusions (one item per line) |
| `bid_proposal.terms` | project `terms_text` (the proposal's Terms and conditions) |
| `bid_proposal.itemized: true` | project `proposal_layout.detail = "itemized"` |
| `rfis[]` | `model.json` rfis (`response` → answer, `number` in the title, answered/closed → resolved) |
| `client_info` | project GC (when blank) and `model.json` project_meta fields of the same name |
| `.otk` project facts, work packages, plan lineage | project record, as the existing archive import |
| `condition_templates` | `library/conditions.json` (new trade + tag only; an existing one is kept as yours) |
| everything else | verbatim in `takeoff_canvas/oss_extras.json` (project) or `library/oss_profile.json` (company) |

Guards: a takeoff over the 8 MB annotations cap has its inline `data:` images moved to project files; markups and
shapes whose geometry the canvas cannot draw go to `oss_extras` (`undrawable_markups`, `undrawable_shapes`) instead of
breaking the canvas; shapes, markups and approvals on a plan the import did not bring are **held** in `oss_extras`
and come back with **Restore waiting shapes** once the plan is uploaded under the same name
(`POST /api/projects/{id}/import/restore-held`). One project's failure removes only that half-made project.
Local-storage keys that look like credentials, and AI provider / model settings (the app takes no personal AI key or provider), are never imported.

## Estimate parity

`backend/tests/test_oss_estimate_parity.py`: (1) the port gives the same lines and totals as the open-source JavaScript
(`totals.js`, `estimate.js`, run under Node from the `claude/oss-reference` copies) on 1,500 generated documents
covering every pricing path — run with `OTP_OSS_WEB_LIB=<path to web/src/lib>`; 6,000 matched with no difference when
written; (2) this app's engine, priced from the imported lines and stack, totals the port's total to the cent on 300
generated projects. `test_oss_import.py` checks the fixture by hand ($6,206.89, equal to the open-source JavaScript's
own result) and through a full import.

## Real exports

`backend/tests/fixtures/oss_import/` holds files the open-source code wrote itself (`test-fixtures/premium-import/` on
`claude/oss-reference`, `generate.mts`; read back by its own readers) with `expected.json`, its own numbers.
`backend/tests/test_oss_real_fixtures.py` imports each one and compares shape counts by role, pending review, markups,
approvals, every condition's measured and order quantities, and this app's bid total with the open-source estimate:

| Project | File | Premium bid total | OpenTakeoff total |
|---|---|---|---|
| Northside Office Fit-out (markup) | `.otk`, `.takeoff.json`, `.otkx` | $12,761.67 | $12,761.67 |
| St. Cloud VA Bldg 28 RRTP (margin) | `.otk`, `.takeoff.json`, `.otkx`, Drive folder `.zip` | $3,240.31 | $3,240.31 |

Two things the real files showed:

- **An unconfirmed scale.** Both projects' scales are `scale_source: "detected"`, `scale_confirmed: false`. The import
  keeps them unconfirmed, so this app shows no measured quantity on those sheets until a person confirms the scale
  (its standing rule); the stored quantities are kept in `oss_extras.source_computed` and the estimate is carried
  either way. After confirming, this app's quantity ruler gives every condition the open-source quantities
  (`test_after_the_scale_is_confirmed_…`).
- **A base that counts a column wrap it does not draw.** derive_base from a room with a reconciled cut-out states
  the hole's edge in the run's length (106.61 LF) while the run's outline is the outer ring (86.61 − 3 openings). Any
  recompute from the outline drops 20 LF. The import adds the hole's edge as its own linear run (`imported_hole_wrap`,
  linked by `origin.derived.wrap_of`), unmeasured until the ruler measures it, so the condition's LF is the same
  before and after.

## Not mapped (kept verbatim, listed in the preview)

- A profit **margin of 50 % or more**: its equal markup is past the 100 % a stack step carries.
- `estimating_defaults` (company): applying them would change the company's own settings for every project.
- Supporting rows priced per **seam LF** (`basis: "seam_lf"`): their quantity comes from the figured roll layout
  (`rollTakeoff.js`), which is not imported; they read 0 seams, as totals.js does without the layout, and the preview
  says so.
- The carried estimate lines are typed lines, not linked to the canvas: bringing the canvas takeoff into the estimate
  adds this app's own lines beside them (the preview and the import result say to keep one or the other).
- `bid_proposal.scope_note`, `valid_days` (Premium's validity is the company's, from the send date) and
  `itemized: false` (no Premium layout prints lines with quantities but no prices); `proposals`, `condition_edit_proposals`,
  `condition_columns`, `provenance_counters`, `door_answers`, `layer_overrides`; sheet page / rotation caches,
  OCR caches, sync state, local storage.
- Library: materials, stamps, report templates / theme / columns, company profiles, estimating defaults, assemblies
  (recipes with no cost item behind them).
