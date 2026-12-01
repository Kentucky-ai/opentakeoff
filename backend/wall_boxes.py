"""Wall-face room boxes from the CAD's heavy strokes — the tier that worked when
both tracers failed on hatched plans.

The flood sees ALL ink, so a whole-floor running-bond hatch defeats it; sam2
returns believable areas on wrong rings. What an estimator actually reads is
the WALLS: the heavy strokes (≥0.9 pt on these sets; the plank hatch and the
furniture/dimension ink live at 0.48 pt). A room's floor polygon is its
wall-face rectangle — floors run wall to wall under all casework, no fixture
deductions.

Ported from a session script that drove room corrections on real plans,
WITH the fixes that session's punch list demanded:

  1a. A freestanding heavy figure (service counter, equipment outline drawn at
      wall weight) is DEMOTED: wall candidates form one big connected network —
      every wall meets other walls — while a counter's strokes connect only to
      each other. An isolated component never supplies a box edge. (One
      room lost ~200 SF to its counter's vertical leg before this.)
  1b. Two rooms sharing a wall each get THEIR OWN face. Merging parallel faces
      into one line is right for detection but wrong for edge assignment —
      both seeds resolved to the same merged line and the kitchen hatched
      straight over the wall. The merge keeps its constituent raw faces, and
      box() hands each side the nearest raw face on ITS side.

Pure geometry over a fetched segment payload — no HTTP, no state — so every
rule is unit-testable with synthetic vectors.
"""
from __future__ import annotations

TOL_FT = 0.35          # merge tolerance across a face's axis
MIN_W_PT = 0.9         # heavy-by-weight = wall candidate
LONG_THIN_FT = 12.0    # a THIN line this long is a wall face (plank hatch tops out ~5 ft)
MIN_WALL_FT = 1.5      # heavy candidates shorter than this are tag boxes (1.2-ft paired
                       # rectangles) — 2.5 also killed the short wall STUBS beside doors,
                       # and a room whose seed row falls in the door gap then never bounds
GAP_MIN_FT, GAP_MAX_FT = 0.9, 6.5   # door/opening gaps a wall run bridges
PAIR_THICK_FT = (0.20, 1.10)        # two parallel faces a wall-thickness apart
JOIN_FT = 0.6          # endpoint proximity that connects two faces into one network
RUN_MIN_FT = 0.75      # derive-base: an isolated wall-backed run shorter than this is a jamb face, not installed base
DEMOTE_MAX_RUN_FT = 40.0            # an isolated network longer than this is believed anyway


class Face:
    """One axis-aligned wall-face candidate: constant coordinate ``c`` across the
    face's axis, running ``lo``..``hi`` along it (all in normalized sheet units)."""
    __slots__ = ("c", "lo", "hi", "heavy")

    def __init__(self, c, lo, hi, heavy=True):
        self.c, self.lo, self.hi, self.heavy = c, lo, hi, heavy

    def __repr__(self):
        return f"Face({self.c:.4f}, {self.lo:.4f}..{self.hi:.4f}{'' if self.heavy else ', thin'})"


class MergedLine:
    """Detection-grade merged wall line + the raw faces it absorbed (fix 1b)."""
    __slots__ = ("c", "lo", "hi", "faces")

    def __init__(self, c, lo, hi, faces):
        self.c, self.lo, self.hi, self.faces = c, lo, hi, faces


SEG_CURVE = 1     # meta bits — mirror sheet_image / lib/oneclick.js
SEG_CLIP = 2
SEG_FILLONLY = 4


