"""PROXY, not the floor model (which is a paid hosted service): each estimator reference ring degraded like a raster
outline (densified every ~0.8 ft with up to 0.12 ft of seeded perpendicular noise), then the floor-model cleanup
(floor_edges.straighten_rows, agent=False) with the stroke centreline (MODEL_FACES False) vs the room-side face
(True), scored against the references. Run from backend/: python ../evals/mcp-workflow-bench/model_faces_proxy.py"""
import json, math, random, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'backend'))
import floor_edges as fe
from shapely.geometry import Polygon
ROOT = Path(__file__).resolve().parent / 'plan-set'
SETS = {'control': 'sample-plan.pdf#1', 'stcloud': 'sample-finish-plan.pdf#1', 'roseburg': 'va-roseburg-a03a.pdf#1', 'porterville': 'porterville-adu-a1-101.pdf#1'}

def degrade(pts, rng, step_ft=0.8, noise_ft=0.12):
    """densify each edge every ~step_ft with perpendicular noise (raster error ~1-3")"""
    out = []
    for i in range(len(pts)):
        (x0, y0), (x1, y1) = pts[i], pts[(i + 1) % len(pts)]
        L = math.dist((x0, y0), (x1, y1)); n = max(1, int(L / step_ft))
        nx, ny = (-(y1 - y0) / L, (x1 - x0) / L) if L else (0, 0)
        for k in range(n):
            t = k / n; e = rng.uniform(-noise_ft, noise_ft) if k else 0.0
            out.append((x0 + (x1 - x0) * t + nx * e, y0 + (y1 - y0) * t + ny * e))
    return out

res = {False: [], True: []}
for faces in (False, True):
    fe.MODEL_FACES = faces
    for s, sid in SETS.items():
        ref = json.load(open(ROOT / s / 'reference.json'))
        W = ref['source']['pdf_points']['width'] * 2; H = ref['source']['pdf_points']['height'] * 2
        f = ref['scale']['feet_per_image_px']; fx, fy = W * f, H * f
        st = fe.sheet_strokes(ROOT / s, sid, fx, fy)
        for seed in range(5):
            rng = random.Random(seed)
            rows = []
            for i, r in enumerate(ref['rooms']):
                pts = degrade([(x * f, y * f) for x, y in r['verts_px']], rng)
                rows.append({'index': i, 'verts_norm': [[x / fx, y / fy] for x, y in pts]})
            fe.straighten_rows(rows, st, fx, fy)
            for r, row in zip(ref['rooms'], rows):
                a_ref = Polygon([(x * f, y * f) for x, y in r['verts_px']]).area
                a = Polygon([(x * fx, y * fy) for x, y in row['verts_norm']]).area
                res[faces].append((s, r['label'], seed, (a - a_ref) / a_ref * 100))
for faces in (False, True):
    e = [abs(x[3]) for x in res[faces]]
    within = sum(1 for v in e if v <= 0.75)
    print('FACE' if faces else 'CENTRELINE', f'mean |err| {sum(e)/len(e):.3f}%  median {sorted(e)[len(e)//2]:.3f}%  within 0.75%: {within}/{len(e)}  max {max(e):.2f}%')
    by = {}
    for s, lab, seed, v in res[faces]: by.setdefault((s, lab), []).append(v)
    print('   ', '; '.join(f"{s[:4]}/{lab[:10]} {sum(v)/len(v):+.2f}" for (s, lab), v in by.items()))
