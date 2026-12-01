"""Walls read as a NETWORK, not as a pen weight.

`wall_boxes.py` finds walls by how heavily they are drawn: ≥0.9 pt is a wall,
everything lighter has to survive pairing and a 12-ft length test. Measured
against the estimator's committed rings on a three-plan corpus, that ceiling is real and it is low — heavy ink alone covers 62% of
the boundary the rooms actually sit on, and the shipped pipeline reaches 67%.
The other third is drawn light: storefront systems, masonry-banded exterior
walls, the partitions some sets draw at the same 0.48 pt as its floor hatch. A wall
the engine cannot see is a wall the box sails through, which is every one of
the big over-reaches in the eval (one room 1,689 SF against 831; another 1,354
against 136).

Weight cannot recover those, because on these sheets weight does not separate
them. What does is that a wall is part of a BUILDING: it is a member of one
interlocking skeleton, and the ink around it is not. Three properties, each
measured on the estimator's rings before it was written down here:

  1. Other walls TERMINATE on it. A partition dies into the wall it meets, so
     a wall face collects perpendicular endpoints (86% of the boundary faces
     carry two or more; 37% of the impostors between seed and wall do).
  2. Walls MEET, they do not CROSS. A wall passing straight THROUGH a line
     says that line is not a wall — it is a hatch course, a grid line, a
     dimension string, a leader running under the partition. Requiring zero
     crossings is what stops a floor-spanning plank course from collecting a
     junction from every partition it happens to run beneath (before this
     rule, one such course cut a consult room in half).
  3. A wall does not sit on a hatch LATTICE. A hatch course has same-axis
     neighbours on both sides at one repeating pitch; a wall beside a hatch
     field has them on one side, or at an offset that breaks the rhythm. This
     is the rhythm doctrine `lib/oneclick.js` already uses for pen-weight
     softening — the shipped crowd COUNT cannot tell a wall standing next to
     a masonry band from a course inside it, and threw away every banded
     exterior wall on one set.

Seeded from the heavy ink and iterated: walls admitted this round vouch for
the light ink that lands on them next round, so a light partition hanging off
a light partition off a heavy wall is reached in three steps and a raft of
furniture lines touching each other is reached in none.

Pure geometry over a fetched segment payload — no HTTP, no state — so every
rule is unit-testable with synthetic vectors, same contract as wall_boxes.

Measured on the eval corpus (`evals/archive/run_pear_geometry_eval.py`, engine
"boxes", the corrected polygons as truth): boundary recall 67% → 77% and mean
IoU 0.633 → 0.698, with the shipped candidate set untouched underneath — these
faces are ADDED, never substituted, so nothing the weight tier already got
right can be lost to them.
"""
from __future__ import annotations

from statistics import median

# Face collection — everything axis-aligned, at any weight. The gates below
# decide what is a wall; this stage only decides what is a LINE.
AXIS_TOL = 0.08        # ft of drift across the axis before a line is diagonal
MIN_PIECE_FT = 0.5     # a stroke shorter than this cannot even join a chain
MIN_FACE_FT = 2.0      # ...and a welded run shorter than this vouches for nothing

# Chaining: CAD breaks a wall face at every jamb, mullion and layer change, so
# a wall arrives as a dozen collinear pieces. They weld — but only WITHIN a pen
# class: a hairline hatch course collinear with a short heavy stub must not
# inherit the stub's weight and be promoted to wall (that bug alone put a wall
# line down the middle of every room).
CHAIN_GAP_FT = 0.35    # below the ~0.41 ft plank-course spacing, so a running-bond
                       # joint column can never weld itself into a fake wall
CHAIN_C_TOL_FT = 0.06  # collinearity tolerance across the chain's axis
WEIGHT_EPS = 0.005     # pt — same nominal pen, allowing for float noise

HEAVY_PT = 0.9         # the wall_boxes weight tier: these are the seeds

# Junctions and crossings
JOIN_FT = 0.4          # a perpendicular endpoint this close is landing ON the face
CROSS_MARGIN_FT = 0.5  # ...and one that continues this far past BOTH sides is
                       # crossing through it, not meeting it
MIN_JUNCTIONS = 1      # junctions needed to join the network
MAX_CROSSINGS = 0      # walls meet; they do not cross
ROUNDS = 4             # growth passes (measured: converges by 3 on this corpus)

# Hatch lattice
LATTICE_WIN_FT = 3.0     # how far to look for family members
LATTICE_MIN_SIDE = 2     # members needed on EACH side to be interior to a field
LATTICE_MAX_PITCH_FT = 1.5   # a rhythm coarser than this is rooms, not hatch
LATTICE_PITCH_TOL = 0.30     # regularity band around the median pitch
LATTICE_REGULAR = 0.7        # fraction of gaps that must sit inside the band
LATTICE_MIN_OVERLAP_FT = 0.5  # members must actually run alongside each other

