"""PROXY for AGENT rings (no model run): each estimator reference ring degraded like an agent trace that missed the
linework — the whole ring offset in or out by 0.12-0.3 ft (mitred, seeded, so the shape and its notches survive and
every edge is off the lines; the cleanup then runs), through the agent-path cleanup
(floor_edges.straighten_rows agent=True) under each face rule, scored against the references.
Rules: centreline (no face snap), face (always), and width<=T (face only for strokes no wider than T ft).
Run from anywhere: python evals/mcp-workflow-bench/agent_faces_proxy.py"""
import json, math, random, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'backend'))
import floor_edges as fe
from shapely.geometry import Polygon
ROOT = Path(__file__).resolve().parent / 'plan-set'
SETS = {'control': 'sample-plan.pdf#1', 'stcloud': 'sample-finish-plan.pdf#1', 'roseburg': 'va-roseburg-a03a.pdf#1',
        'porterville': 'porterville-adu-a1-101.pdf#1'}
_faces = fe._to_faces


def rule(limit):
    """limit None = never snap to the face; inf = always; T = only strokes no wider than T ft."""
    def to_faces(edges, lines, strokes, ring):
        if limit is None:
            return
        keep = {i: l for i, l in enumerate(lines) if isinstance(l, tuple) and l[2] and strokes.width(l[0], l[1]) > limit}
        _faces(edges, lines, strokes, ring)
        for i, l in keep.items():
            lines[i] = l
    return to_faces


def degrade(pts, rng):
    d = rng.uniform(0.12, 0.3) * rng.choice((-1, 1))
    g = Polygon(pts).buffer(d, join_style=2, mitre_limit=10)
    if g.geom_type != "Polygon" or g.is_empty:
        return pts
    return list(g.exterior.coords)[:-1]


RULES = {"centreline": None, "face": math.inf, "width<=0.05ft": 0.05, "width<=0.1ft": 0.1, "width<=0.2ft": 0.2}
sheets = {}
for s, sid in SETS.items():
    ref = json.load(open(ROOT / s / 'reference.json'))
    W = ref['source']['pdf_points']['width'] * 2; H = ref['source']['pdf_points']['height'] * 2
    f = ref['scale']['feet_per_image_px']
    fx, fy = W * f, H * f
    st = fe.sheet_strokes(ROOT / s, sid, fx, fy)
    ws = sorted(st.widths.values())
    sheets[s] = (ref, f, fx, fy, st)
    print(f"{s}: stroke widths (ft) median {ws[len(ws)//2]:.3f}, p90 {ws[int(len(ws)*.9)]:.3f}, max {ws[-1]:.3f}")
for name, limit in RULES.items():
    fe._to_faces = rule(limit)
    errs, by, changed, fixed_err, raw_err = [], {}, 0, [], []
    for s, (ref, f, fx, fy, st) in sheets.items():
        for seed in range(5):
            rng = random.Random(1000 + seed)
            rows = [{'index': i, 'verts_norm': [[x / fx, y / fy] for x, y in degrade([(x * f, y * f) for x, y in r['verts_px']], rng)]}
                    for i, r in enumerate(ref['rooms'])]
            before = [[list(v) for v in row['verts_norm']] for row in rows]
            report = fe.straighten_rows(rows, st, fx, fy, agent=True)
            moved = {x.get('index') for x in report if 'vertices' in x}
            changed += len(moved)
            for k, (r, row) in enumerate(zip(ref['rooms'], rows)):
                a_ref0 = Polygon([(x * f, y * f) for x, y in r['verts_px']]).area
                raw_err.append(abs(Polygon([(x * fx, y * fy) for x, y in before[k]]).area - a_ref0) / a_ref0 * 100)
                if k in moved:
                    fixed_err.append(abs(Polygon([(x * fx, y * fy) for x, y in row['verts_norm']]).area - a_ref0) / a_ref0 * 100)
            for r, row in zip(ref['rooms'], rows):
                a_ref = Polygon([(x * f, y * f) for x, y in r['verts_px']]).area
                a = Polygon([(x * fx, y * fy) for x, y in row['verts_norm']]).area
                e = (a - a_ref) / a_ref * 100
                errs.append(abs(e)); by.setdefault(s, []).append(abs(e))
    print(f"{name:14} mean |err| {sum(errs)/len(errs):.3f}%  median {sorted(errs)[len(errs)//2]:.3f}%  within 0.75%: "
          f"{sum(e <= .75 for e in errs)}/{len(errs)}  | " + "  ".join(f"{s} {sum(v)/len(v):.2f}%" for s, v in by.items()))
    print(f"{'':14} cleaned {changed}/{len(errs)} rings; those: mean |err| {sum(fixed_err)/max(1,len(fixed_err)):.3f}%, "
          f"within 0.75%: {sum(e <= .75 for e in fixed_err)}/{len(fixed_err)}; as degraded (no cleanup): mean {sum(raw_err)/len(raw_err):.2f}%")
fe._to_faces = _faces
