# HVAC review on the sample plan

[Watch the canvas walkthrough](review.mp4) or use the screenshots below.

The browser ran a local production build on sheet A3-111, page 12 of the [public sample set](../../../backend/data/sample_project/SOURCE.md). The test used a temporary workspace and simulated service responses. The example fan, four-foot unsized run and conflicting schedule tag exercise the controls. They are test inputs, so the screenshots do not measure detection accuracy. The background indexing status reflects the isolated test setup.

The recording starts after the canvas opens and plays at 1.5× speed. The tester opens the review lists, selects a mark, adds two suggestions, keeps them and opens the estimate warning. The tester then cancels.

## Review the discrepancy

![HVAC review areas and conflicting fan marks](review-checks.png)

## Inspect the suggestions

![Two test suggestions in the canvas](review-placed.png)

## Check the estimate before sending

![One kept run requires confirmation because its size is missing](review-estimate.png)

## Inspect the reason for a possible size

Hover over the dashed test duct. The fixture supplies conflicting 10x6 and 14x14 sizes and a proposed 14x14 from the in-line label and measured walls. The run still shows Needs size and keeps its four feet. The sample floor plan and simulated response demonstrate the review control only.

![Review note showing the two readings and the proposed size on the canvas](review-size.png)

## DWG and PDF drawing checks

![Drawing checks in the HVAC results panel](cad-panel.png)

This Chromium capture mounts the app's HVAC result body with the saved response from a disposable local project. All three drawing-check buttons sent a canvas frame containing the target location. The test checks those coordinates. The full canvas animation is unverified.

![Original detector lines and saved duct measurements](cad-comparison.png)

![SD-7 with three original fragments and one saved run](cad-sd7.png)

The side-by-side diagnostic uses plotted CAD edges, raw v8.5 coordinates on the left and the reopened estimate's shape vertices on the right. The orange selection highlights SD-7. The SD numbers on both sides come from the CAD block attributes. Device detection still has a miss and a duplicate.

### How the test works

The fictional AC1027 DWG was generated with ezdxf and ACadSharp 3.8.0. Two 76 ft trunks and eight 13 ft branches give 256 ft of straight centerlines at 2.5 ft per plotted inch. There are eight square supply devices, including two rotated 90 degrees. Each has one visible tag and three invisible attributes. The app converted the DWG with the repository's ACadSharp reader built for this test.

We ran v8.5 on the app's exported single-page PDF and replayed the result through the sizing and quantity checks using an isolated transport fixture. The simulated index supplied eight schedule rows and a legend. SD-4 deliberately reads 999 CFM in that schedule and 175 CFM in the block. These checks do not measure real schedule extraction.

| Check | Expected | Observed |
| --- | --- | --- |
| DWG identities and attached attributes | 8 and 32 | 8 and 32, including 24 hidden |
| One marker per CAD device | 8 | 6 uniquely paired, SD-2 missed and SD-6 doubled |
| Test schedule and legend | 6 links each | 6 each, SD-4 discrepancy flagged |
| Raw detector length | 256 ft | 76 ft, 9 fragments |
| SD-7 supply branch | One 13 ft run | 3 fragments replaced by one 13 ft run |
| Calibrated CAD-assisted lengths | 180 ft supply and 76 ft return | 180 ft and 76 ft rounded to 0.01 ft |
| Reopened endpoints | 10 unique pairs from the drawn geometry | All 20 endpoints within 0.001 ft on this fixture |
| Save without confirmation | Block unresolved quantities | HTTP 422 for 10 traced runs and 3 devices |
| Disposable estimate after simulated confirmation and restart | 18 shapes and 4 unpriced lines | Identical before and after restart |

### Diagonal ducts and a separate elbow

![Saved suggestions and original linework on the second synthetic sheet](cad-diagonals.png)

The diagnostic combines plotted DXF edges with the seven reopened centerlines. The test deliberately reverses some edge directions and uses a non-square sheet. Two diagonals meet at a size change. Two straight sections stop at a 90-degree elbow. Straight length excludes the fitting.

| Check | Expected | Observed |
| --- | --- | --- |
| Straight sections | 7 runs totaling 240 ft | Live v8.5 returned 0 runs. CAD-assisted replay restored 7, including 4 diagonals |
| Length by service | 150 ft supply, 50 ft return, 40 ft exhaust | All three matched within 0.001 ft |
| Endpoints and sizes | 14 endpoints, 7 size labels | All matched within 0.001 ft and all 7 sizes matched |
| Save and restart | Hold until confirmation, then 7 shapes and 5 unpriced lines | HTTP 422, simulated confirmation, identical reopened estimate |

The screenshot shows a local diagnostic made from saved shape vertices. The second test is also a fictional case used for development. These results cover straight sections with isolated paired edges, explicit native size and service labels and a confirmed uniform scale.

### Reproduction

From the backend directory with the normal test dependencies installed, run the following. The first command uses minimal saved v8.5 rows with a DXF containing the same geometric layout and callouts. It tests confirmed-scale reconstruction and the review-only fallback. The second needs the compiled DWG converter. Check the test output for a skip if the executable is missing.

```sh
python -m pytest -q tests/test_hvac_cad.py tests/test_hvac_trace.py
OTP_DWG2DXF=/absolute/path/to/Dwg2Dxf python -m pytest -q -rs tests/test_reading_dwg.py
```

The test fixtures use fictional data. The live detector run, integration replay and screenshots are development observations. The tests cover import, viewport projection, integrity, ambiguity, endpoints, fragment replacement, system and size conflicts. Unseen DWGs, broken edges and curved ducts remain unverified for this recovery method.