def classify(segs, widths, flags, fx, fy, *, min_w=MIN_W_PT,
             min_wall_ft=MIN_WALL_FT, long_thin_ft=LONG_THIN_FT):
    """Split a vectors payload into axis-aligned V/H face candidates.

    V faces: (c=x, lo..hi in y). H faces: (c=y, lo..hi in x). Heavy strokes are
    wall candidates by weight; long THIN strokes are candidates too (the
    exterior envelope is drawn thin on these sets) but must survive pairing.
    CURVE-flagged segments are kept when they are axis-aligned: some CAD sets draw
    wall faces as polyline "curves" (one north wall was invisible to
    a straight-segments-only read), and an axis-aligned chord of one is a wall
    face like any other. Clip/fill-only ink never is."""
    V, H, Vt, Ht = [], [], [], []
    for k in range(len(widths)):
        if flags[k] & (SEG_CLIP | SEG_FILLONLY):
            continue
        x0, y0, x1, y1 = segs[4 * k:4 * k + 4]
        dx, dy = abs(x1 - x0) * fx, abs(y1 - y0) * fy
        heavy = widths[k] >= min_w
        # thin candidates are collected down to CHAIN_MIN_FT — a storefront
        # system is drawn as ~3-ft panel segments broken at every mullion, and
        # a 12-ft length test on the pieces finds nothing (one room had no
        # east or north boundary at all). chain() below welds collinear pieces
        # across mullion-sized gaps; the LENGTH test then runs on the chains.
        if dx < 0.08 and dy >= (min_wall_ft if heavy else CHAIN_MIN_FT):
            (V if heavy else Vt).append(Face((x0 + x1) / 2, min(y0, y1), max(y0, y1), heavy))
        elif dy < 0.08 and dx >= (min_wall_ft if heavy else CHAIN_MIN_FT):
            (H if heavy else Ht).append(Face((y0 + y1) / 2, min(x0, x1), max(x0, x1), heavy))
    return V, H, Vt, Ht


CHAIN_MIN_FT = 1.0     # smallest thin piece worth chaining
CHAIN_GAP_FT = 0.35    # mullion-sized gap a chain crosses — BELOW the ~0.41 ft
                       # plank-course spacing, so a running-bond joint column
                       # can never weld itself into a fake wall
CHAIN_C_TOL_FT = 0.06  # collinearity tolerance across the chain's axis


def chain(thin, along_ft, across_ft, *, gap_ft=CHAIN_GAP_FT, c_tol_ft=CHAIN_C_TOL_FT,
          min_len_ft=LONG_THIN_FT):
    """Weld collinear thin pieces into runs, keep runs ≥ min_len_ft."""
    tol_c = c_tol_ft / across_ft
    gap = gap_ft / along_ft
    thin = sorted(thin, key=lambda f: (round(f.c / tol_c), f.lo))
    runs: list[Face] = []
    for f in thin:
        if runs and abs(runs[-1].c - f.c) <= tol_c and f.lo <= runs[-1].hi + gap:
            r = runs[-1]
            runs[-1] = Face((r.c + f.c) / 2, r.lo, max(r.hi, f.hi), False)
        else:
            runs.append(Face(f.c, f.lo, f.hi, False))
    return [r for r in runs if (r.hi - r.lo) * along_ft >= min_len_ft]


def paired(thin, along_ft, across_ft, thick=PAIR_THICK_FT, crowd_ft=1.6, crowd_max=4):
    """Keep a THIN line only when a parallel neighbour sits a wall-thickness away
    and overlaps its run (a leader line / dimension line has no partner), and it
    is not CROWDED (the plank hatch pairs with itself, courses ~0.41 ft apart —
    ~7 courses inside the crowd window, far past the cap). crowd_max admits a
    STOREFRONT system: glass line + two frame faces run 3-4 parallel lines a
    frame-width apart, and dropping them left a sales room with no east or
    north boundary at all (the box then clipped at the counter)."""
    out = []
    for f in thin:
        ok = False
        for g in thin:
            d = abs(g.c - f.c) * across_ft
            if not (thick[0] <= d <= thick[1]):
                continue
            ov = (min(f.hi, g.hi) - max(f.lo, g.lo)) * along_ft
            if ov >= 0.5 * min((f.hi - f.lo) * along_ft, (g.hi - g.lo) * along_ft) and ov > 0.5:
                ok = True
                break
        if not ok:
            continue
        crowd = sum(1 for g in thin
                    if abs(g.c - f.c) * across_ft <= crowd_ft
                    and (min(f.hi, g.hi) - max(f.lo, g.lo)) * along_ft > 0.5)
        if crowd <= crowd_max:
            out.append(f)
    return out