SEG_CURVE = 1     # meta bits — mirror sheet_image / wall_boxes / lib/oneclick.js
SEG_CLIP = 2
SEG_FILLONLY = 4


class NetFace:
    """One axis-aligned line candidate with the pen weight kept.

    `wall_boxes.Face` throws the weight away once it has classified heavy vs
    thin; the network needs it after that point (heavy ink seeds, and chaining
    is per pen class), so this carries it through.
    """
    __slots__ = ("c", "lo", "hi", "w", "length", "parts")

    def __init__(self, c, lo, hi, w, length, parts=None):
        self.c, self.lo, self.hi, self.w, self.length = c, lo, hi, w, length
        # the raw pieces this run welded, kept because their ENDPOINTS are the
        # drafting evidence: a shell run drawn in two pieces meeting at a
        # partition is what tells you the partition is there, and welding it
        # into one contiguous run erases exactly that
        self.parts = parts if parts is not None else [(lo, hi)]

    def __repr__(self):
        return f"NetFace({self.c:.4f}, {self.lo:.4f}..{self.hi:.4f}, w={self.w}, {self.length:.1f}ft)"


def collect_faces(payload_tiles):
    """Tiled extract_sheet_vectors payloads → (V, H, fx, fy) in sheet units.

    V faces are vertical (constant x = c, running lo..hi in y); H faces are
    horizontal. Clip-only ink is invisible and never bounds anything; curve
    chords are kept for the same reason wall_boxes keeps them (some sets draw
    wall faces as polyline "curves", and an axis-aligned chord of one is a wall
    face like any other)."""
    V, H = [], []
    fx = fy = 0.0
    for d in payload_tiles:
        pw, ph = d["page_pt"]
        f = d.get("ft_per_pt") or 0.0
        fx, fy = pw * f, ph * f
        if not fx or not fy:
            continue
        segs, widths, flags = d["segs"], d["widths"], d["flags"]
        for k in range(len(widths)):
            if flags[k] & SEG_CLIP:
                continue
            x0, y0, x1, y1 = segs[4 * k:4 * k + 4]
            dx, dy = abs(x1 - x0) * fx, abs(y1 - y0) * fy
            if dx < AXIS_TOL and dy >= MIN_PIECE_FT:
                V.append(NetFace((x0 + x1) / 2, min(y0, y1), max(y0, y1), widths[k], dy))
            elif dy < AXIS_TOL and dx >= MIN_PIECE_FT:
                H.append(NetFace((y0 + y1) / 2, min(x0, x1), max(x0, x1), widths[k], dx))
    return V, H, fx, fy


def chain_faces(faces, along_ft, across_ft, *, gap_ft=CHAIN_GAP_FT,
                c_tol_ft=CHAIN_C_TOL_FT, min_len_ft=MIN_FACE_FT):
    """Weld collinear same-weight pieces into runs; keep runs ≥ min_len_ft."""
    tol_c = c_tol_ft / across_ft
    gap = gap_ft / along_ft
    out: list[NetFace] = []
    for f in sorted(faces, key=lambda f: (round(f.w, 2), round(f.c / tol_c), f.lo)):
        r = out[-1] if out else None
        if (r is not None and abs(r.w - f.w) < WEIGHT_EPS
                and abs(r.c - f.c) <= tol_c and f.lo <= r.hi + gap):
            r.hi = max(r.hi, f.hi)
            r.length = (r.hi - r.lo) * along_ft
            r.parts.append((f.lo, f.hi))
        else:
            out.append(NetFace(f.c, f.lo, f.hi, f.w, f.length, [(f.lo, f.hi)]))
    return [f for f in out if f.length >= min_len_ft]


def on_lattice(faces, across_ft, along_ft, *, win_ft=LATTICE_WIN_FT,
               min_side=LATTICE_MIN_SIDE, max_pitch_ft=LATTICE_MAX_PITCH_FT,
               pitch_tol=LATTICE_PITCH_TOL, regular=LATTICE_REGULAR):
    """id(face) → True when the face sits ON a regular-pitch parallel field.

    Members on both sides at one repeating pitch is what a hatch course looks
    like from the inside. The extremal course of a field has members on one
    side only and stays off the lattice — same extremal-row doctrine the JS
    hatch classifier uses, and the reason a wall drawn against a masonry band
    survives while the band's own courses do not."""
    fs = sorted(faces, key=lambda f: f.c)
    n = len(fs)
    out = {}
    for i, f in enumerate(fs):
        up, dn = [], []
        for j in range(i + 1, n):
            g = fs[j]
            d = (g.c - f.c) * across_ft
            if d > win_ft:
                break
            if d < 0.02:
                continue
            if (min(f.hi, g.hi) - max(f.lo, g.lo)) * along_ft > LATTICE_MIN_OVERLAP_FT:
                up.append(d)
        for j in range(i - 1, -1, -1):
            g = fs[j]
            d = (f.c - g.c) * across_ft
            if d > win_ft:
                break
            if d < 0.02:
                continue
            if (min(f.hi, g.hi) - max(f.lo, g.lo)) * along_ft > LATTICE_MIN_OVERLAP_FT:
                dn.append(d)
        if len(up) < min_side or len(dn) < min_side:
            out[id(f)] = False
            continue
        offs = sorted([-d for d in dn] + [0.0] + up)
        gaps = [b - a for a, b in zip(offs, offs[1:])]
        pitch = median(gaps)
        if pitch <= 0 or pitch > max_pitch_ft:
            out[id(f)] = False
            continue
        hits = sum(1 for g in gaps if abs(g - pitch) <= pitch_tol * pitch)
        out[id(f)] = hits / len(gaps) >= regular
    return out


