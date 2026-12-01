"""Conditions from the documents, not from template assemblies.

Design rule: when products are listed in the specifications and on finish
schedules and legends, those go in the conditions; no template assemblies.
Assemblies are built from what the job needs, not guessed from a template, and
when templates are wanted they come from the playbooks.

So a condition's build-up is assembled from what the PARSED DOCUMENTS say:

  * the finish-schedule row for the tag  -> the primary (finish / base / transition) row
  * products the documents tie to the tag (legend rows, detail callouts, the
    schedule's own supporting products)   -> supporting rows
  * spec PART 2 products / spec lines in the finish's CSI section
    ("Adhesive: ...", "Grout: ...", "Basis of Design: ...")  -> supporting rows

Every row carries a ``source`` (kind + written ref + the file/page/needles a
locator turns into a sheet region), so the canvas can click through to it and a
Decision can cite it.

What this module will NOT do is fill a gap from a template. When the job needs
something (a carpet tile needs an adhesive, a tile needs a setting material and a
grout) and no document names a product for it, the result is a NEED: a
placeholder row that says so (basis ``manual``, no quantity, so it prices TBD and
flags ``needs qty``) and a cited multiple-choice Decision whose options are the
estimator's matching PLAYBOOK row (when one exists), "name the product", and "not
needed / by others" (Q1). Where two documents name different products for one
thing, it is a conflict Decision with both cited (Q4). Where a spec lists a
basis of design plus "acceptable" alternates, the condition carries the basis of
design and LISTS the alternates, unpriced (Q2).

The only thing still read from ``assemblies/*.yaml`` is the LABOR line (Q3): the
assemblies are the labor-class / labor-rate reference, never a source of material.

Pure: no I/O. The caller hands in the model, the estimator's plays, the recipe's
labor rows and an optional ``locate(source) -> citation`` (``doc_locate.py``).
"""
from __future__ import annotations


import re
from typing import Any, Callable, Iterable, Optional

from .extract_merge import norm_tag

# ── vocabulary ───────────────────────────────────────────────────────────────

# The unit + basis of a condition's PRIMARY row. MIRRORS frontend lib/buildup.js
# FINISH_UOM (carpet by the yard, base and transitions by the linear foot).
FINISH_UOM = {
    "carpet": ("sy", "area_sf"),
    "base": ("lf", "perimeter_lf"),
    "transition": ("lf", "perimeter_lf"),
}
# Which role carries the specified product. MIRRORS lib/buildup.js primaryRole.
PRIMARY_ROLE = {"base": "base", "transition": "transition"}
# labor classes whose every quantity rides the wall (porcelain.yaml `wall` / `thin_brick`)
WALL_CLASSES = {"wall", "thin_brick"}
TILE_BASE_CLASSES = {"tile", "tile_field_cut"}

# Trade family of a flooring type — how a spec SECTION is matched to a condition.
_FAMILY = {
    "carpet": "carpet", "carpet_tile": "carpet",
    "lvt": "resilient", "vct": "resilient", "sheet_vinyl": "resilient", "rubber": "resilient",
    "base": "resilient",
    "ceramic": "tile", "porcelain": "tile", "stone": "tile", "terrazzo": "terrazzo",
    "hardwood": "wood",
}


def family_of(flooring_type: str, labor_class: str = "") -> str:
    if flooring_type == "base" and labor_class == "terrazzo_cove":
        return "terrazzo"
    if flooring_type == "base" and labor_class in TILE_BASE_CLASSES:
        return "tile"
    return _FAMILY.get(flooring_type or "", "")


def section_family(text: str) -> str:
    """CSI section -> trade family. Handles both MasterFormat 2004 (09 68 13) and the
    1995 five-digit numbers (09680) a lot of project manuals still use, plus the
    section title words when the number is missing."""
    t = (text or "").lower()
    digits = re.sub(r"[^0-9]", "", t.split("-")[0].split("§")[0])[:6]
    if digits.startswith("0968") or digits.startswith("09680") or digits.startswith("0969"):
        return "carpet"
    if digits.startswith("0965") or digits.startswith("09650"):
        return "resilient"
    if digits.startswith("093"):
        return "tile"
    if digits.startswith("0966") or "terrazzo" in t:
        return "terrazzo"
    if digits.startswith("0964"):
        return "wood"
    for words, fam in ((("carpet",), "carpet"), (("resilient", "vinyl", "rubber flooring"), "resilient"),
                       (("tiling", "tile"), "tile"), (("wood flooring",), "wood")):
        if any(w in t for w in words):
            return fam
    return ""


# Function classes for supporting items. The first five mirror engines/rfq.py
# _FUNCTIONS (imported lazily there — kept local here so this module stays pure and
# cheap to import in tests); cushion and weld rod are flooring-only additions.
_FUNCTIONS = (
    # floor protection (a standing rule of the company's playbook): protection
    # board / carpet mask. First, so a "... Surface Protection" name is never read as trim.
    ("protection", ("protexx", "ram board", "ramboard", "floor protection", "surface protection",
                    "carpet mask", "carpet film", "carpet protection", "protection board")),
    ("divider", ("divider strip", "terrazzo strip")),
    ("sealer", ("sealer", "impregnator", "penetrating seal")),
    ("membrane", ("membrane", "crack isolation", "uncoupling", "waterproofing", "mapelastic",
                  "aquadefense", "mapeguard", "kerdi", "ditra", "hydro ban", "redgard")),
    ("sealant", ("caulk", "keracaulk", "mapesil", "silicone sealant", "sealant")),
    ("grout", ("grout", "ultracolor", "keracolor", "kerapoxy")),
    ("mortar", ("mortar", "thinset", "thin-set", "thin set", "dry-set", "dryset", "setting material",
                "keraflex", "kerabond", "ultraflex", "granirapid", "keralastic")),
    ("weld_rod", ("weld rod", "welding rod", "heat weld", "heat-weld")),
    ("cushion", ("cushion", "carpet pad", "padding", " pad ")),
    ("prep", ("patching", "underlayment", "skim", "self-level", "self level", "leveler", "leveling",
              "levelling", "leveller", "planiprep", "planipatch", "novoplan", "ultraplan")),
    ("adhesive", ("adhesive", "cove cement", "ultrabond", "glue")),
    ("primer", ("primer",)),
    ("trim", ("schluter", "jolly", "reno-", "reno ", "schiene", "dilex", "vinpro", "quadec", "rondec",
              "edge strip", "edge trim", "reducer", "transition", "nosing", "tack strip", "tackless")),
)
_ROLE_FUNCTIONS = {"protection": "protection", "adhesive": "adhesive", "membrane": "membrane", "moisture_barrier": "membrane",
                   "self_leveler": "prep", "primer": "primer", "sealant": "sealant",
                   "transition": "trim", "trim": "trim", "weld_rod": "weld_rod", "prep": "prep"}


def function_of(name: str, role: str = "") -> str:
    blob = f" {(name or '').lower()} "
    for fn, words in _FUNCTIONS:
        if any(w in blob for w in words):
            return fn
    return _ROLE_FUNCTIONS.get((role or "").lower(), "")


# The build-up role a function lands on (the roles BuildupEditor offers).
_FN_ROLE = {"protection": "protection", "adhesive": "adhesive", "mortar": "sundry", "grout": "sundry", "primer": "primer",
            "divider": "trim", "terrazzo_system": "sundry", "membrane": "membrane", "sealer": "primer", "sealant": "sealant", "prep": "prep",
            "cushion": "prep", "weld_rod": "weld_rod", "trim": "trim"}
# How a function is bought, when a placeholder has to be minted for it (a unit is a
# purchasing convention, not a product; the quantity stays open — basis manual).
_FN_UNIT = {"protection": "roll", "adhesive": "gal", "mortar": "bag", "grout": "bag", "primer": "gal", "membrane": "gal",
            "divider": "lf", "terrazzo_system": "sf", "sealer": "gal", "sealant": "tube", "prep": "sf", "cushion": "sy", "weld_rod": "lf", "trim": "lf"}
_FN_LABEL = {"adhesive": "Adhesive", "mortar": "Setting material (mortar)", "grout": "Grout",
             "primer": "Primer", "cushion": "Carpet cushion", "weld_rod": "Heat-weld rod",
             "protection": "Floor protection",
             "install": "Install system (adhesive for glue-down, or cushion + tack for stretch-in)"}

# What a NEED is called in a Decision and on its placeholder. A membrane need only
# comes from a standing rule (shower / tub tile), so it reads as the waterproofing it
# is; a membrane a spec line names keeps _FN_LABEL's plain word.
_NEED_LABEL = {**_FN_LABEL, "divider": "Terrazzo divider strips", "terrazzo_system": "Terrazzo system selection", "membrane": "Waterproofing membrane"}