def demote_freestanding(V, H, fx, fy, *, join_ft=JOIN_FT, max_run_ft=DEMOTE_MAX_RUN_FT):
    """Fix 1a: drop heavy candidates whose connected network is an ISLAND.

    Walls form one interlocking network — every wall run meets others at
    junctions. A service counter / equipment outline drawn at wall weight
    connects only to itself. Faces are joined when an endpoint of one lies
    within ``join_ft`` of any point of the other (V-H corners and collinear
    continuations alike); components whose total run length stays under
    ``max_run_ft`` AND that are not the largest network are demoted."""
    faces = [("V", f) for f in V] + [("H", f) for f in H]
    n = len(faces)
    if n <= 1:
        return V, H, 0
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    def _pts(kind, f):
        if kind == "V":
            return ((f.c, f.lo), (f.c, f.hi))
        return ((f.lo, f.c), (f.hi, f.c))

    def _near(kind, f, x, y, jx, jy):
        if kind == "V":
            return abs(x - f.c) <= jx and f.lo - jy <= y <= f.hi + jy
        return abs(y - f.c) <= jy and f.lo - jx <= x <= f.hi + jx

    jx, jy = join_ft / fx, join_ft / fy
    for i in range(n):
        ki, fi = faces[i]
        for j in range(i + 1, n):
            kj, fj = faces[j]
            if any(_near(kj, fj, x, y, jx, jy) for x, y in _pts(ki, fi)) or \
               any(_near(ki, fi, x, y, jx, jy) for x, y in _pts(kj, fj)):
                union(i, j)

    runs: dict[int, float] = {}
    for i, (kind, f) in enumerate(faces):
        ft = (f.hi - f.lo) * (fy if kind == "V" else fx)
        runs[find(i)] = runs.get(find(i), 0.0) + ft
    if not runs:
        return V, H, 0
    biggest = max(runs, key=lambda r: runs[r])
    keepV, keepH, demoted = [], [], 0
    for i, (kind, f) in enumerate(faces):
        r = find(i)
        if r != biggest and runs[r] < max_run_ft:
            demoted += 1
            continue
        (keepV if kind == "V" else keepH).append(f)
    return keepV, keepH, demoted


def _clusters(faces, tol):
    """Group faces by ACTUAL Δc chains — never rounded buckets. Two faces of one
    wall 0.06 ft apart used to land in different round(c/tol) buckets, and the
    door-gap bridge then never saw them as one wall (an admin room: the
    west wall's two runs flank a 3-ft door at the seed row, and with the bridge
    blind the box sailed through to the next wall)."""
    out: list[list] = []
    for f in sorted(faces, key=lambda f: f.c):
        if out and f.c - out[-1][-1].c <= tol:
            out[-1].append(f)
        else:
            out.append([f])
    return out


def merge(faces, tol):
    """Detection merge with fix 1b: the merged line REMEMBERS its raw faces."""
    out: list[MergedLine] = []
    for cl in _clusters(faces, tol):
        c = sum(f.c for f in cl) / len(cl)
        run: MergedLine | None = None
        for f in sorted(cl, key=lambda f: f.lo):
            if run is not None and f.lo <= run.hi + tol:
                run = MergedLine(c, run.lo, max(run.hi, f.hi), run.faces + [f])
            else:
                if run is not None:
                    out.append(run)
                run = MergedLine(c, f.lo, f.hi, [f])
        if run is not None:
            out.append(run)
    return out