def junctions_and_crossings(f, perp_walls, across_ft, along_ft, *,
                            join_ft=JOIN_FT, margin_ft=CROSS_MARGIN_FT):
    """(junctions, crossings) of confirmed perpendicular walls against `f`.

    A junction is a confirmed wall ENDING on this face — the building hanging
    off it. The direction matters and is not symmetric: what earns a face its
    place is being LANDED ON, not landing. A hatch course's own ends touch the
    shell it runs up to, so crediting either direction admits the whole field
    (measured: symmetric junctions drop the corpus from 0.729 to 0.583, and
    the plank hatch walks straight back in).

    A crossing is a wall continuing well past the face on both sides — an X no
    two walls draw, and the mark of a course, grid line or dimension string
    the partitions are merely drawn over."""
    j = x = 0
    for g in perp_walls:
        if not (f.lo - join_ft / along_ft <= g.c <= f.hi + join_ft / along_ft):
            continue
        # endpoints come from the RAW pieces: a shell run drawn in two pieces
        # meeting at a partition is the evidence for that partition, and the
        # welded run has no endpoint there any more
        lands = any(abs(lo - f.c) * across_ft <= join_ft
                    or abs(hi - f.c) * across_ft <= join_ft
                    for lo, hi in g.parts)
        through = (g.lo < f.c - margin_ft / across_ft
                   and g.hi > f.c + margin_ft / across_ft)
        if lands:
            j += 1
        elif through:
            x += 1
    return j, x


def grow_network(V, H, fx, fy, *, min_junctions=MIN_JUNCTIONS,
                 max_crossings=MAX_CROSSINGS, rounds=ROUNDS):
    """Heavy ink seeds the wall network; light ink that meets it joins.

    Takes CHAINED faces (see chain_faces) and returns the subset that reads as
    wall, V and H. Each round re-derives junctions against the walls confirmed
    so far, so admission propagates outward from the heavy skeleton and stops
    where the evidence stops."""
    lat_v = on_lattice(V, fx, fy)
    lat_h = on_lattice(H, fy, fx)
    in_v = {id(f) for f in V if f.w >= HEAVY_PT}
    in_h = {id(f) for f in H if f.w >= HEAVY_PT}
    for _ in range(max(0, rounds)):
        wall_v = [f for f in V if id(f) in in_v]
        wall_h = [f for f in H if id(f) in in_h]

        def joins(f, perp, across_ft, along_ft, lat):
            if lat[id(f)]:
                return False
            j, x = junctions_and_crossings(f, perp, across_ft, along_ft)
            return j >= min_junctions and x <= max_crossings

        add_v = {id(f) for f in V if id(f) not in in_v and joins(f, wall_h, fx, fy, lat_v)}
        add_h = {id(f) for f in H if id(f) not in in_h and joins(f, wall_v, fy, fx, lat_h)}
        if not add_v and not add_h:
            break
        in_v |= add_v
        in_h |= add_h
    return [f for f in V if id(f) in in_v], [f for f in H if id(f) in in_h]


def light_wall_faces(payload_tiles, **kw):
    """The faces the weight tier cannot see: LIGHT ink the network vouches for.

    Returns (V, H, fx, fy) as `NetFace`es — heavy ink is left out on purpose,
    because `wall_boxes.classify` already admits it and the caller adds these
    to that set rather than replacing it. Empty lists (not an error) when the
    payload carries no scale or no vectors."""
    V, H, fx, fy = collect_faces(payload_tiles)
    if not fx or not fy or not (V or H):
        return [], [], fx, fy
    cv = chain_faces(V, fy, fx)
    ch = chain_faces(H, fx, fy)
    kv, kh = grow_network(cv, ch, fx, fy, **kw)
    return ([f for f in kv if f.w < HEAVY_PT],
            [f for f in kh if f.w < HEAVY_PT], fx, fy)
