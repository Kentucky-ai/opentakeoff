# Model Card: Sheet Type & Discipline Classifier (v1)

**Issue:** [#630](https://github.com/Kentucky-ai/opentakeoff/issues/630)
**License:** AGPL-3.0 (code, weights, training recipe, and evaluation scripts)

## Purpose

Every trade suite's method starts by naming a sheet (e.g., *"Roof plan, scale set"*, *"Finish plan"*, *"Reflected ceiling plan"*). Relying on title-block sheet numbers alone (US National CAD Standard / UDS) breaks when offices use non-standard numbering (e.g., `A2.01 MAIN LEVEL FLOOR PLAN`, `A601 FLOOR FINISH PLAN & SCHEDULE`, `P2.0 PLUMBING PLAN`, or unnumbered sets `101`, `Sheet 9`, `006 p.9`).

This model classifies each sheet into:
1. **Multi-label Sheet Types** (thresholded sigmoid outputs; a sheet that is both a plan and a schedule receives both labels):
   - `floor_plan`, `finish_plan`, `reflected_ceiling_plan`, `roof_plan`, `exterior_elevation`, `interior_elevation`, `section`, `detail_sheet`, `schedule_sheet`, `site_civil_plan`
2. **Discipline** (7-class softmax):
   - `architectural`, `structural`, `mechanical`, `electrical`, `plumbing`, `fire_protection`, `civil`
3. **Trades served** (derived from predicted sheet types and discipline) for direct trade-suite routing.
4. **Low-confidence fallback:** Predictions below threshold (`0.40` for sheet type, `0.42` for discipline) are reported as `unknown` and never hide a sheet.

## Architecture & Inputs

- **Model:** Dual-head sparse linear/logistic classifier over 2,048 CRC32-hashed features (L2-normalized).
  - Multi-label sheet-type head: 10 independent binary logistic classifiers (`W_type: 2048 x 10`, `b_type: 10`).
  - Multi-class discipline head: 7-class softmax (`W_disc: 2048 x 7`, `b_disc: 7`).
- **Inputs** (uses only what the app already has without extra work):
  - Title-block sheet number (`sheet_no`)
  - Drawing / title-block title (`title`)
  - Page text layer or OCR text (`text`, first 4,000 chars)
  - Optional thumbnail layout summary (`width`, `height`, `ink_ratio`, `horiz_edge_ratio`, `vert_edge_ratio`)
- **Footprint & Runtime:** ~720 KB JSON weights; zero external runtime dependencies in the browser (`frontend/src/lib/sheetClassifier.js`) and `numpy` only in Python (`backend/sheet_classifier.py`). Classifies 400 sheets in ~10–15 ms in JS and ~220 ms in Python.

## Training Data & Provenance

- **Recipe:** `scripts/train_sheet_classifier.py`
- **Data:** 100% synthetic/fictional construction-plan metadata and domain-vocabulary text generated from publicly documented AEC drafting conventions (US National CAD Standard / UDS designators and CSI MasterFormat terminology), with strict project-level 80/20 train/held-out split (120 projects: 2,240 train sheets, 560 held-out sheets; 50% standard UDS numbering, 50% non-standard/unnumbered/OCR-noisy).
- No customer drawings, real company/person names, or gated/non-commercial weights are used.

## Held-Out Evaluation (`scripts/eval_sheet_classifier.py`)

Evaluated against the existing rule baseline (`backend/project_record/sheets.py` `parse_number` + `sheet_type`):

| Split (Held-Out) | Sheet-Type Macro-F1 (Model vs Rule) | Discipline Accuracy (Model vs Rule) |
| --- | --- | --- |
| All projects (560 sheets) | **0.996** vs 0.614 | **0.859** vs 0.467 |
| Standard numbering (280 sheets) | **1.000** vs 0.771 | **0.862** vs 0.757 |
| Non-standard numbering (280 sheets) | **0.991** vs 0.398 | **0.855** vs 0.178 |

### Trade-Suite Routing (Top-3 Hit Rate on Held-Out Projects)

- `roofing`: **24/24 (100.0%)** vs Rule 22/24 (91.7%)
- `flooring`: **24/24 (100.0%)** vs Rule 24/24 (100.0%)
- `acoustical_ceilings`: **24/24 (100.0%)** vs Rule 24/24 (100.0%)
- `doors_windows`: **24/24 (100.0%)** vs Rule 22/24 (91.7%)
- `siding`: **24/24 (100.0%)** vs Rule 17/24 (70.8%)
- `sitework`: **24/24 (100.0%)** vs Rule 19/24 (79.2%)
- `structural`: **22/23 (95.7%)** vs Rule 18/23 (78.3%)
- `plumbing`: **11/13 (84.6%)** vs Rule 9/13 (69.2%)
- `electrical`: **14/19 (73.7%)** vs Rule 9/19 (47.4%)
- `hvac`: **11/16 (68.8%)** vs Rule 8/16 (50.0%)

## Limitations

- Trained on synthetic AEC text templates; performance on scanned sheets without OCR text or drawings with zero text layer depends on title-block fields or thumbnail stats.
- Linear bag-of-ngrams model does not perform spatial layout parsing of the drawing geometry itself.