def bridge(lines, tol, gmin, gmax):
    """A wall run interrupted by a door/opening gap is still one wall."""
    add = []
    for cl in _clusters(lines, tol):
        runs = sorted(cl, key=lambda m: m.lo)
        for a, b in zip(runs, runs[1:]):
            if gmin <= b.lo - a.hi <= gmax:
                add.append(MergedLine((a.c + b.c) / 2, a.hi, b.lo, a.faces + b.faces))
    return lines + add


def _side_face(m: MergedLine, seed_c: float, along: float | None = None):
    """Choose the raw face toward the room, not an absorbed centreline.

    A merged run can contain nearby faces from other rooms. Prefer faces
    crossing the seed's row/column; a door-gap bridge falls back to its
    flanking faces. Among those on the room side, choose nearest the seed.
    """
    faces = m.faces
    if along is not None:
        local = [f for f in faces if f.lo <= along <= f.hi]
        if local:
            faces = local
    if seed_c < m.c:
        below = [f.c for f in faces if f.c <= m.c]
        return min(below) if below else m.c
    above = [f.c for f in faces if f.c >= m.c]
    return max(above) if above else m.c


BACKTRACK_FT = 1.5     # how far past the nearest candidate a wall-backed line
                       # may sit and still win it (shelf/casing lines hug walls)


def _pick(cands, all_lines, away_sign, across_ft, backtrack_ft=BACKTRACK_FT):
    """Of the candidate lines on one side (sorted nearest-first), prefer a
    WALL-BACKED one: a line with a partner face a wall-thickness beyond it,
    away from the seed. This is the estimator's own rule made mechanical —
    'when a drawn wall face and a flood edge disagree, the wall face wins'
    (the flood once took a shelf line 0.4833 over the true wall face
    0.4795). A shelf edge or casing line has no partner behind it; a wall does."""
    if not cands:
        return None
    nearest = cands[0]
    band = [m for m in cands if abs(m.c - nearest.c) * across_ft <= backtrack_ft]
    for m in band:
        if any(l2 is not m
               and 0.15 <= (l2.c - m.c) * away_sign * across_ft <= 1.2
               and min(m.hi, l2.hi) - max(m.lo, l2.lo) > 0
               for l2 in all_lines):
            return m
    return nearest


ROW_TOL_FT = 0.25      # how far a wall run may STOP SHORT of the seed's row and
                       # still bound it. A seed level with a DOORWAY sees the
                       # wall end at the jamb: a toilet room's east
                       # wall runs from 0.17 ft below the seed row, so an exact
                       # crossing test skipped it and the 45 SF room came back
                       # 51 ft wide, out through the neighbouring room. A jamb's worth of slack
                       # bounds it; a doorway's worth (bridge's 6.5 ft) would
                       # let a wall two rooms away claim the seed, and the sweep
                       # says so — the corpus peaks here and falls off past 1 ft.


def box(V, H, sx, sy, fx=1.0, fy=1.0, tolx=None, toly=None):
    """Enclosing wall faces around seed (sx, sy) → (left, top, right, bottom)
    in normalized units, each the seed-side RAW face — or None when any side is
    open (an unenclosed seed must refuse, never guess). Candidate choice prefers
    wall-backed lines over bare edges (see _pick).

    ``tolx``/``toly`` are the seed-row slack in NORMALIZED units; left unset
    they come from ROW_TOL_FT through the sheet's own feet-per-unit, so the
    slack means the same thing on a 1/8" sheet and a 1/4" one."""
    if tolx is None:
        tolx = ROW_TOL_FT / fx if fx else 0.001
    if toly is None:
        toly = ROW_TOL_FT / fy if fy else 0.001
    lc = sorted((m for m in V if m.c < sx and m.lo - toly <= sy <= m.hi + toly),
                key=lambda m: -m.c)
    rc = sorted((m for m in V if m.c > sx and m.lo - toly <= sy <= m.hi + toly),
                key=lambda m: m.c)
    tc = sorted((m for m in H if m.c < sy and m.lo - tolx <= sx <= m.hi + tolx),
                key=lambda m: -m.c)
    bc = sorted((m for m in H if m.c > sy and m.lo - tolx <= sx <= m.hi + tolx),
                key=lambda m: m.c)
    left = _pick(lc, V, -1, fx)
    right = _pick(rc, V, +1, fx)
    top = _pick(tc, H, -1, fy)
    bot = _pick(bc, H, +1, fy)
    if None in (left, right, top, bot):
        return None
    return (_side_face(left, sx, sy), _side_face(top, sy, sx),
            _side_face(right, sx, sy), _side_face(bot, sy, sx))


