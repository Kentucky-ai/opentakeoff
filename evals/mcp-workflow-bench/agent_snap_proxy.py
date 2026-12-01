"""PROXY for AGENT rings that miss the linework (no model run): each of the 19 estimator reference rings offset in or out
by 0.12-0.3 ft (mitred, 5 seeds), through the agent-path cleanup under each snapping setup, scored against the
references. Setups: the snap reach (floor_edges.AGENT_SNAP_FT) and whether the face on the room's side (nearest the
ring's centroid) wins (AGENT_ROOM_SIDE). "still off" = rings whose result is still not on the linework (on_linework),
("flagged for review" counts the flags the cleanup reported: every ring that was off the drawing as submitted;
"not flagged" rings are the ones that were on it). Run: python evals/mcp-workflow-bench/agent_snap_proxy.py"""
import json, random, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'backend'))
import floor_edges as fe
from shapely.geometry import Polygon
ROOT = Path(__file__).resolve().parent / 'plan-set'
SETS = {'control': 'sample-plan.pdf#1', 'stcloud': 'sample-finish-plan.pdf#1', 'roseburg': 'va-roseburg-a03a.pdf#1',
        'porterville': 'porterville-adu-a1-101.pdf#1'}
# (name, AGENT_SNAP_FT, AGENT_ROOM_SIDE, AGENT_MOVE_FT: the agent rings' area guard, |area change| <= it x perimeter)
SETUPS = [("before (snap 0.4, guard 0.25)", None, False, 0.25), ("snap 0.25", 0.25, False, 0.25), ("snap 0.2", 0.2, False, 0.25),
          ("snap 0.15", 0.15, False, 0.25), ("room-side", None, True, 0.25), ("room-side + snap 0.3", 0.3, True, 0.25),
          ("room-side + snap 0.25", 0.25, True, 0.25), ("room-side + snap 0.2", 0.2, True, 0.25),
          ("guard 0.35", None, False, 0.35), ("guard 0.5", None, False, 0.5),
          ("room-side + guard 0.35 (chosen)", None, True, 0.35), ("room-side + guard 0.5", None, True, 0.5)]


def degrade(pts, rng):
    d = rng.uniform(0.12, 0.3) * rng.choice((-1, 1))
    g = Polygon(pts).buffer(d, join_style=2, mitre_limit=10)
    return pts if g.geom_type != "Polygon" or g.is_empty else list(g.exterior.coords)[:-1]


sheets = {}
for s, sid in SETS.items():
    ref = json.load(open(ROOT / s / 'reference.json'))
    W = ref['source']['pdf_points']['width'] * 2; H = ref['source']['pdf_points']['height'] * 2
    f = ref['scale']['feet_per_image_px']
    sheets[s] = (ref, f, W * f, H * f, fe.sheet_strokes(ROOT / s, sid, W * f, H * f))
results = {}
DEFAULTS = (fe.AGENT_SNAP_FT, fe.AGENT_ROOM_SIDE, fe.AGENT_MOVE_FT)
for name, snap, room, move in SETUPS:
    fe.AGENT_SNAP_FT, fe.AGENT_ROOM_SIDE, fe.AGENT_MOVE_FT = snap, room, move
    errs, still_off, exact_on_line, flagged, clean = [], 0, True, 0, []
    for s, (ref, f, fx, fy, st) in sheets.items():
        # hard constraint: the reference rings themselves (on the linework) come back exactly
        rows = [{'index': i, 'verts_norm': [[x * f / fx, y * f / fy] for x, y in r['verts_px']]} for i, r in enumerate(ref['rooms'])]
        exact_on_line &= fe.straighten_rows(rows, st, fx, fy, agent=True) == []      # no change and no flag
        for seed in range(5):
            rng = random.Random(1000 + seed)
            rows = [{'index': i, 'verts_norm': [[x / fx, y / fy] for x, y in degrade([(x * f, y * f) for x, y in r['verts_px']], rng)]}
                    for i, r in enumerate(ref['rooms'])]
            rep = fe.straighten_rows(rows, st, fx, fy, agent=True)
            flags = {x.get("index") for x in rep if "review" in x}
            flagged += len(flags)
            for k, (r, row) in enumerate(zip(ref['rooms'], rows)):
                pts = [(x * fx, y * fy) for x, y in row['verts_norm']]
                a_ref = Polygon([(x * f, y * f) for x, y in r['verts_px']]).area
                errs.append(abs(Polygon(pts).area - a_ref) / a_ref * 100)
                still_off += not fe.on_linework(pts, st)
                if k not in flags:
                    clean.append(errs[-1])
    results[name] = (sum(errs) / len(errs), sorted(errs)[len(errs) // 2], sum(e <= .75 for e in errs), len(errs), still_off, exact_on_line)
    print(f"{name:24} mean |err| {results[name][0]:6.3f}%  median {results[name][1]:6.3f}%  within 0.75%: {results[name][2]:3}/{results[name][3]}"
          f"  still off the lines: {still_off:3}  flagged for review: {flagged:3}  on-line refs exact: {exact_on_line}")
    print(f"{'':24}   not flagged: {len(clean)}, of those within 0.75%: {sum(e <= .75 for e in clean)}, "
          f"mean |err| {sum(clean) / max(1, len(clean)):.3f}%")
fe.AGENT_SNAP_FT, fe.AGENT_ROOM_SIDE, fe.AGENT_MOVE_FT = DEFAULTS
