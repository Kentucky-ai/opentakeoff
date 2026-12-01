# The suite screen in the running app

`node e2e/cv-suite-screens.mjs` (the real `backend/local_server.py` and the built frontend, 1440x900, dark, on the
fictional four-sheet set from `e2e/cv-suite-set.py`). The panel docks on the right of the canvas; the Takeoffs panel and
the conditions rail step aside while it is open, and the Conditions button brings them back.

| Screen | Plan (A101) | Below the plan |
|---|---|---|
| `a-doors-door-schedule.png` | doors in their hardware set's colour (free, open-source reader) | A601 door schedule, every row boxed in its door's colour; 107 dashed amber (scheduled, not drawn) |
| `b-windows-window-schedule.png` | the window model's finds in their type's colour, SF1 storefront | A601 **window** schedule (its own cells), W3 dashed amber (scheduled, not found) |
| `c-walls-wall-types.png` | wall runs in their wall type's colour | A501 wall-type legend, each type boxed in its colour |

## Against the open-source `DoorsSuitePanel`

Same structure and the open-source CSS verbatim (`cvSuitePanel.css`, scoped under `.cv-panel`): header with close,
summary line with the "needs your answer" count, progress bar, "Add N to estimate" with the answers left, "Close the
schedule" with rows checked, the To review / All / Types (Hardware sets) / Schedule (Legend) tabs, question cards
(Show me) and rows with Checked / Needs a look. Differences:

- the bar's class is `cv-bar` (the app already has a `.ds-bar`);
- a Doors / Windows switcher under the title when one trade has two suites;
- the model's confidence on each window and wall find (doors have no model score);
- "Find again on this sheet" for the models; the open-source "Find more doors" row (its in-browser detector) is not on
  the doors suite yet: in this app it is the Doors panel's Find more doors (`backend/door_detect.py`), still separate.