_PLACEHOLDER = re.compile(
    r"^\s*$|^\s*(tbd|n/?a|none|missing|unknown|—|-|by others|nic)\b|\bmissing\b|not specified|"
    r"not identified|\bas recommended\b|\brecommended by\b|\bacceptable to\b|\bprovided by\b|"
    r"\b(by|per) (the )?(flooring|carpet|tile|resilient|product|underlayment) manufacturer|"
    r"manufacturer'?s? (own|standard|recommended)|compatible with|approved by architect|\btbd\b|"
    r"\breferences?\b.*\b(drawings?|schedules?)\b|\brefer to\b|\bsee (the )?(finish )?(schedule|drawings?)\b|"
    r"\bper (the )?(finish )?schedule\b",
    re.I)


def is_placeholder(s: str) -> bool:
    return bool(_PLACEHOLDER.search(s or ""))


def split_manufacturers(s: str) -> list[str]:
    """'A / B / C' or 'A, B, or C' -> ['A', 'B', 'C'] (parentheticals dropped)."""
    s = re.sub(r"\([^)]*\)", "", s or "")
    parts = re.split(r"\s*/\s*|\s*;\s*|,\s*(?:or\s+|and\s+)?|\s+or\s+", s)
    return [p.strip(" .") for p in parts if p and p.strip(" .")]


# ── alternates (Q2) ──────────────────────────────────────────────────────────

_BOD = re.compile(r"basis[\s-]*of[\s-]*design\s*[:=\-–]?\s*['\"“]?([^;.)\"”']+)", re.I)
_BOD_MARK = re.compile(r"\(\s*basis[\s-]*of[\s-]*design\s*\)", re.I)
_ACCEPT = re.compile(r"(?:acceptable|approved|other)\s+(?:manufacturers?|products?)\s*(?:include)?\s*[:=]?\s*([^.]+)", re.I)
_OR_EQUAL = re.compile(r"\bor\s+(?:approved\s+)?(?:equal|equivalent)\b", re.I)


def parse_alternates(text: str, manufacturer: str = "") -> Optional[dict]:
    """Basis of design + acceptable alternates stated in one document line.

    Returns {basis, alternates:[...], or_equal} or None when the text lists none.
    The BASIS is what the condition carries; the ALTERNATES are listed on it, cited,
    and never priced (Q2)."""
    blob = f"{text or ''} {manufacturer or ''}".strip()
    if not blob:
        return None
    basis, alts = "", []
    m = _BOD.search(blob)
    if m:
        basis = m.group(1).strip(" .'\"")
    mfr_list = split_manufacturers(manufacturer) if manufacturer and ("/" in manufacturer or "," in manufacturer) else []
    if _BOD_MARK.search(manufacturer or ""):
        # 'Shaw Contract Group (Basis-of-Design) / Bolyu / J&J Invision / …'
        head = re.split(r"\s*/\s*", manufacturer)[0]
        basis = basis or re.sub(r"\([^)]*\)", "", head).strip()
    a = _ACCEPT.search(blob)
    if a:
        alts = split_manufacturers(a.group(1))
    elif len(mfr_list) >= 2:
        alts = mfr_list
    alts = [x for x in alts if x and x.lower() != basis.lower() and not is_placeholder(x)]
    or_equal = bool(_OR_EQUAL.search(blob))
    if or_equal and not basis:
        # 'Shaw 9050 or equivalent' — the named product IS the basis; "or equal" is the alternate
        src = manufacturer if _OR_EQUAL.search(manufacturer or "") else (text or "")
        head = _OR_EQUAL_TAIL.sub("", src).strip(" ,.")
        if head and not is_placeholder(head) and len(head) <= 60:
            basis = head
    if not (basis or alts or or_equal):
        return None
    return {"basis": basis, "alternates": alts, "or_equal": or_equal}


# ── tile spec (scope 03 §6, the cheap deterministic part) ────────────────────

_FRAC = re.compile(r"(\d+)\s*[- ]\s*(\d+)\s*/\s*(\d+)|(\d+)\s*/\s*(\d+)|(\d+(?:\.\d+)?)")


def _inches(tok: str) -> Optional[float]:
    """'17 11/16' -> 17.6875; '9/8' -> None (an impossible fraction is REFUSED, never
    read as 1 1/8 — scope 03 §6.2 rule 1); '24' -> 24.0."""
    tok = (tok or "").strip().replace("”", '"').replace("″", '"')
    m = _FRAC.fullmatch(tok.rstrip('"').strip())
    if not m:
        return None
    if m.group(1):
        num, den = int(m.group(2)), int(m.group(3))
        if den == 0 or num >= den:
            return None
        return int(m.group(1)) + num / den
    if m.group(4):
        num, den = int(m.group(4)), int(m.group(5))
        if den == 0 or num >= den:
            return None
        return num / den
    return float(m.group(6))


_SIZE = re.compile(r"(\d+(?:\.\d+)?(?:\s*[- ]\s*\d+\s*/\s*\d+)?|\d+\s*/\s*\d+)\s*(?:\"|in\b|inch)?\s*[x×X]\s*"
                   r"(\d+(?:\.\d+)?(?:\s*[- ]\s*\d+\s*/\s*\d+)?|\d+\s*/\s*\d+)\s*(\"|in\b|inch|cm|mm|m\b)?", re.I)
_MAX_BARE_SIDE_IN = 96
_THIRD_DIM = re.compile(r"\s*[x×X]\s*(\d+(?:\.\d+)?(?:\s*[- ]\s*\d+\s*/\s*\d+)?|\d+\s*/\s*\d+)\s*(\"|in\b|inch|cm|mm|m\b)?", re.I)
_PATTERNS = (("herringbone", "herringbone"), ("chevron", "chevron"), ("basketweave", "basketweave"),
             ("diagonal", "diagonal"), ("ashlar", "ashlar"), ("multi direction", "multi_direction"),
             ("multi-direction", "multi_direction"), ("monolithic", "monolithic"), ("quarter turn", "quarter_turn"),
             ("1/3 offset", "brick_33"), ("33% offset", "brick_33"), ("30% offset", "brick_33"),
             ("offset 30%", "brick_33"), ("offset 33%", "brick_33"), ("1/2 offset", "brick_50"),
             ("50% offset", "brick_50"), ("running bond", "brick_50"), ("brick", "brick_50"),
             ("vertical stack", "stack_vertical"), ("horizontal stack", "stack_horizontal"),
             ("stack", "stacked"), ("grid", "stacked"))
_JOINT = re.compile(r"(\d+\s*/\s*\d+|\d*\.\d+)\s*(?:\"|in(?:ch)?)?\s*(?:wide\s+)?(?:grout\s+)?joint", re.I)
_GROUT_COLOR = re.compile(r"grout\s*(?:color)?\s*[:=]\s*([^;·|.]+(?:\.\d+[^;·|.]*)?)", re.I)


def tile_spec(row: Any, extra_texts: Iterable[str] = ()) -> Optional[dict]:
    """Size / pattern / joint / grout color stated for a tile-ish tag. Every field is
    {value, status: stated|assumed, cite}. Returns None when nothing is stated.
    Seam for the full scope-03 tile_spec: thickness, mosaic sheets, LLM fields."""
    size_txt = f"{getattr(row, 'size', '') or ''} {getattr(row, 'product', '') or ''}"
    rem = f"{getattr(row, 'remarks', '') or ''} {getattr(row, 'description', '') or ''}"
    texts = [rem, *[t for t in extra_texts if t]]
    out: dict[str, Any] = {}
    ref = getattr(row, "source_sheet", "") or "finish schedule"
    m = _SIZE.search(size_txt)
    if m:
        a, b, unit, quote = _inches(m.group(1)), _inches(m.group(2)), (m.group(3) or "").lower(), m.group(0).strip()
        # "3/8 x 12 x 24": a first side under an inch followed by a third dimension is the thickness
        third = _THIRD_DIM.match(size_txt[m.end():]) if a and 0 < a < 1 else None
        if third:
            a, b, unit, quote = b, _inches(third.group(1)), (third.group(2) or "").lower(), (m.group(0) + third.group(0)).strip()
        if a and b and not unit and max(a, b) > _MAX_BARE_SIDE_IN:
            # 600x600 is millimetres and 24x48 inches: a bare side over 8 ft is not a tile in inches, so ask
            out["nominal"] = {"value": None, "status": "review", "cite": {"ref": ref, "quote": quote},
                              "note": f"{quote!r} has no unit (inches or millimetres?) — refused, not guessed"}
        elif a and b:
            scale = {"cm": 1 / 2.54, "mm": 1 / 25.4, "m": 39.37}.get(unit, 1.0)
            out["nominal"] = {"value": {"w_in": round(a * scale, 3), "h_in": round(b * scale, 3)},
                              "status": "stated", "cite": {"ref": ref, "quote": quote}}
        else:
            out["nominal"] = {"value": None, "status": "review",
                              "cite": {"ref": ref, "quote": quote},
                              "note": "size read but a dimension is not a valid fraction — refused, not guessed"}
    blob = " ".join(texts).lower()
    for word, pat in _PATTERNS:
        if word in blob:
            out["pattern"] = {"value": pat, "status": "stated", "cite": {"ref": ref, "quote": word}}
            break
    for t in texts:                      # one document at a time: a match never spans two
        j = _JOINT.search(t)
        if j and "joint_in" not in out:
            v = _inches(j.group(1))
            if v:
                out["joint_in"] = {"value": v, "status": "stated", "cite": {"ref": ref, "quote": j.group(0)}}
        g = _GROUT_COLOR.search(t)
        if g and "grout_color" not in out:
            out["grout_color"] = {"value": g.group(1).strip().rstrip("."), "status": "stated",
                                  "cite": {"ref": ref, "quote": g.group(0).strip()}}
    if not out:
        return None
    if "joint_in" not in out and "nominal" in out:
        out["joint_in"] = {"value": 0.125, "status": "assumed",
                           "note": "no joint width stated — grout figured at 1/8\" (GROUT_DEFAULTS)"}
    return out


