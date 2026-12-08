"""LF of vector wall-face pairs the model's wall outlines cover vs miss. argv: walls.json, pairs.json, ppf; writes overlay."""
import json, sys, math
from PIL import Image, ImageDraw
wj, pj, ppf = sys.argv[1], sys.argv[2], float(sys.argv[3])
d = json.load(open(wj)); s = list(d["sheets"].values())[0]; W, H = s["page_pt"]
polys = [[(x * W, y * H) for x, y in w["outline_norm"]] for w in s["walls"]]
def inside(pt, poly):
    x, y = pt; c = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1: c = not c
    return c
def dseg(p, a, b):
    ax, ay = a; bx, by = b; px, py = p; dx, dy = bx - ax, by - ay; L = dx * dx + dy * dy
    t = 0 if L == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / L)); return math.hypot(px - ax - t * dx, py - ay - t * dy)
def covered(p):
    return any(inside(p, g) or min(dseg(p, a, b) for a, b in zip(g, g[1:] + g[:1])) < 4 for g in polys)
pairs = [x for x in json.load(open(pj))["segs"] if 3 <= x["t_in"] <= 12]
cov = miss = 0.0; missed = []
for x in pairs:
    (x0, y0), (x1, y1) = x["p"], x["q"]; L = math.hypot(x1 - x0, y1 - y0); n = max(1, int(L / (ppf / 2)))
    for i in range(n):
        t = (i + .5) / n; p = (x0 + t * (x1 - x0), y0 + t * (y1 - y0))
        if covered(p): cov += L / n / ppf
        else: miss += L / n / ppf; missed.append(p)
print(json.dumps({"pairs": len(pairs), "pair_lf": round(cov + miss, 1), "covered_lf": round(cov, 1), "missed_lf": round(miss, 1),
                  "model_network_lf": round(sum(w["length_ft"] for w in s["walls"]), 1)}))
if len(sys.argv) > 5:
    import os
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
    import pdfdoc   # PDFium boundary; PyMuPDF (AGPL) is never imported by shipped code
    pg = pdfdoc.open_pdf(sys.argv[5])[int(sys.argv[6]) - 1]; z = 1.5
    im = pdfdoc.render(pg, zoom=z).convert("RGB"); dr = ImageDraw.Draw(im, "RGBA")
    for g in polys: dr.polygon([(a * z, b * z) for a, b in g], outline=(29, 78, 216, 255), fill=(29, 78, 216, 50))
    for x in pairs: dr.line([(x["p"][0] * z, x["p"][1] * z), (x["q"][0] * z, x["q"][1] * z)], fill=(0, 160, 0, 200), width=2)
    for p in missed: dr.ellipse([p[0] * z - 3, p[1] * z - 3, p[0] * z + 3, p[1] * z + 3], fill=(220, 0, 0, 255))
    im.save(sys.argv[4])