def boundary_retry_seeds(V, H, bounds, seed, fx, fy):
    """Source-derived sampling hints for a single stroke ending inside a box.

    This does not classify annotation, enlarge a room, or change the returned
    ring. A short unpaired divider may be real scope; only source review can
    select a different boundary. Keep at most two in-box changed-seed hints.
    """
    left, top, right, bottom = bounds
    sx, sy = seed
    hints=[]
    for side, lines, c, along, across_ft, along_ft, lo, hi, axis, away in (
        ('left',V,left,sy,fx,fy,top,bottom,1,-1),
        ('right',V,right,sy,fx,fy,top,bottom,1,1),
        ('top',H,top,sx,fy,fx,left,right,0,-1),
        ('bottom',H,bottom,sx,fy,fx,left,right,0,1)):
        if across_ft<=0 or along_ft<=0:continue
        slack=ROW_TOL_FT/along_ft
        matching=[m for m in lines if m.lo-slack<=along<=m.hi+slack
                  and any(abs(f.c-c)*across_ft<.08 for f in m.faces)]
        if not matching:continue
        m=min(matching,key=lambda m:abs(m.c-c))
        paired=any(other is not m and .15<=(other.c-c)*away*across_ft<=1.2
                   and other.lo-slack<=along<=other.hi+slack for other in lines)
        if paired:continue
        for endpoint,limit in ((m.lo,lo),(m.hi,hi)):
            if not lo<endpoint<hi or abs(endpoint-limit)<=slack:continue
            # Move beyond the source endpoint AND the tracer's row tolerance,
            # staying strictly inside the current candidate's other bounds.
            edge=endpoint+slack if limit==hi else endpoint-slack
            target=(edge+limit)/2
            point=[sx,sy];point[axis]=target
            if not left<point[0]<right or not top<point[1]<bottom:continue
            if any(h['seed_norm']==point for h in hints):continue
            hints.append({'side':side,'source_endpoint':endpoint,'seed_norm':point,
                          'reason':'Selected unpaired stroke ends inside the rectangle; inspect for annotation or an actual opening before a changed-seed retry.'})
            if len(hints)==2:return hints
    return hints


