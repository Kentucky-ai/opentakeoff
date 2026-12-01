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
([verification](revision-overlay-verification.md)). `python scripts/check_provenance.py --opentakeoff <clone>`
records no OpenTakeoff code in these files.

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
- **Shapes hit.** A shape is tested against a region's outline (its box padded 4 px):
  - polygons (with holes) as areas;
  - linear and wall runs as a 2 px band;
  - counts as a 6 px disc.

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
| Suggestion wording and flag ("Check after revision: carried from …", "Crosses linework the revision changed") | `frontend/src/lib/suggestions.js`, `proposalReview.js` |

## Known limits

- A **raster** compare sees ink within one pixel of the other page's ink as the same; a re-scan still shows noise at
  thin lines (the page is rendered at 2 000 px, 55 dpi on a 36 in sheet). Check every region on the sheet.
- The **vector** compare reads linework only. A change made in text alone (a dimension, a note, a door tag) is not
  linework and shows no region; the cross-fade shows it, and so does a raster compare.
- A shape is "on" a changed region when it crosses the region's outline padded by 4 px (2 pt). A room traced well
  inside a wall that moved (more than about 2 pt, 2.7 in at 1/8" scale, off the wall line) is not flagged: look at
  the changed regions in the overlay, not only at the list of takeoffs they cross.
- When most linework differs, the compare says the sheets look misaligned, whichever alignment was used. Align by two
  points then.
- The two-point align and the refinement fix translation, scale and rotation, not a sheet re-drawn at another
  layout.