# ── what a finish NEEDS (never what it is filled with) ───────────────────────

def needs_for(flooring_type: str, labor_class: str = "", substrate: str = "", text: str = "") -> list[str]:
    """The supporting FUNCTIONS a condition cannot be installed without. This is a
    checklist of questions, not a set of rows: a need the documents answer becomes
    a document row, a need they do not answer becomes a Decision. Deliberately
    short — protection, prep and trims are job calls, not needs (prep is never in
    the base bid; it goes as an alternate, labor only). An estimator's STANDING RULE
    (a play with a trigger — floor protection, shower waterproofing) adds its need on
    top of this list: see rule_needs."""
    ft, lc, t = flooring_type or "", labor_class or "", (text or "").lower()
    out: list[str] = []
    if ft == "base" and lc == "terrazzo_cove":
        out += ["sealer"]
    elif ft == "terrazzo":
        if lc == "precast":
            out += ["mortar", "grout"]
        elif lc in ("epoxy", "cementitious"):
            out += ["divider", "sealer"]
        else:
            out.append("terrazzo_system")
    elif ft in ("ceramic", "porcelain", "stone") or (ft == "base" and lc in TILE_BASE_CLASSES):
        out += ["mortar", "grout"]
    elif ft == "carpet_tile":
        out.append("adhesive")
    elif ft == "carpet":
        # the estimator's own pick of the install method wins over the documents' words
        # (e.g. CPT-01: 09680 says direct glue, the estimator carries stretch-in pending the GC)
        if lc == "glue_down":
            out.append("adhesive")
        elif lc == "stretch_in":
            out.append("cushion")
        elif re.search(r"glue|adhesive|direct", t):
            out.append("adhesive")
        elif re.search(r"stretch|cushion|\bpad\b|tack", t):
            out.append("cushion")
        else:
            out.append("install")
    elif ft == "lvt":
        if not re.search(r"click|floating|loose[\s-]?lay|interlock", t):
            out.append("adhesive")
    elif ft in ("vct", "rubber", "base"):
        out.append("adhesive")
    elif ft == "sheet_vinyl":
        out.append("adhesive")
        if lc in ("heat_weld", "flash_cove") or "weld" in t:
            out.append("weld_rod")
    elif ft == "hardwood":
        if re.search(r"glue", t) or lc == "glue_down":
            out.append("adhesive")
    return out


# The family a Decision is asked for: one question per (need, family) per project —
# "Grout for the tile" — not one per tag. Every tag that shares it rides relates_to.
_GROUP = {"ceramic": "tile", "porcelain": "tile", "stone": "tile", "terrazzo": "terrazzo",
          "carpet_tile": "carpet tile", "carpet": "broadloom carpet", "lvt": "LVT", "vct": "VCT",
          "sheet_vinyl": "sheet vinyl", "rubber": "rubber flooring", "base": "resilient base",
          "hardwood": "wood flooring", "transition": "transitions"}


def decision_group(flooring_type: str, labor_class: str = "", need: str = "") -> str:
    if flooring_type == "base" and labor_class == "terrazzo_cove":
        return "terrazzo"
    if need == "protection":
        # the standard is two lines per job — hard surfaces and carpet — so the question
        # is asked twice at most, not once per finish family
        return "carpet" if flooring_type in ("carpet", "carpet_tile") else "hard-surface floors"
    if flooring_type == "base" and labor_class in TILE_BASE_CLASSES:
        return "tile"
    return _GROUP.get(flooring_type or "", (flooring_type or "finish").replace("_", " "))


# ── standing rules: plays that carry a trigger ───────────────────────────────
#
# A play saved from a condition is keyed by its flooring type and answers the needs
# its rows serve. A STANDING-RULE play (playbook_seed.py) also carries a `trigger`:
# WHEN it applies (the need, the flooring types, the substrate, words in the
# condition's context, the install method). When the trigger matches, the play's
# need is raised on the condition even if the generic checklist (needs_for) does
# not list it (floor protection, shower waterproofing are company rules, not everyone's),
# and the play is option A of that need's Decision. Still pencil: nothing applies
# until the estimator Accepts it.

_GLUE_WORDS = re.compile(r"glue|adhesive|\bdirect\b|attached\s+(?:cushion|pad)|unitary|weld\s*lo[ck]", re.I)
_STRETCH_WORDS = re.compile(r"stretch|tack[\s-]*strip|tackless|smoothedge", re.I)


def explicit_stretch_in(labor_class: str, text: str) -> bool:
    """Stretch-in only when SOMEONE SAID so: the estimator picked it, or the documents
    say stretch / tack strip and nothing about glue. A missing method is never stretch-in
    (it stays the install Decision) — laborClasses once showed "" as stretch-in."""
    if labor_class == "stretch_in":
        return True
    if labor_class == "glue_down":
        return False
    t = text or ""
    return bool(_STRETCH_WORDS.search(t)) and not _GLUE_WORDS.search(t)


def _words_re(words) -> Optional[re.Pattern]:
    ws = [w for w in (words or []) if isinstance(w, str) and w.strip()]
    return re.compile(r"(?:%s)" % "|".join(ws), re.I) if ws else None


def trigger_matches(trigger: dict, *, need: str, flooring_type: str, labor_class: str = "",
                    substrate: str = "", context: str = "") -> bool:
    """Does a standing-rule play's trigger fire on this condition for this need?
    Keys (all optional except need): flooring_types, labor_classes (allow-list; "" =
    the type's default), labor_classes_not, substrates (prefixes), context_any /
    context_none (regex words against the condition's context), method."""
    t = trigger or {}
    if not t.get("need") or t.get("need") != need:
        return False
    if t.get("flooring_types") and flooring_type not in t["flooring_types"]:
        return False
    if "labor_classes" in t and (labor_class or "") not in (t.get("labor_classes") or []):
        return False
    if (labor_class or "") in (t.get("labor_classes_not") or []):
        return False
    subs = t.get("substrates") or []
    if subs and not any((substrate or "").strip().lower().startswith(str(x).lower()) for x in subs):
        return False
    any_re, none_re = _words_re(t.get("context_any")), _words_re(t.get("context_none"))
    if any_re is not None and not any_re.search(context or ""):
        return False
    if none_re is not None and none_re.search(context or ""):
        return False
    if t.get("method") == "stretch_in" and not explicit_stretch_in(labor_class, context):
        return False
    return True


def rule_plays(plays: Iterable[dict]) -> list[dict]:
    return [p for p in (plays or []) if isinstance(p.get("trigger"), dict) and p["trigger"].get("need")]


def rule_needs(plays: Iterable[dict], *, flooring_type: str, labor_class: str = "", substrate: str = "",
               context: str = "") -> list[str]:
    """The needs the estimator's standing rules raise on this condition, in play order."""
    out: list[str] = []
    for p in rule_plays(plays):
        need = p["trigger"]["need"]
        if need not in out and trigger_matches(p["trigger"], need=need, flooring_type=flooring_type,
                                               labor_class=labor_class, substrate=substrate, context=context):
            out.append(need)
    return out


def _need_satisfied(need: str, fn: str) -> bool:
    if need == "install":
        return fn in ("adhesive", "cushion")
    if need == "primer":
        return fn in ("primer", "sealer")
    return need == fn


# ── gathering the document items for one tag ─────────────────────────────────

_CSI = re.compile(r"^\s*(?:section\s*)?0?9[\s.]?\d{2,3}[\s.]?\d{0,2}\b|^\s*0[0-9][\s.]?\d{2}[\s.]?\d{2}\b", re.I)
_PARA = re.compile(r"(?:§\s*|\b)(\d\.\d+(?:\.[A-Z0-9]+)*)\b")


def _tags_of(s: str) -> set[str]:
    return {norm_tag(p) for p in re.split(r"[/,&]|\band\b", s or "") if norm_tag(p)}


def _tag_mentioned(tag_key: str, text: str) -> bool:
    if not tag_key or not text:
        return False
    for tok in re.findall(r"[A-Za-z]{1,6}[\s\-._]?\d{1,3}[A-Za-z]?", text):
        if norm_tag(tok) == tag_key:
            return True
    # a letters-only code (SDT, SC) has no digits to find: a line that starts with it is that code's (a legend row)
    lead = re.match(r"\s*([A-Za-z]{1,6})\b", text)
    return bool(lead and tag_key.isalpha() and norm_tag(lead.group(1)) == tag_key)


