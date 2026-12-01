# Revision overlay and slip-sheet: verification

Design: [REVISION_OVERLAY.md](REVISION_OVERLAY.md). Branch `claude/phase5-revisions`, 2026-11-20.

## The real revised pair

University of Oregon **942 Olive Street** (Merryman Barnes Architects), published for bidding at
<https://pages.uoregon.edu/moxoby/942Olive/>:

| Document | Published file | SHA-256 |
|---|---|---|
| Architectural bid set, 2015-09-25 (20 pages) | `942Olive Arch Bid Set 09.25.2015.pdf` | `befcfe7c…9e745c` |
| Bid Addendum #1 re-issue, 2015-10-09 (21 pages) | `Addendum1/942OliveArchBidSetRev1_Arch10092015.pdf` | `f1321bd5…864547` |
| Addendum #1 narrative | `Addendum1/942OliveADDENDUM1_1092015narrative.pdf` | `da5ec393…c0e95` |

The files are unchanged bytes, checked against these hashes at run time and **not committed**.
`e2e/revision-overlay.mjs` downloads them, or reads `OTP_REVISION_PAIR_DIR`. A1.1 PLAN is page 5 of both sets.

Ground truth, from the addendum narrative for A1.1:

- a plan change at the phone booths (H114);
- plan changes at mechanical 104B, electrical 104C and the exterior door vestibule beside Flex Space 104;
- new detail call-outs to the new sheet A7.1;
- a note about guardrails at the ramps.

## Compare on A1.1 (server)

| Measure | Value |
|---|---|
| Segments read, uncapped | 76 142 bid / 62 569 addendum |
| Alignment | `auto_frame`, dx −12.5 px, dy −0.5 px; the linework refinement found no better offset |
| Lines | 53 478 unchanged · 5 703 removed · 9 091 added |
| Changed regions | 15 |
| Time | ≈ 3 s compare + ≈ 3 s refinement |

The regions sit on the addendum's clouds:

- the vestibule by Flex Space 104 (region 1);
- the phone booths H114 (region 4);
- 104B / 104C (region 2);
- the new A7.1 call-outs (regions 5, 11, 13, 14);
- the ramp guardrail notes (regions 6–9);
- the revision delta in the title block (region 15).

Region 10 is the title-block border, re-stroked. ![classified linework](evidence/revision-overlay/00-a11-classified-linework.jpg)

What got the compare there, each measured on the same pair:

| Version | Removed | Added | Regions |
|---|---|---|---|
| Capped 60 000-segment read (`get_sheet_vectors`) | 17 282 of 60 000 | 17 282 | 4, one covering the whole plan |
| Uncapped read, endpoint identity only | 25 320 | 11 747 | 52; every wall-type tag red |
| Uncapped read + "lies along the other sheet's linework" pass | **5 703** | **9 091** | **15**, all on the clouds above |

Takeoff seeded on the bid set's A1.1 (1/8" = 1'-0"):

- CPT-1 at the phone booths H114 (234.6 SF);
- CPT-1 Computer Lab 106;
- LVT-1 office east;
- an RB-1 base run through the vestibule (27.2 LF);
- one data outlet;
- two markups: a cloud on the phone booths and a note in Lab 106.

`hits` = the phone booths and the vestibule base, exactly the two that cross the addendum's changes.

## Browser check (Playwright, real pair)

```
python e2e/bootstrap.py /tmp/tenant
npm --prefix frontend run build
SPLINE_PRODUCT=opentakeoff SPLINE_WORKSPACE=/tmp/tenant/workspace \
  python -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 8003
OTP_E2E_URL=http://127.0.0.1:8003 OTP_E2E_SEATS_FILE=/tmp/tenant/seats.json \
  OTP_REVISION_SHOTS=docs/design/evidence/revision-overlay node e2e/revision-overlay.mjs
```

Result: `revision-overlay: ok` (files-mode tenant, no model calls, no page errors). In order:

1. **Compare in the canvas dock** on the addendum's A1.1. ![dock](evidence/revision-overlay/01-canvas-dock-compare.jpg)
2. **Changes**: removed red, added cobalt, unchanged grey; 15 numbered regions; two listed with a takeoff; the
   takeoffs on changed linework with their quantities. ![changes](evidence/revision-overlay/02-changes-red-cobalt-grey.jpg)
3. **A region**, zoomed: the vestibule cloud, with the RB-1 base run that crosses it.
   ![region](evidence/revision-overlay/03-region-zoom-with-hit-takeoff.jpg)
4. **Cross-fade** at 50 %, the new sheet laid over the earlier one through the alignment.
   ![fade](evidence/revision-overlay/04-cross-fade.jpg)
5. **Two-point align**: A and B picked on each sheet.
   - The solved scale reads 1.0000 (asserted within 1 %).
   - The compare re-runs with `manual_two_point`.
   - "Use the frame" goes back.

   ![pick](evidence/revision-overlay/05-align-pick-new-sheet.jpg) ![aligned](evidence/revision-overlay/06-aligned-by-two-points.jpg)
6. **Slip-sheet**: the addendum's A1.1 comes pre-paired with the bid set's A1.1 by the addendum link.
   - This set's title blocks mostly do not read: the server reader returned no number on 14 of 20 bid-set pages,
     and on one it read a room tag (`H114C`) as the sheet number.
   - So the other pages are paired by hand or left unpaired.

   ![pairs](evidence/revision-overlay/07-slip-sheet-pairs.jpg)
