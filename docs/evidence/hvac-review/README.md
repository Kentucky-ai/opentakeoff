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

This Chromium capture mounts the app's HVAC result body on its own with the saved response from a disposable local project. Each of the nine buttons sent a canvas frame containing the target location. This test checks the event and its coordinates. It does not test the final canvas animation.

![Fictional plotted duct lines and the model's detections](cad-comparison.png)

The comparison is a separate diagnostic view reconstructed from plotted vectors and detector coordinates. Blue shows predictions. Orange shows spans without a qualifying model line. A partial or off-center prediction can overlap an orange span. Never add the highlighted lengths to a takeoff.

### How the test works

The fictional AC1027 DWG was generated with ezdxf and ACadSharp 3.8.0. The two 76 ft trunks and eight 13 ft branches give 256 ft of straight centerlines at 2.5 ft per plotted inch. There are eight square supply devices, including two rotated 90 degrees. Each has one visible tag and three invisible attributes. The app converted the DWG with the repository's ACadSharp reader built for this test. A live v8.5 run on the exported single-page PDF reported 76 ft, nine rigid detections and eight grille markers. This is a failure case for unattended takeoff.

We replayed that output through the existing sizing and quantity checks using an isolated transport fixture for the hosted job. The test index supplied eight schedule rows and a legend. SD-4 deliberately reads 999 CFM in that schedule and 175 CFM in the block. No real schedule extraction was tested here.

| Check | Expected | Observed |
| --- | --- | --- |
| DWG block identities and attached attributes | 8 and 32 | 8 and 32, including 24 hidden |
| One marker per CAD device | 8 | 6 uniquely paired, SD-2 missed and SD-6 doubled |
| Reconciliation with test schedule and legend | 6 links each | 6 each, SD-4 disagreement flagged |
| CAD review without changing model counts | 8 markers and 9 runs | 8 markers and 9 runs, 6 possible duct gaps |
| Save with unresolved placed conflicts | Confirmation required | HTTP 422 for three devices |
| Disposable estimate after simulated confirmation and restart | Same 17 shapes and 3 lines | Identical, unpriced |

### Reproduction

From the backend directory with the normal test dependencies installed, run the following. The first command uses the included minimal v8.5 rows and a DXF with the same geometric layout. It needs no hosted service. The second command needs the compiled DWG converter. Check the test output for a skip if the executable is missing.

```sh
python -m pytest -q tests/test_hvac_cad.py
OTP_DWG2DXF=/absolute/path/to/Dwg2Dxf python -m pytest -q -rs tests/test_reading_dwg.py
```

The fixture includes plotted geometry and fictional identifiers only. The live detector run and UI capture are observations from development. The deterministic tests cover import, viewport projection, integrity checks, repetition, correspondence, ambiguity, dimensions, conflicting systems and possible gaps. They do not certify accuracy on unseen CAD files.