_ENTRY_SUPPORT = re.compile(r"^\s*([A-Za-z]{1,6}[\s\-._]?\d{1,3}[A-Za-z]?)\s+(?:GROUT|MORTAR|THIN-?SET|SETTING|ADHESIVES?|PRIMER|"
                            r"UNDERLAYMENT|MEMBRANE|WATERPROOFING|CRACK ISOLATION|CUSHION|PAD|SEALER|SEALANT|WELD ROD)\b", re.I)


def _other_code(tag_key: str, section: str, text: str) -> bool:
    """Is this spec line one finish code's own legend or schedule entry, for a code other than ``tag_key``? The free
    index writes them as section "A631 legend · RF-2" and text "RF-2 UNDERLAYMENT: …" (doc_conditions_api)."""
    m = re.search(r"\blegend\s*·\s*(.+)$", section or "", re.I)
    if m and norm_tag(m.group(1)) and norm_tag(m.group(1)) != tag_key:
        return True
    lead = _ENTRY_SUPPORT.match(text or "")
    return bool(lead and norm_tag(lead.group(1)) != tag_key)


def _clean_mfr(m: str) -> str:
    m = _OR_EQUAL_TAIL.sub("", (m or "").strip()).strip()
    return "" if is_placeholder(m) else m


_OR_EQUAL_TAIL = re.compile(r"[\s,]*\bor\s+(?:approved\s+)?(?:equal|equivalent)\b.*$", re.I)


def _item_name(mfr: str, name: str) -> str:
    mfr, name = (mfr or "").strip(), (name or "").strip()
    if mfr and name.lower().startswith(mfr.lower()):
        return name
    return " - ".join(x for x in (mfr, name) if x)


def _src_kind(source_sheet: str) -> str:
    s = source_sheet or ""
    if _CSI.search(s) or re.search(r"\bsection\b|\bspec", s, re.I):
        return "spec"
    return "legend"


def _labelled_product(text: str, fn: str) -> str:
    """'Grout: Bostik French Gray. Provide …' -> 'Bostik French Gray' (the product a
    spec LINE names for one function), '' when the line names none."""
    words = {"grout": "grout", "mortar": r"(?:mortar|thin-?set|setting materials?)", "adhesive": "adhesives?",
             "primer": "primer", "membrane": "membrane", "sealer": "sealer", "sealant": "sealant",
             "cushion": "(?:cushion|pad)", "weld_rod": "weld rod"}.get(fn)
    if not words:
        return ""
    m = re.search(rf"\b{words}\s*[:=]\s*([^.;\n]+)", text or "", re.I)
    if m:
        got = m.group(1).strip()
        bod = _BOD.search(got)
        return bod.group(1).strip() if bod else got
    b = _BOD.search(text or "")
    return b.group(1).strip() if b and function_of(text) == fn else ""


def _named_phrase(p: str) -> bool:
    """Does a phrase name a product (a brand word or a model number) rather than a
    performance requirement?"""
    if not p or is_placeholder(p):
        return False
    generic = {"standard", "cement", "portland", "latex", "modified", "unmodified", "sanded", "unsanded",
               "epoxy", "type", "per", "manufacturer", "approved", "architect", "equal", "the", "and", "or",
               "with", "for", "water", "resistant", "low", "voc", "high", "performance", "as", "recommended"}
    toks = re.findall(r"[A-Za-z][A-Za-z0-9&'+-]*|\d[\w-]*", p)
    if any(re.search(r"\d", t) and len(t) >= 3 for t in toks):
        return True
    caps = [t for t in toks if t[0].isupper() and t.lower() not in generic]
    return len(caps) >= 1 and not re.fullmatch(r"(?:ANSI|ASTM|TCNA|A\d+)", caps[0] if caps else "")


def gather(model: Any, tag: str, flooring_type: str, labor_class: str = "") -> dict:
    """Everything the documents say about one finish tag, in citation-ready form.

    Returns {schedule, items, alternates, notes}. ``items`` are supporting products
    with ``fn`` (their function), ``named`` (a product, not a performance sentence)
    and ``source`` (kind/ref/file/page/needles for the locator)."""
    key = norm_tag(tag)
    fam = family_of(flooring_type, labor_class)
    sched = next((r for r in (getattr(model, "finish_schedule", None) or []) if norm_tag(r.tag) == key), None)
    items: list[dict] = []
    alternates: list[dict] = []
    seen: set[tuple] = set()

    def add_alt(parsed: dict, source: dict, fn: str) -> None:
        if not parsed:
            return
        sig = (fn, parsed.get("basis", "").lower(), tuple(a.lower() for a in parsed.get("alternates", [])))
        if sig in seen:
            return
        seen.add(sig)
        alternates.append({"fn": fn, **parsed, "source": source})

    # 1. products the documents tie to this tag (or that live in this finish's spec section)
    for p in getattr(model, "products", None) or []:
        if getattr(p, "dismissed", False):
            continue
        role = (p.role or "").lower()
        name = (p.name or "").strip()
        ss = p.source_sheet or ""
        tagged = key in _tags_of(p.finish_tag or "")
        sect_fam = section_family(ss)
        in_section = bool(fam) and sect_fam == fam and not (p.finish_tag or "").strip()
        if not (tagged or in_section):
            continue
        fn = function_of(name, role)
        kind = _src_kind(ss)
        para = _PARA.search(ss)
        source = {"kind": "spec" if in_section else kind, "ref": ss or "documents",
                  "section": ss if (in_section or kind == "spec") else "",
                  "paragraph": para.group(1) if para else "", "text": _item_name(_clean_mfr(p.manufacturer), name),
                  "sheet_label": (ss.split()[0] if ss and kind != "spec" else ""),
                  "needles": [x for x in (name[:48], (p.manufacturer or "")[:40]) if x]}
        mfr_raw = p.manufacturer or ""
        alt = parse_alternates(name, mfr_raw)
        mfr = _clean_mfr(mfr_raw)
        if alt and alt.get("alternates") and not alt.get("basis"):
            mfr = ""                     # a LIST of acceptable makers is not one named product
        if alt and alt.get("basis"):
            mfr = alt["basis"]
        if role in ("finish", "") and fn in ("", "trim") and not tagged:
            # an untagged finish product in the section: a basis of design / acceptable list for the FINISH
            add_alt(alt or {}, source, "finish")
            items.append({"fn": "finish", "role": "finish", "item": _item_name(mfr, name) or name,
                          "manufacturer": mfr, "named": bool(mfr), "source": source, "tagged": False})
            continue
        if role in ("finish", "base") and tagged and fn in ("", "trim") and (role == PRIMARY_ROLE.get(flooring_type, "finish")):
            items.append({"fn": "finish", "role": role, "item": _item_name(mfr, name), "manufacturer": mfr,
                          "named": bool(mfr), "source": source, "tagged": True})
            continue
        if not fn or fn == "finish":
            continue
        if fn == "prep" and not tagged:
            continue                     # prep is an alternate, never a base-bid row — keep untagged prep out
        if fn == "trim" and not tagged:
            continue                     # transitions are their own conditions
        add_alt(alt or {}, source, fn)
        named = bool(mfr) or (_named_phrase(name) and not is_placeholder(mfr_raw) and not (alt and alt.get("alternates")))
        items.append({"fn": fn, "role": _FN_ROLE.get(fn, role or "sundry"), "item": _item_name(mfr, name),
                      "manufacturer": mfr, "named": named, "source": source, "tagged": tagged})

    # 2. spec lines: in this finish's section, or naming the tag
    for s in getattr(model, "spec_lines", None) or []:
        text = (s.text or "").strip()
        if not text or text.upper().startswith("MISSING"):
            continue
        sect = s.section or ""
        tagged = _tag_mentioned(key, sect) or _tag_mentioned(key, text)
        if not tagged and _other_code(key, sect, text):
            # Another code's own legend/schedule entry ("RF-2 UNDERLAYMENT: Armstrong …") belongs to that code only. It
            # used to ride every condition of the same family, so one underlayment row landed on every resilient
            # floor and the vinyl base too (audit #32, 2026-10-30).
            continue
        in_section = bool(fam) and section_family(sect) == fam
        if not (tagged or in_section):
            continue
        para = _PARA.search(f"{sect} {text}")
        source = {"kind": "spec" if (in_section or _CSI.search(sect)) else "legend", "ref": sect or "general notes",
                  "section": sect, "paragraph": para.group(1) if para else "", "text": text[:240],
                  "file": s.source_path or "", "page": s.page, "needles": [text[:60]]}
        alt = parse_alternates(text)
        # one spec line can speak for several functions ("Grout: X. Mortar: Y.")
        fns = [fn for fn, _ in _FUNCTIONS if fn in ("adhesive", "mortar", "grout", "primer", "membrane",
                                                    "sealer", "sealant", "cushion", "weld_rod")
               and _labelled_product(text, fn)]
        if not fns:
            fn = function_of(text)
            if fn in ("adhesive", "mortar", "grout", "primer", "membrane", "cushion", "weld_rod") and \
                    (s.requirement_type or "material") == "material":
                fns = [fn]
        for fn in fns:
            prod = _labelled_product(text, fn)
            add_alt(alt or {}, source, fn)
            items.append({"fn": fn, "role": _FN_ROLE.get(fn, "sundry"),
                          "item": prod if _named_phrase(prod) else f"{_FN_LABEL.get(fn, fn.title())} per {sect or 'spec'}",
                          "manufacturer": "", "named": _named_phrase(prod), "source": source,
                          "tagged": tagged, "requirement": text[:240]})
    return {"schedule": sched, "items": items, "alternates": alternates, "family": fam}


