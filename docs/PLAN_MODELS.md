# The suite screen: doors, windows, walls

The open-source Doors Suite's screen is the one screen every computer-vision model plugs into (owner 2026-12-01):
`frontend/src/components/CvSuitePanel.jsx` (the side panel), `CvSuite.jsx` (loading, the plan overlay, the schedule rows
boxed in the split view, the dock) and `lib/cvSuite.js` (one adapter per model, giving a single view shape). The
panel has the same parts for every model:
- a summary of what was found, how many match the schedule or legend, and how many need your answer;
- "Add N to estimate";
- "Close the schedule": the schedule or legend split below the plan, with each row boxed in its type's colour;
- the To review / All / Types / Schedule tabs, and Checked / Needs a look on each row;
- the model's confidence on each find.

| | Doors | Windows | Walls | Floors |
|---|---|---|---|---|
| Read by | open-source door reader + `lib/os/doorSuite.ts` (verbatim), on this computer | Kentucky AI window model | Kentucky AI wall model | Kentucky AI floor model |
| Price | free (what the open-source app reads free) | paid | paid | paid |
| Linked to | door schedule, spec 08 71 00 hardware sets | window schedule rows, by the tag beside each window | wall types, by the tag on each run or the set's interior default note | room-finish floor finish, by the room tag inside each area |
| Linking needs | nothing | Plan Indexer | Plan Indexer | Plan Indexer |
| Measured as | openings, frames, leaves, hardware sets (count) | count (storefront kept apart) | LF per type | SF per finish |
| Opens with | Doors & Windows trade | Doors & Windows trade | drywall / framing | flooring |

**Floors are not offered yet** (owner 2026-12-01: there is no floors model). No trade opens a Floors suite, the routes
refuse `floors`, and nothing calls a floor model. The column above and the floors contract below describe the adapter
that is ready for one (`plan_models.NOT_OFFERED`, `read_areas`, `model_suites.floors`, the floors branch of
`lib/cvSuite.js` `modelView`); offering it is the entry in `MODELS`, `floors` in `main.PLAN_MODEL_KINDS` and the trade in
`CvSuite.jsx` `suitesFor`.

A free account sees the Doors suite only. Windows and walls need the company's Kentucky AI models: without
them nothing shows and no call is made.

## Free door reads

- `GET /api/projects/{id}/canvas/door-suite/docs`: the door schedule and the hardware sets, read over every loaded PDF
  (`os_reading.door_docs`).
- `GET /api/projects/{id}/canvas/door-suite/sheet?sheet=`: one sheet's doors, tags, tone and count points
  (`os_reading.door_sheet`).

Both run `mcp/scripts/os_read_cli.mjs` (`door-docs`, `door-sheet`) over the verbatim open-source code. The browser runs
`buildDoorSuite` with the person's answers.

## App routes

- `GET /api/projects/{id}/plan-models/{windows|walls}` returns the stored reads, counted and linked
  (`project_record/model_suites.py`), plus `model` (whether the model can run). It makes no model call and opens no PDF.
- `POST /api/projects/{id}/plan-models/{kind}/run?sheet=` runs the model on one sheet. The read is kept in
  `index/plan_models/<kind>.json`, so opening the panel again costs nothing.
- `POST /api/projects/{id}/plan-models/{kind}/answer` saves a person's answer: leave a find out, count it, check a
  row, add a note. `GET …/answers` reads them back. `kind` here also takes `doors`.
- `{kind}` is `windows` or `walls`.

## Platform contract (what the app sends and reads)

The app calls only `POST /api/ka/v1/models/<slug>/predict` through `kentucky_ai.call("hosted_models", ...)`. It holds no
model host, no model key and no price. Slugs: `OTP_WINDOW_DETECT_MODEL` (default `window-detector`) and
`OTP_WALL_DETECT_MODEL` (default `wall-detector`); for a future floors model, `OTP_FLOOR_DETECT_MODEL` (default
`floor-detector`, not offered yet).

