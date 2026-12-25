# Model Card: `VectorGraphNet` v1 (Vector Linework Graph Classifier)

**Issue:** [#628](https://github.com/Kentucky-ai/opentakeoff/issues/628)  
**License:** Apache-2.0 (code, weights, training recipe, and procedural dataset generator)

## Summary

`VectorGraphNet` is a lightweight 3-layer Relational Message-Passing Graph Neural Network that classifies each vector drawing primitive (segment) on a plan sheet into 9 semantic classes:

1. `wall_face`
2. `door_swing` (door leaf or swing arc)
3. `window`
4. `hatch`
5. `dimension_leader`
6. `text_outline`
7. `furniture_casework`
8. `grid_line`
9. `other`

Its predictions refine the inputs to the wall-network room tracer (`frontend/src/lib/netroom.js`), while low-confidence elements (`< 0.55` for wall rescue, `< 0.78` for non-wall suppression) are left to the existing rule-based classifiers (`frontend/src/lib/ink.js`, `frontend/src/lib/wallnetwork.ts`). All traced rooms land as unreviewed proposals, never committed quantities.

## Graph & Architecture

- **Nodes:** Individual vector segments with 28 geometric, stylistic, local-density, and optional layer-name features (`D_in = 28`). Layer features are zeroed on 50% of training steps so the model works when layer names are missing or flattened.
- **Edges (4 typed relations, constructed in $O(N)$ via a $2.0\text{ ft}$ spatial hash grid):**
  - `adjacency`: endpoint-to-endpoint or T-junction within $0.18\text{ ft}$
  - `collinearity`: parallel within $0.12\text{ ft}$ lateral offset and $\le 1.5\text{ ft}$ gap
  - `parallel_offset`: parallel within $[0.10, 1.8]\text{ ft}$ lateral offset and overlapping $\ge 0.25\text{ ft}$ ($\ge 12\%$ of max length)
  - `containment`: segment midpoints inside closed subpath bounding boxes
- **Network:** Input projection (`28 -> 48`, LayerNorm + ReLU) + 3 residual Relational Message-Passing layers (`hidden = 48`, 4 relation matrices per layer) + linear head (`48 -> 9`).
- **Footprint:** `frontend/src/lib/vectorGnnWeights.json` and `backend/os_models/vector_gnn_weights.json` (~348 KB JSON). Zero external runtime dependencies in JS (`frontend/src/lib/vectorGnn.js`); NumPy-only in Python (`backend/os_models/vector_gnn.py`).
- **CPU Scaling:** $O(N)$ spatial hashing with a local candidate cap of 64 neighbors per cell window; 25,000 primitives classify in ~6.3 s on CPU in JS.

## Training Data & Reproducible Recipe

| Source | License | Usage |
| --- | --- | --- |
| Procedural Vector Plan Generator (`scripts/vector_gnn/dataset.py`) | Apache-2.0 | 48 train / 12 val / 20 held-out test sheets (clean control + dirty/flattened sheets with hatch over walls, vector text outlines, casework/furniture, uniform pen weights, and stripped/meaningless layer names) |

No customer drawings, real company/person names, or gated/non-commercial datasets or weights are used.

```bash
python -u scripts/vector_gnn/train.py --epochs 35
python -u scripts/vector_gnn/eval.py
node scripts/eval_vector_gnn_rooms.mjs
```

## Evaluation

### Element Classification (20 Held-Out Sheets, 7,915 Segments)

With available layers (`Overall Acc: 0.9979`, `Macro-F1: 0.9981`) and with layers stripped (`Overall Acc: 0.9979`, `Macro-F1: 0.9981`):

| Class | Support | Precision | Recall | F1 |
| --- | ---: | ---: | ---: | ---: |
| `wall_face` | 870 | 0.989 | 0.992 | 0.990 |
| `door_swing` | 1243 | 1.000 | 1.000 | 1.000 |
| `window` | 162 | 0.994 | 1.000 | 0.997 |
| `hatch` | 1829 | 0.997 | 0.995 | 0.996 |
| `dimension_leader` | 200 | 1.000 | 1.000 | 1.000 |
| `text_outline` | 1224 | 1.000 | 1.000 | 1.000 |
| `furniture_casework` | 732 | 1.000 | 1.000 | 1.000 |
| `grid_line` | 1575 | 1.000 | 1.000 | 1.000 |
| `other` | 80 | 1.000 | 1.000 | 1.000 |

### Downstream Room Tracer (`node scripts/eval_vector_gnn_rooms.mjs`)

Rooms within 5% of ground-truth area (`netroom.js` Rules Alone vs GNN + Rules):

| Split | Rules Alone (`NOGNN`) | GNN + Rules |
| --- | ---: | ---: |
| Clean Control (8 sheets, 42 rooms) | 41/42 (97.6%) | **42/42 (100.0%)** |
| Hard / Dirty (12 sheets, 60 rooms) | 9/60 (15.0%) | **51/60 (85.0%)** |
| All Held-Out (20 sheets, 102 rooms) | 50/102 (49.0%) | **93/102 (91.2%)** |
| Total Tracer + GNN Time | 5,450 ms | **3,265 ms** |

## Known Limitations

- Trained on procedural synthetic vector sheets; real-world CAD exports with unusual curved curtain walls or non-standard scale calibration were not evaluated on external AEC-Geometric-Bench sheets (not bundled in this repository).
- Requires an approximate `ftPx` scale for physical distance thresholds (falls back to `16 px/ft` if unset).