# ── building a condition ─────────────────────────────────────────────────────

def _uom(flooring_type: str, labor_class: str) -> tuple[str, str]:
    unit, basis = FINISH_UOM.get(flooring_type, ("sf", "area_sf"))
    if labor_class in WALL_CLASSES:
        basis = "wall_sf"
    return unit, basis


def _support_basis(flooring_type: str, labor_class: str) -> str:
    if labor_class in WALL_CLASSES:
        return "wall_sf"
    if flooring_type in ("base", "transition"):
        return "perimeter_lf"
    return "area_sf"


def _norm_name(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _same_product(a: str, b: str) -> bool:
    na, nb = _norm_name(a), _norm_name(b)
    return bool(na and nb) and (na in nb or nb in na)


def _schedule_source(row: Any) -> dict:
    return {"kind": "schedule", "ref": f"{row.source_sheet or 'finish schedule'} · {row.tag}",
            "sheet_label": (row.source_sheet or "").split(" ")[0], "file": row.source_file or "",
            "page": row.source_page, "text": " · ".join(x for x in (row.tag, row.manufacturer, row.product, row.color, row.size) if x),
            "needles": [x for x in (row.tag, (row.product or "")[:40], (row.color or "")[:30], (row.manufacturer or "")[:30]) if x]}


def _cite(source: dict, locate: Optional[Callable[[dict], dict]]) -> dict:
    """source -> the stored source (with the located region when the locator finds it)."""
    out = {k: v for k, v in source.items() if k not in ("needles",)}
    if locate:
        try:
            loc = locate(source) or {}
        except Exception:  # a locator failure must never cost the row
            loc = {}
        for k in ("sheet_id", "sheet_label", "bbox_norm", "highlights"):
            if loc.get(k):
                out[k] = loc[k]
    return out


def citation_of(source: dict) -> dict:
    """A stored row source -> a Decisions Citation payload (questions.clean_citation shape)."""
    ref = source.get("ref") or ""
    if source.get("paragraph") and source["paragraph"] not in ref:
        ref = f"{ref} §{source['paragraph']}"
    return {"sheet_id": source.get("sheet_id", ""), "sheet_label": source.get("sheet_label", ""),
            "bbox_norm": source.get("bbox_norm") or [], "highlights": source.get("highlights") or [],
            "text": (source.get("text") or "")[:240], "ref": ref or "documents"}


def _serving_row(play: dict, need: str) -> Optional[dict]:
    for r in play.get("buildup") or []:
        if (r.get("role") or "") in ("labor", "finish"):
            continue
        if _need_satisfied(need, function_of(r.get("item", ""), r.get("role", ""))):
            return r
    return None


def _play_rows_for(plays: list[dict], flooring_type: str, need: str, *, labor_class: str = "",
                   substrate: str = "", context: str = "") -> Optional[tuple[dict, dict, list[dict]]]:
    """The play offered for a need -> (play, the row that answers it, its companion rows).

    A standing-rule play whose trigger fires wins: it is the more specific statement
    ("Primer L on gypcrete" beats whatever primer an LVT play happens to carry), and
    it brings its companion rows (the Primer L labor line, the KERDI-BAND, the tack
    strip). Otherwise the estimator's most recent play for this flooring type that
    carries a row for the need — one row, no companions, as before. Rule plays never
    answer through the flooring-type path: a stretch-in play must not answer an
    unknown install method. Plays are the only templates."""
    newest = lambda p: p.get("created_at", "")  # noqa: E731
    for p in sorted(rule_plays(plays), key=newest, reverse=True):
        if not trigger_matches(p["trigger"], need=need, flooring_type=flooring_type, labor_class=labor_class,
                               substrate=substrate, context=context):
            continue
        r = _serving_row(p, need)
        if r is not None:
            return p, r, [x for x in (p.get("buildup") or []) if x is not r and (x.get("role") or "") != "finish"]
    cands = [p for p in (plays or []) if p.get("flooring_type") == flooring_type and not p.get("trigger")]
    for p in sorted(cands, key=newest, reverse=True):
        r = _serving_row(p, need)
        if r is not None:
            return p, r, []
    return None


def _row(key_fn: Callable[[], str], **kw) -> dict:
    """A build-up row: empty/None fields dropped, waste always present (the app never fills it)."""
    r = {k: v for k, v in kw.items() if v is not None and v != ""}
    r["waste_pct"] = kw.get("waste_pct") or 0.0
    r.setdefault("spec", "")
    return {"key": key_fn(), **r}


_PLAY_KEEP = ("item", "role", "unit", "basis", "coverage", "seam_factor", "surface_labor", "sundry", "product_key",
              "trowel", "coverage_min", "coverage_max", "grout", "sealant", "waste_pct", "roll_profile", "purchase_calculation")
_SURFACE_BASES = ("area_sf", "wall_sf")


def _play_fields(prow: dict, play: dict, sup_basis: str) -> dict:
    """A play row -> the fields it carries onto a condition, sourced to the playbook.
    A standing rule is written once for floors and walls alike, so its SURFACE basis
    follows the condition (Kerdi fabric on a shower WALL rides wall SF, on a shower
    floor its area); a linear or count basis is the rule's own."""
    f = {k: prow.get(k) for k in _PLAY_KEEP if prow.get(k) is not None}
    if play.get("trigger") and f.get("basis") in _SURFACE_BASES and sup_basis in _SURFACE_BASES:
        f["basis"] = sup_basis
        if f.get("purchase_calculation"):
            f["purchase_calculation"] = {**f["purchase_calculation"], "basis": sup_basis}
    f.update({"src": "play", "needs_product": False,
              "source": {"kind": "playbook", "ref": f"playbook: {play.get('name', '')}", "play_id": play.get("id", "")}})
    return f


def condition_context(model: Any, full_tag: str, sched: Any = None, labor_class: str = "") -> str:
    """The words that say WHERE and HOW a finish goes: the tag as the estimator wrote it
    (a twin's variant label: "WT2 — upgraded shower walls"), the schedule row's type,
    description, product, location and remarks, the install subgroup, and the names of
    the rooms the documents put this tag in. Standing-rule triggers read this."""
    key = norm_tag(str(full_tag or "").split(" — ")[0])
    bits = [full_tag or "", labor_class or ""]
    if sched is not None:
        bits += [getattr(sched, k, "") or "" for k in ("type", "description", "product", "location", "remarks")]
    rooms = []
    for r in getattr(model, "rooms", None) or []:
        tags = set(getattr(r, "finish_tags", None) or []) | set(getattr(r, "finish_floor", None) or []) \
            | set(getattr(r, "finish_wall", None) or []) | set(getattr(r, "finish_base", None) or [])
        if key and any(norm_tag(t) == key for t in tags) and (r.name or "").strip():
            rooms.append(r.name.strip())
    bits += sorted(set(rooms))[:40]
    return " · ".join(b for b in bits if b)


def build(model: Any, tag: str, flooring_type: str, *, labor_class: str = "", substrate: str = "",
          plays: Optional[list[dict]] = None, labor_rows: Optional[list[dict]] = None,
          locate: Optional[Callable[[dict], dict]] = None,
          mint_key: Optional[Callable[[], str]] = None, condition_id: str = "", documents_indexed: bool = False) -> dict:
    """The documents' build-up for one condition.

    Returns {rows, alternates, tile_spec, needs, conflicts, decisions, summary}:
      rows       build-up rows, each with src (document | labor | decision | play) and
                 source (the citation). A carried PLAY row is PENCIL (origin
                 reviewed:false) — a template is applied only by the estimator's Accept.
      decisions  Decisions-question payloads (questions.validate_raise shape) for the
                 needs no document answers and for documents that disagree.
    """
    import itertools
    counter = itertools.count(1)
    mint_key = mint_key or (lambda: f"bld-doc{next(counter):03d}")
    ft = flooring_type or "unknown"
    lc = labor_class or ""
    # a twin's tag is "<base> — <variant>" (lib/variants.js SEP): the documents know the
    # BASE finish, and one Decision serves the whole family
    full_tag = str(tag or "").strip()
    tag = full_tag.split(" — ")[0].strip()
    g = gather(model, tag, ft, lc)
    sched = g["schedule"]
    original_schedule_spec = " · ".join(x for x in (sched.color, sched.size, sched.remarks) if (x or "").strip()) if sched is not None else ""
    review_reasons = list(getattr(sched, "review_reasons", []) or [])
    unverified = {r.split(":", 1)[1] for r in review_reasons if r.startswith("unverified:")}
    if sched is not None and unverified:
        # Keep the extraction verbatim for source review. A document-built row
        # must not promote flagged text (or adjacent misaligned spec cells) into
        # an established material specification.
        sched = sched.model_copy(deep=True)
        for field in unverified | {"color", "size", "remarks"}:
            if field in {"manufacturer", "product", "description", "color", "size", "remarks"}:
                setattr(sched, field, "")
            elif field == "source_page":
                sched.source_page = None
    # where this finish goes, in words: the standing rules read it ("shower", "tub",
    # "rubber", "stretch-in"). The twin's variant label is the estimator's own words.
    context = condition_context(model, full_tag, sched, lc)
    r_needs = rule_needs(plays or [], flooring_type=ft, labor_class=lc, substrate=substrate, context=context)
    rows: list[dict] = []
    decisions: list[dict] = []
    conflicts: list[dict] = []
    ftxt = {"lvt": "LVT", "vct": "VCT"}.get(ft, ft.replace("_", " "))
    if ft == "base" and lc in TILE_BASE_CLASSES:
        ftxt = "tile base"
    elif lc in WALL_CLASSES:
        ftxt = f"{ftxt} (wall)"

    # labor: the rate-table reference, the ONE thing the assemblies still give
    for lr in labor_rows or []:
        rows.append(_row(mint_key, item=lr.get("item", ""), role="labor", unit=lr.get("unit", ""),
                         basis=lr.get("basis", "area_sf"), surface_labor=lr.get("surface_labor") or None,
                         src="labor", source={"kind": "labor", "ref": "labor rate table"}))

    # the primary row: the schedule's product, cited
    unit, basis = _uom(ft, lc)
    prole = PRIMARY_ROLE.get(ft, "finish")
    primary_src = None
    primary_item = tag
    if sched is not None:
        primary_src = _cite(_schedule_source(sched), locate)
        if unverified:
            primary_src.update(review_required=True, unverified_fields=sorted(unverified))
        item = _item_name(_clean_mfr(sched.manufacturer), sched.product) or (sched.description or tag)
        spec = " · ".join(x for x in (sched.color, sched.size, sched.remarks) if (x or "").strip())
        rows.append(_row(mint_key, item=item, role=prole, unit=unit, basis=basis, spec=spec,
                         src="document", source=primary_src))
        primary_item = item
        if unverified:
            title = f"{tag}: verify extracted finish details against the source"
            decisions.append({
                "title": title,
                "context": "The extraction flagged " + ", ".join(sorted(unverified)) +
                           ". Unverified fields and adjacent color/size/remarks are withheld from this build-up; the original schedule remains available for review.",
                "citations": [citation_of(primary_src)],
                "options": [{"label": "Review the source and correct the finish details before procurement", "citations": [citation_of(primary_src)]},
                            {"label": "Request clarification from the architect", "citations": []}],
                "recommended": "A", "carried": "A", "audience": "estimator",
                "relates_to": {"finish_tags": [tag], **({"conditions": [condition_id]} if condition_id else {})},
                "kind": "missing", "need": "finish_verification",
            })
    else:
        tagged_fin = next((i for i in g["items"] if i["fn"] == "finish" and i.get("tagged")), None)
        if tagged_fin:
            primary_src = _cite(tagged_fin["source"], locate)
            rows.append(_row(mint_key, item=tagged_fin["item"], role=prole, unit=unit, basis=basis,
                             src="document", source=primary_src))
        else:
            rows.append(_row(mint_key, item=tag, role=prole, unit=unit, basis=basis, src="document",
                             source={"kind": "none", "ref": "no schedule row or legend names this finish"}))

    # conflicts on the FINISH: schedule vs a tagged product / a spec basis of design
    fin_items = [i for i in g["items"] if i["fn"] == "finish" and i["named"]]
    if sched is not None and _clean_mfr(sched.manufacturer):
        smfr = _clean_mfr(sched.manufacturer)
        allowed = {a.lower() for alt in g["alternates"] if alt["fn"] == "finish" for a in alt.get("alternates", [])}
        for it in fin_items:
            omfr = it.get("manufacturer") or ""
            if not omfr or _same_product(smfr, omfr) or any(_same_product(smfr, a) for a in allowed):
                continue
            conflicts.append({"fn": "finish", "a": {"item": primary_item, "source": primary_src},
                              "b": {"item": it["item"], "mfr": omfr, "source": _cite(it["source"], locate)}})

    # supporting rows from the documents, one per function; disagreements become conflicts
    by_fn: dict[str, list[dict]] = {}
    for it in g["items"]:
        if it["fn"] in ("finish", "") or (it["fn"] == "prep" and not it.get("tagged")):
            continue
        if it["fn"] == "protection" and "protection" not in r_needs:
            continue                     # protection is a job call unless a standing rule asks for it
        by_fn.setdefault(it["fn"], []).append(it)
    sup_basis = _support_basis(ft, lc)
    covered: set[str] = set()
    grout_color = None
    ts = None
    if ft in ("ceramic", "porcelain", "stone", "carpet_tile", "lvt") or lc in TILE_BASE_CLASSES:
        ts = tile_spec(sched, [i.get("requirement", "") for i in g["items"]]) if sched is not None else None
        if ts and ts.get("grout_color"):
            grout_color = ts["grout_color"]["value"]
    for fn, its in by_fn.items():
        its = [i for i in its if not (fn == "trim" and _same_product(i["item"], primary_item))]
        if not its:
            continue
        named = [i for i in its if i["named"]]
        # tagged (legend/schedule) beats a section-wide spec line: it is the more specific document
        named.sort(key=lambda i: (not i.get("tagged"), i["source"].get("kind") != "legend"))
        pick = named[0] if named else its[0]
        for other in named[1:]:
            if not _same_product(pick["item"], other["item"]):
                conflicts.append({"fn": fn, "a": {"item": pick["item"], "source": _cite(pick["source"], locate)},
                                  "b": {"item": other["item"], "source": _cite(other["source"], locate)}})
        src = _cite(pick["source"], locate)
        spec = f"grout color: {grout_color} (schedule)" if (fn == "grout" and grout_color) else ""
        if pick["named"]:
            row_basis = "manual" if fn in ("trim", "sealant") else sup_basis
            rows.append(_row(mint_key, item=pick["item"], role=pick["role"], unit=_FN_UNIT.get(fn, ""),
                             basis=row_basis, sundry=fn not in ("trim",), spec=spec, src="document", source=src,
                             grout=_grout_geom(ts) if fn == "grout" else None))
            covered.add(fn)
        # else: the documents REQUIRE the function but name no product — the need below
        # carries a placeholder and raises the Decision for it (never silently blank)
    # needs: what the job needs that no document names a product for
    text = " ".join(x for x in ((sched.remarks if sched else ""), (sched.description if sched else ""),
                                (sched.product if sched else ""), lc) if x)
    needs = needs_for(ft, lc, substrate, text)
    # standing rules add their needs (floor protection, shower waterproofing …)
    needs += [n for n in r_needs if n not in needs and not (n == "cushion" and "install" in needs)]
    if "install" in needs:
        # the install method is not on the schedule — but a spec requiring a glue-down
        # adhesive (or a cushion) answers it
        if "adhesive" in by_fn:
            needs = ["adhesive" if n == "install" else n for n in needs]
        elif "cushion" in by_fn:
            needs = ["cushion" if n == "install" else n for n in needs]
    missing = [n for n in needs if not any(_need_satisfied(n, fn) for fn in covered)]
    sched_cite = citation_of(primary_src) if primary_src else None
    # nothing read yet: say so rather than claim the documents were searched
    read = bool(documents_indexed or getattr(model, "finish_schedule", None) or getattr(model, "spec_lines", None)
                or getattr(getattr(model, "parse_meta", None), "extract_model", ""))
    for need in missing:
        fn_for_row = "adhesive" if need == "install" else need
        required = [i for fn, its in by_fn.items() if _need_satisfied(need, fn) for i in its]
        req_cites = [citation_of(_cite(i["source"], locate)) for i in required[:2]]
        alts = [a for a in g["alternates"] if _need_satisfied(need, a["fn"])]
        label = _NEED_LABEL.get(need, need.title())
        title = f"{label} for the {decision_group(ft, lc, need)} — product selection unresolved"
        ctx_bits = []
        if required:
            ctx_bits.append(f"{required[0]['source'].get('ref') or 'The spec'} requires it"
                            + (f" (\"{required[0].get('requirement', required[0]['item'])[:110]}\")" if required[0].get("requirement") or required[0]['item'] else "")
                            + " but names no product.")
        else:
            ctx_bits.append(f"{tag} ({ftxt}) needs {label.lower()}; " + ("no product was identified in the evidence available to this condition. " + ("Review the sources before concluding it is unspecified." if read
                            else "Nothing on the condition names one yet: check the spec section and the finish legend, "
                                 "or answer below.")))   # no Plan Indexer prompt in a decision (owner 2026-11-21)
        if alts:
            names = ", ".join(sorted({x for a in alts for x in ([a['basis']] if a.get('basis') else []) + a.get('alternates', [])})[:8])
            ctx_bits.append(f"Acceptable per the spec: {names}.")
        cites = [c for c in [sched_cite, *req_cites] if c]
        if not cites:
            cites = [{"ref": f"{tag} — condition evidence incomplete; source review required" if read
                      else f"{tag} — no product named in what this condition carries; check the spec section"}]
        pr = _play_rows_for(plays or [], ft, need, labor_class=lc, substrate=substrate, context=context)
        options = []
        if pr:
            play, prow, companions = pr
            more = [c.get("item", "") for c in companions]
            if play.get("note"):
                ctx_bits.append(f"Your standing rule: {play['note']}")
            options.append({"label": f"Use your play \"{play.get('name', '')}\": {prow.get('item', '')}"
                                     + (f" + {', '.join(more)}" if more else ""),
                            "detail": "proposed as pencil on the placeholder row"
                                      + (f" (+{len(more)} row{'s' if len(more) != 1 else ''})" if more else "")
                                      + " — your Accept applies it",
                            "citations": []})
        options.append({"label": "Name the product on the condition (the row prices TBD until it is named)",
                        "detail": "placeholder row, quantity open",
                        "citations": req_cites[:1] or ([sched_cite] if sched_cite else [])})
        options.append({"label": "Not needed on this job / by others", "detail": "remove the placeholder", "citations": []})
        options.append({"label": "Ask the architect (RFI)", "detail": "carry the placeholder meanwhile", "citations": []})
        row = _row(mint_key, item=f"{label} — not named in reviewed condition evidence", role=_FN_ROLE.get(fn_for_row, "sundry"),
                   unit=_FN_UNIT.get(fn_for_row, ""), basis="manual", sundry=True, src="decision",
                   spec=(f"grout color: {grout_color} (schedule)" if need == "grout" and grout_color else ""),
                   needs_product=True, need=need,
                   source={"kind": "decision", "ref": title, "decision": title,
                           **({"required_by": required[0]["source"].get("ref")} if required else {})})
        extra: list[dict] = []
        if pr:
            # the play is a TEMPLATE: never ink on its own. It rides the placeholder as a
            # pending PATCH, so the estimate prices the placeholder (TBD) until the estimator Accepts it
            play, prow, companions = pr
            patch = _play_fields(prow, play, sup_basis)
            if need == "grout" and grout_color and not patch.get("spec"):
                patch["spec"] = f"grout color: {grout_color} (schedule)"
            patch.update({"src": "play", "needs_product": False,
                          "source": {"kind": "playbook", "ref": f"playbook: {play.get('name', '')}",
                                     "play_id": play.get("id", ""), "decision": title}})
            row["origin"] = {"method": "documents_v1", "actor": "spline:documents", "reviewed": False,
                             "op": "patch", "patch": patch, "decision": title}
            # a standing rule's other rows (Primer L labor, KERDI-BAND, tack strip) ride as
            # pending ADDs beside it — the same pencil, the same Accept
            for c in companions:
                add = _row(mint_key, **{k: v for k, v in _play_fields(c, play, sup_basis).items() if k != "waste_pct"},
                           waste_pct=c.get("waste_pct") or 0.0)
                add["source"] = {**add.get("source", {}), "decision": title}
                add["origin"] = {"method": "documents_v1", "actor": "spline:documents", "reviewed": False,
                                 "op": "add", "decision": title}
                extra.append(add)
        rows.append(row)
        rows.extend(extra)
        decisions.append({
            "title": title, "context": " ".join(ctx_bits), "citations": cites, "options": options[:4],
            "recommended": "A", "carried": "A", "audience": "estimator",
            "relates_to": {"finish_tags": [tag], **({"conditions": [condition_id]} if condition_id else {}),
                           "rows": [row["key"], *[x["key"] for x in extra]]},
            "kind": "missing", "need": need,
        })
    # a TRANSITION tag the schedule never lists (the estimator's own TRN-n) while the details
    # name profiles: which profile is this? Cited multiple choice, never a pick.
    if ft == "transition" and sched is None and not any(i["fn"] == "finish" and i.get("tagged") for i in g["items"]):
        cands = []
        for p in getattr(model, "products", None) or []:
            if (p.role or "").lower() == "transition" and not (p.finish_tag or "").strip() and (p.name or "").strip():
                src = _cite({"kind": _src_kind(p.source_sheet or ""), "ref": p.source_sheet or "details",
                             "sheet_label": (p.source_sheet or "").split(" ")[0], "text": _item_name(p.manufacturer, p.name),
                             "needles": [p.name[:48]]}, locate)
                cands.append((_item_name(_clean_mfr(p.manufacturer), p.name), src))
        if cands:
            title = f"{tag}: which transition profile? The details name {len(cands)}, none tied to this tag"
            opts = [{"label": "Name the profile on the condition (the row prices TBD until it is named)",
                     "detail": "placeholder row", "citations": []}]
            for name, src in cands[:4]:
                opts.append({"label": name[:120], "detail": src.get("ref", ""), "citations": [citation_of(src)]})
            decisions.append({"title": title, "context": f"{tag} is not on the finish schedule; the transition details "
                              f"name {len(cands)} profile(s). Which one this condition carries is the estimator's call.",
                              "citations": [citation_of(c[1]) for c in cands[:3]], "options": opts,
                              "recommended": "A", "carried": "A", "audience": "estimator",
                              "relates_to": {"finish_tags": [tag], **({"conditions": [condition_id]} if condition_id else {})},
                              "kind": "missing", "need": "transition"})
            prim = next((r for r in rows if r.get("role") == prole and (r.get("source") or {}).get("kind") == "none"), None)
            if prim is not None:
                prim.update({"src": "decision", "needs_product": True, "need": "transition",
                             "item": f"{tag} — profile not tied to this tag in the documents",
                             "source": {"kind": "decision", "ref": title, "decision": title}})
    # a waterproofing LABOR line only rides a membrane the condition carries
    if not any(function_of(r.get("item", ""), r.get("role", "")) == "membrane" for r in rows if r.get("src") != "labor"):
        rows = [r for r in rows if not (r.get("src") == "labor" and "waterproof" in (r.get("item") or "").lower())]
    # conflicts -> Decisions with both documents cited (Q4) — one per (function, other product)
    uniq, seen_c = [], set()
    for c in conflicts:
        sig = (c["fn"], _norm_name(c["b"].get("mfr") or c["b"]["item"]))
        if sig not in seen_c:
            seen_c.add(sig)
            uniq.append(c)
    conflicts = uniq
    for c in conflicts:
        a, b = c["a"], c["b"]
        what = "finish" if c["fn"] == "finish" else _FN_LABEL.get(c["fn"], c["fn"]).lower()
        ca, cb = citation_of(a["source"] or {}), citation_of(b["source"] or {})
        decisions.append({
            "title": f"{tag}: {what} — {a['source'].get('kind', 'document') if a['source'] else 'document'} says "
                     f"{a['item'][:50]}, {b['source'].get('kind', 'document')} says {b['item'][:50]}",
            "context": f"Two documents name different {what} products for {tag}. The condition carries the more "
                       f"specific document ({ca['ref']}) until you decide.",
            "citations": [ca, cb],
            "options": [
                {"label": f"Carry {a['item'][:80]}", "detail": ca["ref"], "citations": [ca]},
                {"label": f"Carry {b['item'][:80]}", "detail": cb["ref"], "citations": [cb]},
                {"label": "Ask the architect which governs (RFI)", "citations": []},
            ],
            "recommended": "A", "carried": "A", "audience": "estimator",
            "relates_to": {"finish_tags": [tag], **({"conditions": [condition_id]} if condition_id else {})},
            "kind": "conflict",
        })
    # alternates are listed only for what this condition carries (its finish, its rows, its needs)
    carried_fns = {"finish"} | covered | set(needs)
    alternates = [{"fn": a["fn"], "basis": a.get("basis", ""), "alternates": a.get("alternates", []),
                   "or_equal": a.get("or_equal", False), "source": _cite(a["source"], locate)}
                  for a in g["alternates"] if any(_need_satisfied(n, a["fn"]) for n in carried_fns)]
    doc_rows = [r for r in rows if r.get("src") == "document"]
    return {
        "rows": rows, "alternates": alternates, "tile_spec": ts, "needs": needs, "missing": missing,
        **({"withheld_schedule_spec": original_schedule_spec} if unverified and original_schedule_spec else {}),
        "conflicts": len(conflicts), "decisions": decisions,
        "summary": {"document_rows": len(doc_rows), "labor_rows": sum(1 for r in rows if r.get("src") == "labor"),
                    "placeholders": sum(1 for r in rows if r.get("src") == "decision"),
                    "play_pencils": sum(1 for r in rows if (r.get("origin") or {}).get("reviewed") is False),
                    "decisions": len(decisions), "alternates": len(alternates)},
    }


def _grout_geom(ts: Optional[dict]) -> Optional[dict]:
    """Seed the grout calculator from the stated tile size + joint (the row re-derives
    coverage from it on the canvas); None when the documents state no size."""
    if not ts or not (ts.get("nominal") or {}).get("value"):
        return None
    v = ts["nominal"]["value"]
    g = {"tile_l_in": max(v["w_in"], v["h_in"]), "tile_w_in": min(v["w_in"], v["h_in"])}
    if (ts.get("joint_in") or {}).get("value"):
        g["joint_in"] = ts["joint_in"]["value"]
    return g


# ── rebuild an EXISTING condition: a pencil plan, never a rewrite ─────────────

_MACHINE = {"recipe", "substrate", "schedule", "document", "decision", "labor"}


def _final(f: dict) -> dict:
    """A freshly built row as it stands once its own pending patch (a carried play) is accepted."""
    o = f.get("origin") or {}
    base = {k: v for k, v in f.items() if k != "origin"}
    if o.get("reviewed") is False and o.get("op") == "patch":
        base.update(o.get("patch") or {})
    return base


def _name_head(item: str) -> str:
    """'Mapei Primer L (5-gal pail) — gypcrete primer, 1:3' -> 'mapei primer l' (the
    product, without its package and notes)."""
    return _norm_name(re.split(r"\s+[—(]|\s+-\s|,", item or "")[0])


def _same_play_product(row: dict, play_row: dict) -> bool:
    """Does an existing row already carry the product a play row names? Same product
    key, one name inside the other, or one's product head inside the other's name
    ('Primer L (5-gal pail)' and 'Mapei Primer L … 1:3' are one product)."""
    pk_a, pk_b = row.get("product_key") or "", play_row.get("product_key") or ""
    if pk_a and pk_b:
        return pk_a == pk_b
    a, b = row.get("item", ""), play_row.get("item", "")
    if _same_product(a, b):
        return True
    ha, hb = _name_head(a), _name_head(b)
    return (len(hb) >= 6 and hb in _norm_name(a)) or (len(ha) >= 6 and ha in _norm_name(b))


def rebuild_plan(cond: dict, built: dict) -> dict:
    """Diff a condition's current build-up against the documents' build-up and return
    the changes as PENCIL ops — nothing is applied here:

      patch   a TEMPLATE row (src recipe/substrate) that serves a function the documents
              answer becomes the documents' product (or, when they name none, the cited
              placeholder / the estimator's play); the primary row takes the schedule's
              name and its citation. A patch, never add+remove, so the estimate never
              carries two adhesives while the pencil waits.
      add     a documents row (or placeholder) for a function nothing on the condition serves
      remove  untouched TEMPLATE material rows no document or need backs — the rows
              added lazily from a template (prep/skim, protection, a primer with no gypcrete…)

    Rows the estimator typed, edited or accepted from someone else (src manual / edited /
    agent / quote / play / …), rows with a waste or spec the estimator set, labor rows and rows
    already carrying a pending proposal are never touched."""
    rows = list(cond.get("buildup") or [])
    ft = cond.get("flooring_type") or ""
    prole = PRIMARY_ROLE.get(ft, "finish")
    fresh = [r for r in built.get("rows", []) if r.get("src") != "labor"]
    fresh_primary = next((r for r in fresh if r.get("role") == prole and r.get("src") in ("document", "decision")), None)
    pending = {r.get("key") for r in rows if (r.get("origin") or {}).get("reviewed") is False}
    any_primary = next((r for r in rows if r.get("role") == prole), None)
    # a primary already under review (someone's pending proposal) is left to that review,
    # and a placeholder never replaces a primary that names a product
    cur_primary = any_primary if (any_primary is not None and any_primary.get("key") not in pending
                                  and fresh_primary is not None and fresh_primary.get("src") == "document") else None
    add, patch, remove = [], [], []
    claimed: set = set()

    def fn_of(r):
        return function_of(r.get("item", ""), r.get("role", ""))

    def template(r):
        return (r.get("src") or "") in ("recipe", "substrate")

    def untouched(r):
        return not r.get("waste_pct") and not (r.get("spec") or "").strip()

    if fresh_primary and cur_primary:
        claimed.add(cur_primary.get("key"))
        fields = {}
        if (cur_primary.get("src") or "") in _MACHINE | {""} and not _same_product(cur_primary.get("item", ""), fresh_primary.get("item", "")):
            fields["item"] = fresh_primary["item"]
        if not (cur_primary.get("spec") or "").strip() and fresh_primary.get("spec"):
            fields["spec"] = fresh_primary["spec"]
        if ((cur_primary.get("src") or "") == "document"
                and built.get("withheld_schedule_spec")
                and cur_primary.get("spec") == built["withheld_schedule_spec"]):
            fields["spec"] = ""  # Reviewable removal of the exact flagged machine text.
        if cur_primary.get("source") != fresh_primary.get("source"):
            fields["source"] = fresh_primary.get("source")
            if (cur_primary.get("src") or "") in _MACHINE | {""}:
                fields["src"] = "document"
        if fields:
            patch.append({"key": cur_primary["key"], "fields": fields})
    elif fresh_primary and any_primary is None:
        add.append(_final(fresh_primary))

    support = [r for r in rows if r.get("role") not in ("labor", prole)]
    for f in fresh:
        if f is fresh_primary:
            continue
        final = _final(f)
        if (f.get("role") or "") == "labor":
            # a standing rule's own labor line (Primer L application, protection install):
            # it answers to labor rows only, by name — never claims a material row
            if not any(r.get("role") == "labor" and _same_product(r.get("item", ""), final.get("item", ""))
                       for r in rows):
                add.append(dict(final))
            continue
        need = f.get("need")
        fnf = fn_of(f)
        serves = (lambda r, need=need: _need_satisfied(need, fn_of(r))) if need else (lambda r, fnf=fnf: fn_of(r) == fnf and bool(fnf))
        cands = [r for r in support if r.get("key") not in claimed and serves(r)]
        busy = [r for r in cands if r.get("key") in pending]
        if busy:
            claimed.add(busy[0]["key"])     # already under review for this function — let that finish first
            continue
        owned = [r for r in cands if not template(r)]
        tmpl = [r for r in cands if template(r)]
        if owned:
            claimed.add(owned[0]["key"])    # the estimator's row answers it — leave it, whatever it names
            continue
        if tmpl:
            t = tmpl[0]
            claimed.add(t["key"])
            if final.get("src") == "play" and _same_play_product(t, final):
                continue                    # it already carries the play's product — nothing to propose
            if f.get("src") == "document" and _same_product(t.get("item", ""), final.get("item", "")):
                fields = {"src": "document", "source": final.get("source")}
            else:
                fields = {k: v for k, v in final.items() if k not in ("key", "waste_pct")}
                if "needs_product" not in fields:
                    fields["needs_product"] = False
                for k in ("coverage", "product_key", "trowel", "grout", "sealant", "coverage_min", "coverage_max",
                          "seam_factor", "surface_labor", "manual_qty"):
                    if k in t and k not in fields:
                        fields[k] = None     # the template's numbers do not survive its product
            patch.append({"key": t["key"], "fields": fields})
            continue
        add.append(dict(final))
    for r in support:
        if r.get("key") in claimed or r.get("key") in pending or not template(r) or not untouched(r):
            continue
        remove.append(r["key"])
    return {"add": add, "patch": patch, "remove": remove}


def apply_plan_as_pencil(cond: dict, plan: dict, *, now: str = "", actor: str = "spline:documents") -> dict:
    """Write a rebuild plan onto a condition dict as PENCIL (the propose-condition-edit
    shape BuildupEditor's Accept/Reject already understands). Returns the new dict."""
    origin = {"method": "documents_v1", "actor": actor, "reviewed": False, **({"proposed_ts": now} if now else {})}
    rows = [dict(r) for r in (cond.get("buildup") or [])]
    by_key = {r.get("key"): r for r in rows}
    for p in plan.get("patch", []):
        r = by_key.get(p["key"])
        if r is not None and (r.get("origin") or {}).get("reviewed") is not False:
            r["origin"] = {**origin, "op": "patch", "patch": dict(p["fields"])}
    for k in plan.get("remove", []):
        r = by_key.get(k)
        if r is not None and (r.get("origin") or {}).get("reviewed") is not False:
            r["origin"] = {**origin, "op": "remove"}
    for a in plan.get("add", []):
        rows.append({**a, "origin": {**origin, **(a.get("origin") or {}), "op": "add", "reviewed": False}})
    return {**cond, "buildup": rows}
