# Revision overlay and slip-sheet (revisions P1)

An addendum used to mean re-tracing by hand. Revisions P0 ([`backend/addenda.py`](../../backend/addenda.py)) records an
addendum and links each of its pages to the page it re-issues, but nothing moved: the takeoff stayed on the
superseded page. P1 adds three things:

- the **visual revision overlay**: a sheet compared with the issue it replaces;
- the **slip-sheet**: the takeoff carried onto the new sheet, with every shape the revision touched sent to review;
- **`compare_sheets`**: the same compare as an Assistant tool, so the Assistant can say which takeoffs an addendum
  invalidated.

Verification: [revision-overlay-verification.md](revision-overlay-verification.md).

## Provenance

OpenTakeoff ships the same features (#579, merged as #593 on 2026-11-19, an outside contribution after the AGPL
relicensing). **This is Premium's own implementation, not a copy.** When it was written, Premium was proprietary and
the provenance gate refused such code.

Premium is now AGPL-3.0 (owner, 2026-11-20). The gate records outside contributions and requires a credit in
[THIRD-PARTY-NOTICES.md](../../THIRD-PARTY-NOTICES.md). Importing #593 is therefore possible.

The independent version was kept because it is finished and proven on a real revised set
([verification](revision-overlay-verification.md)). OpenTakeoff #677 (Pallavi Kumari) is ported into it: the
ink-level takeoff test, revision clouds, the rescaled re-issue, the text-layer diff and the revision delta ledger
(credited in THIRD-PARTY-NOTICES.md).

## Free by hand, faster with the Plan Indexer

Addenda, Compare and the carry work with no account and no Plan Indexer (owner, 2026-11-21). Reading a sheet number or a
title is the Plan Indexer's (AGENTS.md), so without it every page of a recorded addendum is **unread, to pair by hand**:

- **Record** an addendum (name or number, date, the uploaded PDFs): page counts and sizes are file metadata, free.
- **Pair** each page in the two-column picker (`SheetLinkPicker`, page thumbnails): pick the earlier sheet it replaces, or
  mark it a **new sheet**. A sheet no page replaces is unchanged. Linking is `POST /sheet-revisions/link`
  (`revises`, `mark_new`, `unlink`, `confirm`).
