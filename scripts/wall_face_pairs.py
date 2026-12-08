"""Vector wall-face pairs: parallel horizontal/vertical drawn strokes 2.5-14 in apart whose overlap is >= 2 ft, with no
other parallel stroke between them. Prints pairs (centreline segments in page-display pt) + total LF. A rough count of
drawn walls, not a takeoff: casework/door-frame doubles count too, curved/diagonal walls don't."""
import sys, json, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'backend'))
import pdfdoc   # PDFium boundary; PyMuPDF (AGPL) is never imported by shipped code
pdf, pno, ppf = sys.argv[1], int(sys.argv[2]), float(sys.argv[3])
clip = [float(v) for v in sys.argv[4].split(",")] if len(sys.argv) > 4 and sys.argv[4] else None
minw = float(sys.argv[5]) if len(sys.argv) > 5 else 0.0
pg = pdfdoc.open_pdf(pdf)[pno - 1]; M = pg.rotation_matrix
H, V = [], []
for d in pdfdoc.shared_drawings(pg):
    if minw and (d.get("width") or 0) < minw: continue
    for it in d["items"]:
        if it[0] == "l": segs = [(it[1], it[2])]
        elif it[0] == "re":
            r = it[1]; q = [pdfdoc.Point(r.x0, r.y0), pdfdoc.Point(r.x1, r.y0), pdfdoc.Point(r.x1, r.y1), pdfdoc.Point(r.x0, r.y1)]
            segs = [(q[i], q[(i + 1) % 4]) for i in range(4)]
        else: continue
        for a, b in segs:
            a, b = a * M, b * M
            if clip and not all(clip[0] <= p.x <= clip[2] and clip[1] <= p.y <= clip[3] for p in (a, b)): continue
            if abs(a.y - b.y) < 0.3 and abs(a.x - b.x) > 6: H.append((a.y, min(a.x, b.x), max(a.x, b.x)))
            elif abs(a.x - b.x) < 0.3 and abs(a.y - b.y) > 6: V.append((a.x, min(a.y, b.y), max(a.y, b.y)))
def pairs(L):
    L = sorted(set((round(c, 1), round(s, 1), round(e, 1)) for c, s, e in L)); out = []
    for i, (c, s, e) in enumerate(L):
        best = None
        for c2, s2, e2 in L[i + 1:]:
            g = c2 - c
            if g < 2.5 / 12 * ppf: continue
            if g > 14 / 12 * ppf: break
            o0, o1 = max(s, s2), min(e, e2)
            if o1 - o0 >= 2 * ppf:
                between = any(c < c3 < c2 and max(s3, o0) < min(e3, o1) - 1 for c3, s3, e3 in L)
                if not between: best = (c2, o0, o1); break
        if best: out.append(((c + best[0]) / 2, best[1], best[2], best[0] - c))
    # merge collinear duplicates (one wall face split in pieces pairs several times)
    out.sort(); merged = []
    for c, s, e, t in out:
        if merged and abs(merged[-1][0] - c) < 1 and s <= merged[-1][2] + 1:
            merged[-1][2] = max(merged[-1][2], e)
        else: merged.append([c, s, e, t])
    return merged
ph, pv = pairs(H), pairs(V)
segs = [{"p": [s, c], "q": [e, c], "t_in": round(t / ppf * 12, 1)} for c, s, e, t in ph] + \
       [{"p": [c, s], "q": [c, e], "t_in": round(t / ppf * 12, 1)} for c, s, e, t in pv]
lf = sum(abs(x["q"][0] - x["p"][0]) + abs(x["q"][1] - x["p"][1]) for x in segs) / ppf
print(json.dumps({"page_rect": [pg.rect.width, pg.rect.height], "pairs": len(segs), "lf": round(lf, 1), "segs": segs}))