```
request   {"inputs": {"image_png_b64": "<sheet PNG rendered at px_per_ft>", "px_per_ft": 20 | 24}}
windows   {"boxes": [[x0, y0, x1, y1, score, class], ...]}         render px; class 0 window, 1 storefront
          also read: {"windows": [{"box"|"bbox": [...], "score"|"confidence", "class"|"subtype": "window"|"storefront"}]}
walls     the wall model's own answer (verified live 2026-12-01, passed through by the platform):
          {"walls": [{"subtype", "conf", "poly_pt": [[x, y], ...], "length_ft", "thickness_in", "area_sf", "bbox_pt", ...}],
           "columns", "summary", "model"}. poly_pt and bbox_pt are in the INPUT IMAGE's pixels despite the _pt
          suffix. The app keeps the outline (drawn on the plan, matched against wall-type tags), takes the model's
          length_ft and thickness_in (a thickness over 4 ft is an envelope's, left out). The takeoff line is the
          outline's skeleton (rasterised, thinned, its longest path, simplified: an L-shaped wall turns its corner),
          its ends carried on until it is the model's length_ft, so "Add N LF to estimate" puts the LF the panel shows
          into the estimate (the backend measures every shape from its geometry, so the length lives in the line).
          A wall whose line cannot be made that length without a stretch of more than a wall thickness or 15 % keeps
          its drawn line, is marked length_matched: false, and Add to estimate and its card say so.
          also read: {"walls": [{"points": [[x, y], ...], "score", "class"|"subtype", "thickness_px"?}]}
          also read: {"segments": [[x0, y0, x1, y1, score, class(, thickness_px)], ...]}
                     {"polygons": [{"points": [...], "score", "class"}]}   (an outline, reduced to its centreline)
floors    (not offered yet) {"floors": [{"points": [[x, y], ...], "score", "finish"|"label"|"class"?}]}   render px outlines
          also read: {"polygons": [...]}, {"rooms": [...]}; the request also carries "pdf_page_b64" (the sheet as a
          one-page PDF: the floor model reads the vector page)
either may be wrapped in {"outputs": {...}}; "charged_credits" beside it is passed on; outputs.model.version is kept.
```

Any other shape is refused with a 502. The app never guesses an empty read. Windows render at 20 px/ft, and walls and floors at
24 px/ft, as the model servers' `/v1/health` reports.

## Model servers (as of 2026-12-01; predict needs the owner's key)

| Endpoint | `/v1/health` |
|---|---|
| `kai-window-detector` `POST /v1/windows/predict` | `w8-e08-v1`, classes window and storefront, px_per_ft 20, tile 640, stride 480, thr 0.2 |
| `kai-wall-detector` `POST /v1/walls/predict` | `r11-v1` deeplabv3 (segmentation), classes interior, exterior and existing_poche, px_per_ft 24, tile 512, stride 384 |
| `kai-door-detector` `POST /v1/doors/predict` | `r12-e01-v1`, 7 door subtypes, px_per_ft 20 |
| `kai-plan-models` `POST /v1/{walls,doors,windows,floors}/predict`, `POST /v1/sheet/analyze` | all of the above plus floors `vec6-r11cad-v1` (vector PDF only, requires walls) |

The OpenAPI documents of these servers declare no request or response schema. Until a predict call can be made with
the owner's key, the platform's adapter is the place that turns their answer into the contract above. The walls model
is a segmentation model, so its raw answer is most likely a mask or polygons, not boxes.

## Review an HVAC run

1. In the canvas, open **Run models** and choose **HVAC**. Check the printed scale. If the scale is unconfirmed, you can add available counts first and return for the runs after you confirm the scale.
2. Open **Inspect plan areas** on the result card. Choose an area to zoom to it. The list sorts areas by flagged length and assigns each run to one area by its center. Check the rest of the drawing for omissions.
3. With an up-to-date Plan Indexer record, expand **Schedule checks** or **Drawing checks** and select a mark. Follow its leader to the device. A text match or a repeated group note can overlap equipment already counted. Check the quantity before adding anything.
4. Choose **Add to sheet**. Inspect the suggestions before you keep them. Hover over a shape to see available legend or schedule information.
5. If an unresolved run holds the estimate save, check the sizes, lengths and flex quantities. Choose **Retry** to see the affected conditions. Choose **Cancel** to keep the takeoff separate from the estimate or **Include and send** to accept the listed quantities. A change to a flagged quantity requires confirmation again.

### Check the original drawing

With Plan Indexer access, open **Drawing checks** when available and select a location. New DWG and DXF imports keep block metadata in the project, separate from the plotted PDF. Existing PDF conversions have no block metadata. The app can still compare repeated vector figures and recognizable mechanical layers on those sheets. A current index is needed for schedule and legend links.

Check overlapping device markers, missing devices and conflicting airflow before keeping suggestions. On a new native import with confirmed uniform scale, a straight duct, including a diagonal, can be proposed from two parallel edges with matching endpoints on a recognized mechanical layer. The run also needs a matching nearby printed size and service. The spacing corroborates width and the callout supplies the size. The app replaces qualifying detector fragments with one centerline along the full span. A labeled pair can also supply a run when the detector missed it entirely.

Measurements stop at the ends of each edge pair. Check elbows, transitions and any unpaired gaps separately. The card reports the proposed length. If it differs materially from the model total, the card shows both. Verify both ends, size and system before estimating. Recovered runs require confirmation. Original model files and any hosted material totals remain unchanged. PDF-only sheets and unconfirmed scales retain the review-only checks. Inspect gaps and fittings on the actual drawing.

[See the synthetic DWG test and its limitations](evidence/hvac-review/README.md#dwg-and-pdf-drawing-checks).

The assistant can call `review_hvac_schedule` with a sheet ID to inspect the saved job's review areas and mark discrepancies. This read requires Plan Indexer access. It cannot start a job, edit the sheet or approve quantities.

[See the recorded review and screenshots](evidence/hvac-review/README.md).
