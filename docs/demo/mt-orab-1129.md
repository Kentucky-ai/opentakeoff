# Mt. Orab multi-trade demo (Nov 29-30, 2026)

The pictures and video in the top-level README come from this one session. This page says what was measured.

**Plan set:** Mt. Orab Medical Office Building, a public bid set (sheets A1.2, A9.1, E1.1, H0.1, H0.2, H1.1).
**App:** OpenTakeoff `main` as of Nov 29, 2026, run from source on a Mac.

## What was measured

All counts and lengths below are the Assistant's takeoff as kept in the project. They are one run, not a benchmark,
and were not checked against a published answer key.

| Trade | Sheet | Result |
| --- | --- | --- |
| Electrical | E1.1 | 470 shapes. Fixture B1 114, B1E 27; EMT conduit 1,372.6 LF in 217 runs by circuit |
| Flooring | A9.1 | 9 finishes, about 8,000 SF (LVT-1 2,595.5 SF ...); rubber base RB-1 about 2,016 LF; transitions |
| HVAC | H1.1 (schedules H0.1/H0.2) | S1 43, R2 32, VAV 25, EF 3, RTU 1, CUH 4; rectangular duct 660.4 LF plus round duct by size |
| Framing | A1.2 | 3-5/8" studs 1,023.1 LF, 6" 33.2 LF; 21,126 SF gypsum board |
| Estimate | all | 943 takeoffs kept; draft bid $455,447.07 on **placeholder prices** |

**Repeatability:** the flooring capture failed the first time, so the A9.1 shapes were cleared and the takeoff run
again on camera. The two runs' totals matched within 0.2%.

**The estimate review:** before the proposal, the Assistant's review flagged missing scope (labour rows, gypsum
board, THHN wire, the RTU size). The proposal stays an internal draft because 13 adhesive, mortar and grout lines have
no product in the library; the app blocks a client copy until they are priced.

## How it was recorded

Takeoff segments are real runs with idle frames cut (real run times: electrical 16 min, HVAC 12, flooring 6, framing
4). The 3D pans play at 1.5x. Prices are placeholders.

## Files

| File | What |
| --- | --- |
| [`docs/img/workflow/full-workflow.mp4`](../img/workflow/full-workflow.mp4) | The whole session, 7 min, re-encoded to 960 px for the repository |
| [`docs/img/workflow/electrical-hero.gif`](../img/workflow/electrical-hero.gif) | The electrical takeoff loop at the top of the README |
| `docs/img/workflow/*.webp` | Stills taken straight from the cuts at 1600 px |

Rebuild the stills from a cut (`ffmpeg` with `cwebp`):

```bash
ffmpeg -ss <seconds> -i 03-electrical.mp4 -frames:v 1 -vf scale=1600:-1 -q:v 3 still.jpg && cwebp -q 82 still.jpg -o still.webp
```