7. **Carry**: 3 takeoffs moved, 2 cross changed linework and wait; both markups moved, and the cloud is flagged;
   "scale carried … confirm it on the sheet". The canvas toast reads "2 takeoffs need a check after the revision".
   ![result](evidence/revision-overlay/08-slip-sheet-result.jpg)
   - The API check matches:
     - Lab 106, office east and the data outlet are on the addendum's A1.1;
     - the phone-booth room and the vestibule base are still on the bid set's A1.1, unchanged;
     - each has a flagged pencil suggestion on the addendum's A1.1;
     - the new sheet's scale is 1/18 ft/px, unconfirmed.
8. **Check after revision**: the two flagged suggestions and the flagged cloud, listed in the overlay. **Checked**
   clears the cloud's flag, and the canvas saves who checked it and when.
   ![list](evidence/revision-overlay/09-check-after-revision-list.jpg)
9. **On the canvas**: the suggestion reads "Needs review · Check after revision: carried from 942Olive Arch Bid Set
   09.25.2015#5 (room H114)". "Check first: Crosses linework the revision changed" sits above it, with Keep and
   Dismiss; the top bar reads "Review 2 flagged". ![canvas](evidence/revision-overlay/10-canvas-flagged-suggestion.jpg)
10. After 6 s of the open canvas saving, the carried scale is still on the new sheet.
    - This is the regression the first run exposed.
    - `adoptServerScales` fixes it.
    - It is unit-tested in `scripts/test_annreconcile.mjs`.

## Tests

| Suite | Result |
|---|---|
| `backend/tests/test_revision_compare.py`: line identity, moved wall, alignment (frame, one point, two points, refinement), raster, pairing never guesses, carry flags polygons / runs / counts / enclosing rooms, re-split and re-stroked lines not changes, cluster at scale | 25 passed |
| `backend/tests/test_slip_sheet.py`: compare on built vector PDFs, offset re-issue, scan → raster, two-point method kept, plan pairs by indexer and reads nothing without it, apply moves / flags / keeps originals / carries scale unconfirmed, idempotent, manual alignment, scale mismatch flags all, stale rev 409, agent 403, cut-outs travel together, empty pairs not compared, markups move and flag, `compare_sheets` tool wiring | 18 passed |
| `scripts/test_revision_view.mjs`: two-point solve, cross-fade matrix, scan colouring, earlier issues, review list, suggestion wording | 11 passed |
| `scripts/test_annreconcile.mjs` (adds `adoptServerScales`) | 54 passed |
| The two suites above plus neighbours: tool catalog, assistant tools, parity, addenda, sheet vectors / image, reading tools, tool contracts / effects / suite scope | 438 passed, 1 failed (`test_reading_tools::test_forced_ocr…`, fails identically on an unchanged checkout: no OCR engine in this container) |
| `e2e/revision-overlay.mjs` on the real pair | ok |
| `python scripts/check_provenance.py` (stored DB, as CI runs it) | PASS |

Environment notes, not regressions:

- `rapidocr_onnxruntime==1.4.4` (requirements-reading) has no wheel for this container's Python. The backend ran
  without it, and the plan indexer's OCR sidecar logs `reader_failure` in tests.
- `mcp/scripts/smoke.mjs` and `conformance.mjs` fail the same way on an unchanged checkout:
  - smoke: five tools missing from its list, and those lack output schemas;
  - conformance: `propose_symbol_count` hits a CPT-1 fixture.

  `compare_sheets` is registered with an output schema and checked by `test_assistant_parity.py`.

## Sweep 11 re-run (2026-11-20): partial-cover trim, scan alignment, two-point settling

The same pair, after `trim_covered` (a line re-issued longer or shorter is changed only over the stretch with no
collinear partner):

| Measure | Before | After |
|---|---|---|
| Lines | 5 703 removed · 9 091 added | 5 710 removed · 9 086 added (pieces of lines, not whole lines) |
| Changed regions | 15 | 18 |
| Title-block bar (old region 10) | 6 × 2 969 px, the whole bar | 6 × 4 px, the end that moved |
| Vestibule by Flex Space 104 (old region 1, 6 197 lines) | one region | four: the vestibule plan, a window head at the west wall, the wall strip east of it, and one added sill line at the east window |
| Hits | phone-booths, vestibule-base | phone-booths, vestibule-base (unchanged) |
| Compare time | ≈ 8 s | ≈ 8 s |

Each new small region was checked against the PDF pages (crops of both issues at 200 dpi): the window head and the sill
line at the east window are drawn differently in the addendum. `e2e/revision-overlay.mjs` still passes, now also
asserting that the moved areas keep their `computed` quantity after the canvas's own save.

Fictional pairs with known changes (a wall moved 90 pt, a door added, a delta triangle, a text-only dimension change,
a CAD re-export that splits every wall and shifts the sheet, a half-size re-plot, scans) are in
`backend/tests/test_slip_sheet.py` and `test_revision_compare.py`:

- extended wall: one region over the 90 pt, none over the rooms along it;
- re-export only: no region at all;
- scan pair re-scanned 9 px off: aligned by ink correlation, one region on the new line;
- half-size re-plot, auto: "misaligned" note; clicked two points 0.2 % off: settled to scale 2.0000, three regions;
- carried areas: 1 175.3089 SF and 765.4316 SF (with a cut-out) identical to the cent before and after the carry.

Browser check on the fictional pair: `python e2e/revision-fixtures.py <dir>` then `e2e/revision-known-changes.mjs`
(three regions on the three linework changes, the carry, Keep, Undo and a reload; what counts is 5 333.33 SF at every
step; a half-size re-plot aligned by two points clicked a hair off compares clean).