- **Compare, slip-sheet, takeoff carry and flags** work on those links exactly as with the indexer (nothing in them reads a
  page's text), and the "Before <addendum>" baseline lands in Revisions.
- **Auto-match sheets** (`POST /addenda/{id}/rematch`) is the one paid step: the indexer reads the sheet numbers and
  pre-fills links, unconfirmed, for the person to review. Without it that button answers 402 `plan_indexer` and the
  card shows beside the button; the rest of the flow is untouched. Recording with the indexer pre-fills the same way.
- **Remove** the record to undo: the sheets stop being superseded, shapes and markups the carry moved return to their
  sheets through the inverse alignment (the carry's trail on each shape is the record; the canvas's whole-document saves
  do not keep a separate run log), the "Check after revision" suggestions it made are dropped; a suggestion already
  kept stays. Verified by `backend/tests/test_free_addenda.py` and `e2e/free-addenda.mjs` (light and dark).

## Rules (kept from the open-source design)

1. **Never guess a sheet pair.**
   - A page is paired with the page it re-issues in this order:
     - by the addendum record's link (P0; an auto-link there is unconfirmed until a person confirms it);
     - then by the title-block sheet number the **Plan Indexer** read, one-to-one only.
   - A number on two pages of either side is *ambiguous*.
   - A page the indexer has not read, or with no number in its title block, is *unpaired*.
   - The estimator pairs both in the slip-sheet dialog.
   - **No free indexing:** pairing reads nothing itself. The `/slip-sheet/plan` route uses `plan_index.pages_for`
     and a page count only. `backend/tests/test_slip_sheet.py` fails if it reads a page.
2. **Removed linework red, added cobalt, unchanged grey.**
   - The colours are theme tokens (`--c-danger`, `--cobalt`, `--ink-muted`), so dark mode reads the same way.
   - Changed linework is grouped into numbered regions: *removed*, *added*, or *modified* (both kinds).
3. **Nothing changes silently.**
   - A kept shape that crosses no changed region moves onto the new sheet. Its id, review state and seals stay;
     `origin.carried` records the run, alignment and source sheet.
   - A shape that crosses changed linework becomes a **pencil suggestion**: `origin.reviewed: false`,
     `flagged_for_revision`, `review_reason: "Check after revision"`, the regions it crossed, and
     `replaces_shape_id` naming the original.
   - The original stays on the old sheet and **keeps counting** until the estimator keeps the suggestion. Keep
     retires the original in the same undo step, as for an agent's fix to a kept shape.
   - Dismiss leaves the original where it was.
   - Pending suggestions are not carried; they are decided where they were drawn.
   - **Markups** (clouds, notes, highlights, callouts, dimensions, images) never count, so all of them move.
     - A markup whose ink crosses changed linework carries `carried.flagged_for_revision` and sits in
       "Check after revision" until the estimator marks it **Checked** (`carried.checked`, by whom and when).
   - After a carry, the canvas announces "N takeoffs need a check after the revision". It does not say "OpenTakeoff
     suggested": the person's own slip-sheet made them.
4. **An agent proposes, a person decides.**
   - `compare_sheets` is read-only.
   - `/slip-sheet/apply` refuses an agent (403).
5. **Scans fall back to pixels, and say so.**
   - A sheet with no linework, or a placed picture over half the page with little linework, is compared as pixels.
   - The server renders both pages at one zoom and warps the new one through the alignment.
   - Hot 32-px cells merge into regions, and the compare notes its dpi.
   - The overlay colours the scan the same way: ink on both is grey, base only red, new only cobalt.

## Geometry

- **Frame.** Coordinates are canvas pixels of the **base** (earlier) sheet: 2 per PDF point, the canvas's
  `RENDER_SCALE`. An alignment maps a new-sheet point onto the base sheet:
  `p_base = scale · R(rotation) · p_new + (dx, dy)`.
- **Whole page.** The compare reads every segment, uncapped (`sheet_image.page_segments`). The 60 000-segment cap of
  `get_sheet_vectors` keeps a *different* first 60 000 lines of two re-issues. On 942 Olive A1.1 (76 142 and 62 569
  segments) a capped read called a third of the sheet changed.
- **Alignment.**
  - First a translation, by the drawing extent when the two extents agree within 3 %, else by the long border lines.
  - Then a refinement on the linework: within ±4 px in 0.5 px steps, the offset under which the most sampled lines
    coincide (an endpoint hash, ~3 s on a 76k-line sheet).
  - The estimator can align by **two points** instead: A and B picked on each sheet. That solves translation, uniform
    scale and rotation, so a re-plot at another size lines up. Two clicks on a screen are good to a pixel or two, which
    over a 4 000 px sheet is a 0.1 % scale error that turns every line into a removed + added pair, so the server then
    settles the picked alignment on the linework (ICP on segment endpoints; kept only when more lines coincide). A
    half-size re-plot clicked 0.2 % off compares clean after it.
  - **Scans** have no linework to align on. The two pages are rendered at one zoom and the incoming one is laid on the
    earlier one by the peak of the FFT cross-correlation of their ink (`alignment.method: auto_ink`).
- **Same line.** Two lines are the same when both endpoints agree within 1 px, in either direction. A second pass then
  treats a leftover line as unchanged when both its ends and its middle lie within 1.5 px of linework on the other
  sheet. A CAD re-export splits walls, re-flattens arcs and re-strokes bold tags. Without this pass every wall-type
  tag on 942 Olive A1.1 read as removed (25 320 lines removed, against 5 703 with it).
  A third pass (`trim_covered`) splits a line that lies only partly along the other sheet's linework into the stretch
  with a collinear partner (unchanged) and the stretch without (changed; a leftover under 3 px is noise). A wall run
  drawn as one line and re-issued 90 pt longer is changed over those 90 pt only: before this its region reached back
  over every room the run bounds and the takeoff in them was flagged.
- **Regions.** A grid union-find groups changed lines whose boxes lie within 30 px. Groups within 30 px of each other
  merge.
- **Shapes hit** (OpenTakeoff #677). A shape is tested against a region's changed **ink**, not its box: the changed
  lines a vector region keeps (`segments`, server-side only), the hot cells of a pixel region (`cells`), else its
  outline (a text change; a revision cloud, which encloses its change):
  - polygons (with holes) when changed ink lies inside them, crosses their outline or comes within 4 px;
  - linear and wall runs (2-point runs included) within 6 px;
  - counts (1-vertex marks included) within 16 px, the size of a drawn count marker.

  A slab inside the box of a long changed dashed line is not on it; a room whose wall moved is. A cluster of short
  added chords chained round an empty middle is a **revision cloud**: a takeoff inside it is on the change.
- **Rescaled re-issue.** When the drawing extents keep their proportions (2 %) but differ in size by more than 3 %, the
  uniform scale that lays one on the other is tried, kept only when more linework coincides than under the
  translation, and settled on the linework. A half-size re-plot aligns itself.
- **Text.** The pages' text (the open-source reader on this computer without the Plan Indexer, one page at a time;
  the Plan Indexer's page text with it, as every other text read) is joined into printed lines and compared in the
  base frame without spaces: text re-split into other runs is no change, a retyped line is one change, before →
  after, joined to the region that shows it (or its own region). Pixel regions centred on text that reads the same
  are noise and are left out (said in the notes); the blobs of one retyped line are one region. A sheet whose text
  differs almost everywhere lists no text changes and says so. A carry of more than 24 sheets skips the text (a page
  read each) and compares linework and pixels as before.

  A cut-out and the shape it cuts travel together. If either is flagged, both are, and the cut-out suggestion cuts
  the parent's suggestion.
- **Scale.**
  - A new sheet with no scale gets the base scale × the alignment scale (`method: slip_sheet`). It carries
    **confirmed** when the base scale is confirmed and the new sheet's linework lies on the base's at scale 1 on a page
    of the same size (a vector compare with at least half the base linework found again): the drawing scale did not
    change, and an unconfirmed scale would make the server drop every carried area's quantity on the next canvas save
    (it recomputes only on a confirmed scale). A scale with no recorded origin stays unrecorded. Otherwise (an
    unconfirmed base, a re-plot at another size, a scan, a thin match) it is unconfirmed and the canvas asks.
  - A new sheet calibrated differently flags every carried shape.
  - The open canvas adopts a server-set scale on a sheet it has none on (`annReconcile.adoptServerScales`). Before
    this, its next save erased the carried scale.

## Classes, words and honest statistics (plan 2.1 / 2.2 / 2.3 / 2.7)

`docs/research/REVISIONS_ADDENDA_RESEARCH.md` §4.2, §4.3 and §6. All free, on-device, deterministic.

- **Classes before matching** (`backend/revision_classify.py`, run by `revision_explain.classify_sheet` on each sheet):
  - *revision clouds*: a loop of short arcs joined at regular sharp cusps (one PDF path, or a chain of one-arc paths;
    an arc path a PDF engine reads back closed is chained too). A circle has no cusp, a door swing is open;
  - *delta tags*: a small closed triangle with a 1-2 character label inside (on a sheet with no text layer, a bare
    triangle beside a cloud). The label is the cloud's `rev`, never a text change;
  - *title block*: the strip a long divider cuts off at the right or bottom edge, confirmed by title-block words.
  Clouds and deltas are **annotation**: they are never matched or counted (`stats.annotation_count`); new clouds are
  `hints[]` (polygon, `rev`, the regions inside, `empty`). The title block is diffed apart: `sheet_issue_changes[]`
  (revision rows row by row, "DATE before → after", the block's own linework).
- **Regions in words.** Removed and added linework that one translation lays on each other is a **move** (voted on
  pairs of equal length and direction; lines a re-export split are joined first), also across clusters: "8'-0" ×
  6'-0" box moved 10'-0" south". Regions one translation moves merge (a wall and its dimension ticks); a moved room
  tag joins the change beside it. Other phrases: wall / door / objects added or removed, an object resized, linework
  flipped (a door swing reversed), linework added / removed / redrawn **by length at the sheet's scale** (its
  calibration, else its printed scale; paper inches without one). Text: a dimension retyped on its line is
  "dimension 20'-0" → 26'-0"", the same string further off is a moved tag, one or two characters on their own are
  `minor_text`, a block of text moved together is a re-flow (minor). Schedules are diffed **row by row** keyed on the
  first column ("104 FLOOR VCT-1 → LVT-1", "row 111 added", "column REV 2 added"); the table's own rules redrawn for
  a new row belong to that change. Each region carries `words` (phrase objects the UI words in the reader's language,
  `lib/revisionLedger.js` `regionWords`) and `summary` (English, for the Assistant, MCP and the ledger CSV).
- **Inside or outside a cloud.** A region is inside the new cloud that holds most of its changed ink (either side of a
  move); `outside_cloud` regions are listed first.
- **Alignment confidence.** `alignment.quality`: the matched linework length fraction (annotation and title block
  left out), the anchor residual (frame, divider and grid lines), the refinement's match ratio, a measured
  `confidence`, and `warning`: "misaligned" only when little coincides **and** the anchors disagree; "redrawn" when
  little coincides but the frame lines up. The old count-ratio test is gone.
- **Scans** (`backend/revision_raster.py`). The alignment estimates rotation and scale: ORB features on a 1 000 px level
  restricted to a similarity model (RANSAC), refined by ECC on the 2 000 px render, projected back to a similarity
  and scored by how much of the earlier page's ink the new one covers; under 55 % it is reported as a failure with
  "align them by two points", never as an alignment. A person's two points are settled the same way. Ink, not grey
  levels, is compared: each page's paper and ink normalised, a change is ink with no ink within 2 px on the other
  page, compact specks smaller than the resolution allows are noise, nothing is compared where either page has no
  paper, and the title-block strip's pixels are sheet issue info. Raster regions read "N changed pixels".
- **Performance.** A slip-sheet's pairs are compared in worker processes (started when the dialog loads its plan and
  kept warm for five minutes), every page's text is read in one reader run, and `GET canvas/slip-sheet/progress?id=`
  reports `{state, done, total, current}` for the `progress_id` the apply was sent with. The overlay's Changes layer
  is zoomed by CSS during a gesture and redrawn once it stops (the visible part only past 2×); a scan's coloured
  compare is made once per result; the zoomed cross-fade loads a sharp crop of what is on screen.

## Revision delta ledger (OpenTakeoff #677)

Every compare (`GET canvas/sheet-compare`, `ledger` on by default) carries a ledger of which change moved which
takeoff quantity, built by `build_ledger` from the same regions. Read-only: it changes nothing in the takeoff.

- A takeoff is one **line**: a kept shape on the earlier sheet, the same shape moved by the slip-sheet (same id), or
  the suggestion that replaced it once kept (`origin.carried.from_shape`). The carry now records each shape's quantity
  on its trail (`origin.carried.before`): that is the line's **before**. Its **after** is what the estimate counts now:
  a suggestion still waiting leaves its original counting (after = before, status *review*); a shape still on the
  earlier sheet keeps counting there. Shapes drawn new on the revised sheet are lines with before 0.
- Until anything is on the revised sheet, nothing is measured there: an entry's quantity is **exposure** (at risk).
- One entry per changed region (numbered as on the drawing) lists the lines it touches with before → after → delta,
  retyped text, and reasons (count mark / run / area / cloud / text / scale). Each line is attributed to the first
  change it touches; per sheet and unit **delta = attributed + unattributed**, and lines whose quantity moved where
  the drawing did not are named in an *unattributed* entry.
- Quantities show in the project's units (m², m in metric). **Approve** puts an estimator approval seal
  (`lib/approvals.js`, `revision_change` naming the entry) on the new sheet at the change: it is ⌘Z-undoable,
  saved with the canvas, and Approve again takes it back. **Export CSV** writes the entries, every touched takeoff,
  the reconciliation and the approvals.
- Pairing is untouched: the ledger compares the pair the overlay shows (the addendum record's link, by hand or from
  the Plan Indexer's sheet numbers as before); it reads no sheet number or title itself.
- The Assistant reads the ledger through `compare_sheets` (read-only); it cannot approve.

## Where it lives

| Piece | File |
|---|---|
| Compare, align, carry (pure) | `backend/revision_compare.py` |
| Routes: `GET canvas/sheet-compare`, `GET canvas/slip-sheet/plan`, `POST canvas/slip-sheet/apply` | `backend/revision_api.py` |
| Uncapped page read | `sheet_image.page_segments` |
| Assistant tool `compare_sheets` (read; review group; `sheet_compare` view) | `backend/agent_tools.py`, `agent_runtime/{tool_effects,tool_catalog,suite_scope}.py` |
| MCP twin | `mcp/server.js`, `mcp/outputs.js` (`compareSheetsOutput`) |
| Overlay (Changes / Cross-fade / Align / regions / hits / review list) | `frontend/src/components/RevisionOverlay.jsx`, `revisionOverlay.css` |
| Slip-sheet dialog (from the overlay, and per record in Addenda) | `frontend/src/components/SlipSheetDialog.jsx`, `AddendaPanel.jsx` |
| Dock entry: **Compare** on a sheet whose lineage names an earlier issue | `frontend/src/components/CanvasDock.jsx`, `TakeoffCanvas.jsx` |
| Two-point align, cross-fade matrix, scan colouring, earlier issues, review list | `frontend/src/lib/revisionView.js` |
| Ledger units, approval seals, CSV | `frontend/src/lib/revisionLedger.js` (`scripts/test_revision_ledger.mjs`) |
| Text-layer diff, ink test, ledger (pure) | `backend/revision_compare.py` (`backend/tests/test_revision_ledger.py`) |
| Suggestion wording and flag ("Check after revision: carried from …", "Crosses linework the revision changed") | `frontend/src/lib/suggestions.js`, `proposalReview.js` |

## Known limits

- A **raster** compare sees ink within one pixel of the other page's ink as the same; a re-scan still shows noise at
  thin lines (the page is rendered at 2 000 px, 55 dpi on a 36 in sheet). Check every region on the sheet.
- The **vector** compare reads linework; a change made in text alone (a dimension, a note, a door tag) is found by the
  pixel supplement and the text diff when the pages lie on each other. On a page with no text layer (a scan) only the
  pixels see it.
- A polygon is "on" a change when changed ink lies inside it or within 4 px (2 pt) of its outline. A room traced
  inside a wall that moved outward by more than about 2 pt (2.7 in at 1/8" scale) is not flagged: look at the changed
  regions in the overlay, not only at the list of takeoffs they cross.
- When little linework coincides and the frame does not line up either, the compare says the sheets may be misaligned
  (with Align by 2 points in the note); when the frame lines up it says the sheet was redrawn.
- Clouds, deltas and title blocks are found by geometry and the free page text; a cloud drawn as a plain rectangle, or
  a title block with no divider line, is read as drawing.
- The two-point align and the refinement fix translation, scale and rotation, not a sheet re-drawn at another
  layout.