def wall_lines(payload_tiles, *, min_w=MIN_W_PT, network=True):
    """Tiled sheet-vectors payloads → merged, door-bridged wall lines.

    ``(mv, mh, fx, fy, meta)`` — the one pipeline behind every consumer (the
    box tracer and derive-base's wall hug both used to carry their own copy,
    and a fix to one silently missed the other). ``mv``/``mh`` are empty when
    the payload has no scale or no vectors; ``meta`` reports what happened.

    Three candidate sources, in the order they were built:
      1. HEAVY strokes (``classify``) — the original weight tier;
      2. long THIN runs with a parallel partner (``chain`` + ``paired``) —
         the storefront/exterior-envelope rescue;
      3. light ink the WALL NETWORK vouches for (``wall_network``) — the
         partitions some sets draw at hatch weight, which no weight test can reach.
    (3) is strictly ADDITIVE: it can supply a face the weight tier never had,
    never take one away, so a plan the weight tier already reads correctly
    reads the same. ``network=False`` reproduces the pre-network behaviour
    exactly (kept for the regression tests that pin it)."""
    V, H, Vt, Ht = [], [], [], []
    fx = fy = None
    truncated = 0
    tiles = list(payload_tiles)
    for d in tiles:
        if d.get("truncated"):
            truncated += 1
        pw, ph = d["page_pt"]
        f = d.get("ft_per_pt") or 0.0
        fx, fy = pw * f, ph * f
        v, h, vt, ht = classify(d["segs"], d["widths"], d["flags"], fx, fy, min_w=min_w)
        V += v; H += h; Vt += vt; Ht += ht
    meta = {"truncated_tiles": truncated, "network_v": 0, "network_h": 0}
    if not fx or not fy:
        return [], [], fx, fy, {**meta, "status": "no_scale"}
    if not (V or H):
        return [], [], fx, fy, {**meta, "status": "no_vectors"}
    V += paired(chain(Vt, fy, fx), fy, fx)
    H += paired(chain(Ht, fx, fy), fx, fy)
    if network:
        import wall_network
        nv, nh, _, _ = wall_network.light_wall_faces(tiles)
        meta["network_v"], meta["network_h"] = len(nv), len(nh)
        V += [Face(f.c, f.lo, f.hi, False) for f in nv]
        H += [Face(f.c, f.lo, f.hi, False) for f in nh]
    V, H, demoted = demote_freestanding(V, H, fx, fy)
    mv = bridge(merge(V, TOL_FT / fx), TOL_FT / fx, GAP_MIN_FT / fy, GAP_MAX_FT / fy)
    mh = bridge(merge(H, TOL_FT / fy), TOL_FT / fy, GAP_MIN_FT / fx, GAP_MAX_FT / fx)
    meta["demoted"] = demoted
    return mv, mh, fx, fy, meta


def trace_box(payload_tiles, seed_norm, *, min_w=MIN_W_PT, network=True):
    """Seed → wall-face rectangle from tiled sheet-vectors payloads.

    ``payload_tiles``: iterable of extract_sheet_vectors dicts (tiled fetch —
    one whole-sheet fetch truncates on dense sheets and a truncated fetch
    silently loses walls). Returns a dict the endpoint serializes."""
    mv, mh, fx, fy, meta = wall_lines(payload_tiles, min_w=min_w, network=network)
    if meta.get("status"):
        return {"status": meta["status"]}
    demoted = meta["demoted"]
    truncated = meta["truncated_tiles"]
    sx, sy = seed_norm
    b = box(mv, mh, sx, sy, fx, fy)
    if b is None:
        return {"status": "open", "demoted": demoted, "truncated_tiles": truncated,
                "v_lines": len(mv), "h_lines": len(mh)}
    left, top, right, bot = b
    verts = [[left, top], [right, top], [right, bot], [left, bot]]
    # How much of the box it just drew has a wall behind it. The box is built by
    # asking what crosses the seed's ROW and COLUMN, so it can be built out of two
    # real walls and two guesses and look no different in the payload. Measured on
    # the 167-room corpus, this is the one signal that separates a box that found
    # the room from a box that ran past it: 1.00 median on the rooms inside ±5%,
    # 0.68 on the ones that escaped. It rides along as EVIDENCE, not as a verdict —
    # the caller decides whether to flag, because anything the
    # agent is unsure of is flagged, not blocked.
    backed = ring_wall_runs(verts, mv, mh, fx, fy)
    frac = None
    if backed:
        seen = backed["kept_lf"] + backed["skipped_lf"]
        frac = round(backed["kept_lf"] / seen, 3) if seen else None
    return {"status": "ok", "verts_norm": verts, "demoted": demoted,
            "truncated_tiles": truncated, "v_lines": len(mv), "h_lines": len(mh),
            "wall_backed": frac,
            "boundary_retry_seeds": boundary_retry_seeds(mv,mh,b,seed_norm,fx,fy),
            "box_ft": [round((right - left) * fx, 2), round((bot - top) * fy, 2)]}


def _covered(lo, hi, lines) -> float:
    """How much of [lo, hi] the lines' spans cover together (their union, never counted twice)."""
    spans = sorted((max(lo, m.lo), min(hi, m.hi)) for m in lines if min(hi, m.hi) > max(lo, m.lo))
    total, end = 0.0, lo
    for a, b in spans:
        if b > end:
            total += b - max(a, end)
            end = b
    return total


def ring_wall_runs(ring, mv, mh, fx, fy, *, near_ft=0.7, overlap_frac=0.5):
    """Split a floor ring into WALL-BACKED runs — derive-base's wall-hugging.

    Base never rides an opening: an axis-aligned ring edge that lies along no
    detected wall line (a doorway crossing, an open passage, storefront the
    walls never reach) is dropped, and consecutive kept edges chain into runs.
    Diagonal and sub-foot jog edges are assumed walls — a jamb notch's short
    sides carry base, and dropping what we merely couldn't classify would
    silently short the bid. Returns {runs, kept_lf, skipped_lf}, or None when
    NO edge reads as wall-backed (a sheet that can't answer, not a room with
    no walls)."""
    n = len(ring)
    backed, kept, skipped = [], 0.0, 0.0
    for i in range(n):
        a, b = ring[i], ring[(i + 1) % n]
        dxft, dyft = abs(b[0] - a[0]) * fx, abs(b[1] - a[1]) * fy
        L = (dxft ** 2 + dyft ** 2) ** 0.5
        ok = True
        # The wall behind an edge is often detected in pieces (a door, a jamb, a window breaks it): the pieces along the
        # edge are added up, so a corridor wall read as 45 % + 41 % + 14 % backs the edge (retest 2026-11-21: Bunk #1
        # dropped its whole 23.5 LF corridor edge because no single piece covered half of it).
        if dxft < 0.5 and dyft >= 0.5:
            lo, hi = sorted((a[1], b[1]))
            x = (a[0] + b[0]) / 2
            ok = _covered(lo, hi, [m for m in mv if abs(m.c - x) * fx <= near_ft]) * fy >= overlap_frac * dyft
        elif dyft < 0.5 and dxft >= 0.5:
            lo, hi = sorted((a[0], b[0]))
            y = (a[1] + b[1]) / 2
            ok = _covered(lo, hi, [m for m in mh if abs(m.c - y) * fy <= near_ft]) * fx >= overlap_frac * dxft
        backed.append(ok)
        kept += L if ok else 0.0
        skipped += 0.0 if ok else L
    if not any(backed):
        return None
    start = next((i for i in range(n) if not backed[i - 1]), 0)
    runs, cur = [], None
    for k in range(n):
        i = (start + k) % n
        if backed[i]:
            if cur is None:
                cur = [list(ring[i])]
            cur.append(list(ring[(i + 1) % n]))
        else:
            if cur:
                runs.append(cur)
            cur = None
    if cur:
        runs.append(cur)
    # an isolated run shorter than RUN_MIN_FT, between two openings, is a jamb face or a mullion, not installed base (live
    # 2026-10-19: Office A801 left a 0.5 LF stub beside every door); a jamb return joined to its wall's run stays
    run_lf = lambda r: sum((((r[k + 1][0] - r[k][0]) * fx) ** 2 + ((r[k + 1][1] - r[k][1]) * fy) ** 2) ** 0.5  # noqa: E731
                           for k in range(len(r) - 1))
    long_runs = [r for r in runs if run_lf(r) >= RUN_MIN_FT]
    if long_runs and len(long_runs) < len(runs):
        stubs = sum(run_lf(r) for r in runs if run_lf(r) < RUN_MIN_FT)
        runs, kept, skipped = long_runs, kept - stubs, skipped + stubs
    return {"runs": runs, "kept_lf": kept, "skipped_lf": skipped}
