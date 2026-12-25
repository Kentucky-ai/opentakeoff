"""Train the open-source sheet type & discipline classifier (Issue #630).

Produces a compact, zero-dependency linear/logistic model (hashed 1/2/3-gram
features over title-block sheet number, title, page text/OCR, and optional
thumbnail stats) saved to:
  - backend/sheet_classifier_weights.json
  - frontend/src/lib/sheetClassifierWeights.json

Training data is 100% synthetic/fictional construction-plan text generated from
publicly documented AEC drafting conventions (US National CAD Standard / UDS,
CSI MasterFormat terms) with strict project-level train/test splits so
evaluation measures generalization to unseen projects and non-standard
numbering schemes.

Usage:
    python scripts/train_sheet_classifier.py
"""
from __future__ import annotations

import json
import math
import random
import re
import zlib
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
BACKEND_WEIGHTS = ROOT / "backend" / "sheet_classifier_weights.json"
FRONTEND_WEIGHTS = ROOT / "frontend" / "src" / "lib" / "sheetClassifierWeights.json"

DIM = 2048
TYPE_THRESHOLD = 0.40
DISC_THRESHOLD = 0.42

SHEET_TYPES = [
    "floor_plan",
    "finish_plan",
    "reflected_ceiling_plan",
    "roof_plan",
    "exterior_elevation",
    "interior_elevation",
    "section",
    "detail_sheet",
    "schedule_sheet",
    "site_civil_plan",
]

DISCIPLINES = [
    "architectural",
    "structural",
    "mechanical",
    "electrical",
    "plumbing",
    "fire_protection",
    "civil",
]

WORD_RE = re.compile(r"[a-z0-9]{2,24}")
NO_RE = re.compile(r"^\s*(?:\d{1,4}[-. ])?([A-Z]{1,3})[-. ]?(\d)?")


def hash_token(tok: str) -> int:
    return zlib.crc32(tok.encode("utf-8")) & (DIM - 1)


def extract_features(
    sheet_no: str = "",
    title: str = "",
    text: str = "",
    thumbnail: dict | None = None,
) -> np.ndarray:
    """Shared feature extractor (must match frontend/src/lib/sheetClassifier.js)."""
    x_no = np.zeros(DIM, dtype=np.float32)
    x_title = np.zeros(DIM, dtype=np.float32)
    x_body = np.zeros(DIM, dtype=np.float32)

    def add(buf: np.ndarray, tok: str, weight: float = 1.0) -> None:
        buf[hash_token(tok)] += weight

    no = re.sub(r"\s+", "", str(sheet_no or "")[:128].upper())
    if no:
        m = NO_RE.match(no)
        if m:
            letters, digit = m.group(1), m.group(2)
            add(x_no, f"no_p:{letters}", 1.8)
            add(x_no, f"no_1:{letters[0]}", 1.4)
            if digit is not None:
                add(x_no, f"no_d:{digit}", 1.1)
                add(x_no, f"no_pd:{letters[0]}{digit}", 1.2)
            add(x_no, "no:has_prefix", 0.5)
        else:
            add(x_no, "no:bare", 0.8)
        for i in range(max(0, len(no) - 1)):
            add(x_no, f"no_bg:{no[i:i+2]}", 0.6)

    t_words = WORD_RE.findall(str(title or "")[:512].lower())
    for w in t_words:
        add(x_title, f"t:{w}", 1.0)
    for a, b in zip(t_words, t_words[1:]):
        add(x_title, f"t2:{a}_{b}", 1.3)
    for a, b, c in zip(t_words, t_words[1:], t_words[2:]):
        add(x_title, f"t3:{a}_{b}_{c}", 1.4)

    raw_text = str(text or "")
    if len(raw_text) > 6000:
        raw_text = raw_text[:3000] + " " + raw_text[-3000:]
    body_words = [w for w in WORD_RE.findall(raw_text.lower()) if not w.isdigit()]
    tf: dict[str, int] = {}
    for w in body_words:
        tf[w] = tf.get(w, 0) + 1
    for w, cnt in tf.items():
        add(x_body, f"b:{w}", 1.0 + math.log(min(cnt, 8)))
    seen_bg: set[str] = set()
    for a, b in zip(body_words, body_words[1:]):
        bg = f"{a}_{b}"
        if bg not in seen_bg:
            seen_bg.add(bg)
            add(x_body, f"b2:{bg}", 1.4)

    if isinstance(thumbnail, dict):
        w = float(thumbnail.get("width") or 0)
        h = float(thumbnail.get("height") or 0)
        if w > 0 and h > 0:
            add(x_body, "th:landscape" if w >= h else "th:portrait", 0.4)
        ink = thumbnail.get("ink_ratio")
        if ink is not None:
            add(x_body, "th:dense" if float(ink) > 0.18 else "th:sparse", 0.5)
        hb = thumbnail.get("horiz_edge_ratio")
        vb = thumbnail.get("vert_edge_ratio")
        if hb is not None and vb is not None:
            if float(hb) > float(vb) * 1.25:
                add(x_body, "th:horiz_heavy", 0.5)
            elif float(vb) > float(hb) * 1.25:
                add(x_body, "th:vert_heavy", 0.5)

    for buf in (x_no, x_title, x_body):
        n = float(np.linalg.norm(buf))
        if n > 0:
            buf /= n
    x = 0.25 * x_no + 0.60 * x_title + 0.45 * x_body
    norm = float(np.linalg.norm(x))
    if norm > 0:
        x /= norm
    return x


# ── Synthetic & augmented corpus generator ──────────────────────────────────
# Each template models a real-world sheet archetype with rich domain vocabulary
# and realistic variations (standard UDS numbering, non-standard numbering,
# missing titles, multi-label combinations, and OCR noise).

_TYPE_TEMPLATES: dict[str, dict] = {
    "floor_plan": {
        "titles": [
            "FIRST FLOOR PLAN", "SECOND FLOOR PLAN", "LEVEL 1 FLOOR PLAN",
            "GROUND FLOOR PLAN", "OVERALL FLOOR PLAN", "DIMENSIONED FLOOR PLAN",
            "ARCHITECTURAL FLOOR PLAN", "MEZZANINE FLOOR PLAN", "BASEMENT PLAN",
            "UNIT A FLOOR PLAN", "ENLARGED FLOOR PLAN",
        ],
        "body": [
            "corridor", "vestibule", "office", "restroom", "janitor", "closet",
            "stair", "elevator", "door", "window", "partition", "wall type",
            "dimension", "grid", "column", "lobby", "conference", "storage",
            "mechanical room", "electrical room", "exit", "egress", "fire rated",
            "north arrow", "scale 1/4", "match line", "key plan", "room 101",
            "room 102", "bedroom", "kitchen", "living room", "patio", "entry",
        ],
        "std_prefixes": [("A", "1"), ("AD", "1"), ("I", "1")],
        "nonstd_nos": ["A2.01", "A2.04", "H-1", "101", "Sheet 3", "P-01", "DWG-1", "ADU-3", "006 p.3"],
    },
    "finish_plan": {
        "titles": [
            "FLOOR FINISH PLAN", "FINISH PLAN", "LEVEL 1 FINISH PLAN",
            "INTERIOR FINISH PLAN", "ROOM FINISH PLAN", "FLOORING PLAN",
            "CARPET AND TILE FINISH PLAN", "SECOND FLOOR FINISH PLAN",
        ],
        "body": [
            "cpt-1", "vct-1", "lvt-1", "pt-1", "ct-1", "rb-1", "carpet tile",
            "porcelain tile", "vinyl composition tile", "rubber base", "paint",
            "accent wall", "floor transition", "reducer strip", "finish legend",
            "room finish", "epoxy floor", "sealed concrete", "terrazzo",
            "baseboard", "finish tag", "tile pattern", "grout", "threshold",
        ],
        "std_prefixes": [("A", "1"), ("I", "1"), ("ID", "1")],
        "nonstd_nos": ["A2.02", "A601", "A6.02", "I-4", "104", "Sheet 7", "FIN-1", "006 p.7"],
    },
    "reflected_ceiling_plan": {
        "titles": [
            "REFLECTED CEILING PLAN", "FIRST FLOOR REFLECTED CEILING PLAN",
            "RCP LEVEL 1", "LEVEL 2 RCP", "CEILING PLAN",
            "ACOUSTICAL CEILING PLAN", "LIGHTING AND CEILING PLAN",
        ],
        "body": [
            "act-1", "act-2", "2x2", "2x4", "acoustical ceiling tile",
            "gypsum board ceiling", "soffit", "bulkhead", "ceiling height",
            "9'-0\" aff", "10'-0\" aff", "lay-in troffer", "recessed downlight",
            "exit sign", "supply diffuser", "return grille", "sprinkler head",
            "ceiling grid", "suspension wire", "light fixture", "linear pendant",
            "smoke detector", "access panel", "exposed structure", "rcp",
        ],
        "std_prefixes": [("A", "1"), ("I", "1"), ("ID", "1")],
        "nonstd_nos": ["A104C", "A2.03", "A7.1", "RCP-1", "105", "Sheet 8", "006 p.8"],
    },
    "roof_plan": {
        "titles": [
            "ROOF PLAN", "OVERALL ROOF PLAN", "ROOFING PLAN",
            "ROOF DRAINAGE PLAN", "MEMBRANE ROOF PLAN", "SLOPE AND ROOF PLAN",
            "LOW SLOPE ROOF PLAN", "UPPER ROOF PLAN",
        ],
        "body": [
            "tpo membrane", "epdm", "standing seam", "asphalt shingle",
            "roof drain", "overflow drain", "scupper", "downspout", "gutter",
            "parapet", "coping", "flashing", "cricket", "ridge", "valley",
            "hip", "rake", "eave", "slope 1/4\" per ft", "tapered insulation",
            "polyiso", "rtu curb", "roof hatch", "walkway pad", "overflow",
            "pitch", "roofing", "cant strip", "drip edge", "underlayment",
        ],
        "std_prefixes": [("A", "1"), ("A", "2")],
        "nonstd_nos": ["A121", "A2.05", "R-1", "RF-101", "106", "Sheet 9", "006 p.9"],
    },
    "exterior_elevation": {
        "titles": [
            "EXTERIOR ELEVATIONS", "NORTH AND SOUTH ELEVATIONS",
            "EAST AND WEST ELEVATIONS", "BUILDING ELEVATIONS",
            "FRONT AND REAR ELEVATIONS", "OVERALL EXTERIOR ELEVATIONS",
        ],
        "body": [
            "north elevation", "south elevation", "east elevation", "west elevation",
            "finish floor", "top of parapet", "ridge height", "eave height",
            "datum", "brick veneer", "fiber cement siding", "stucco", "metal panel",
            "storefront", "curtain wall", "aluminum window", "louvers",
            "fascia", "soffit", "downspout", "grade line", "finished grade",
            "roof slope", "4:12", "6:12", "standing seam", "masonry",
        ],
        "std_prefixes": [("A", "2"), ("A", "3")],
        "nonstd_nos": ["A301", "A4.01", "EL-1", "201", "Sheet 11", "006 p.11"],
    },
    "interior_elevation": {
        "titles": [
            "INTERIOR ELEVATIONS", "RESTROOM INTERIOR ELEVATIONS",
            "KITCHEN ELEVATIONS", "MILLWORK AND CASEWORK ELEVATIONS",
            "ENLARGED TOILET ELEVATIONS", "LOBBY INTERIOR ELEVATIONS",
        ],
        "body": [
            "interior elevation", "casework", "upper cabinet", "base cabinet",
            "countertop", "solid surface", "backsplash", "wall tile",
            "mirror", "grab bar", "toilet partition", "lavatory", "ada",
            "34\" max", "mounting height", "wainscot", "chair rail",
            "markerboard", "tackboard", "reception desk", "wood trim",
        ],
        "std_prefixes": [("A", "4"), ("I", "4"), ("ID", "4")],
        "nonstd_nos": ["A610", "A2.10", "IE-1", "401", "Sheet 14", "006 p.14"],
    },
    "section": {
        "titles": [
            "BUILDING SECTIONS", "WALL SECTIONS", "LONGITUDINAL SECTION",
            "TRANSVERSE SECTION", "CROSS SECTIONS", "STAIR SECTIONS",
        ],
        "body": [
            "building section", "wall section", "section a-a", "section b-b",
            "slab on grade", "vapor barrier", "rigid insulation", "footing",
            "steel beam", "bar joist", "metal deck", "roof assembly",
            "batt insulation", "gypsum board", "air barrier", "flashing",
            "parapet cap", "floor-to-floor", "ceiling plenum", "datum",
        ],
        "std_prefixes": [("A", "3"), ("S", "3")],
        "nonstd_nos": ["A5.01", "S4.1", "SEC-1", "301", "Sheet 16", "006 p.16"],
    },
    "detail_sheet": {
        "titles": [
            "ARCHITECTURAL DETAILS", "ROOF DETAILS", "WALL AND WINDOW DETAILS",
            "ENLARGED DETAILS", "PARTITION TYPES AND DETAILS",
            "WATERPROOFING DETAILS", "STRUCTURAL DETAILS", "TYPICAL DETAILS",
        ],
        "body": [
            "detail", "typical detail", "head detail", "sill detail", "jamb detail",
            "parapet detail", "curb detail", "expansion joint", "sealant",
            "backer rod", "flashing", "weep hole", "anchor bolt", "weld",
            "baseplate", "rebar", "control joint", "scale 1-1/2\" = 1'-0\"",
            "scale 3\" = 1'-0\"", "nts", "not to scale", "callout",
        ],
        "std_prefixes": [("A", "5"), ("S", "5"), ("M", "5"), ("E", "5")],
        "nonstd_nos": ["A801", "D-1", "DT-02", "501", "Sheet 20", "006 p.20"],
    },
    "schedule_sheet": {
        "titles": [
            "DOOR AND WINDOW SCHEDULES", "ROOM FINISH SCHEDULE",
            "EQUIPMENT SCHEDULE", "PANEL SCHEDULES", "MECHANICAL SCHEDULES",
            "LIGHTING FIXTURE SCHEDULE", "PLUMBING FIXTURE SCHEDULE",
            "SCHEDULES AND LEGENDS",
        ],
        "body": [
            "door schedule", "window schedule", "finish schedule", "room number",
            "room name", "floor", "base", "wall", "ceiling", "remarks",
            "frame", "hardware set", "fire rating", "width", "height",
            "cfm", "gpm", "voltage", "amperage", "circuit", "breaker",
            "fixture type", "lumens", "watts", "manufacturer", "model",
            "mark", "qty", "description", "notes",
        ],
        "std_prefixes": [("A", "6"), ("E", "6"), ("M", "6"), ("P", "6")],
        "nonstd_nos": ["A901", "SCH-1", "601", "Sheet 22", "006 p.22"],
    },
    "site_civil_plan": {
        "titles": [
            "SITE PLAN", "CIVIL SITE PLAN", "GRADING AND DRAINAGE PLAN",
            "UTILITY PLAN", "EROSION AND SEDIMENT CONTROL PLAN",
            "SITE DEMOLITION PLAN", "PAVING AND STRIPING PLAN",
        ],
        "body": [
            "property line", "setback", "easement", "contour", "spot elevation",
            "storm drain", "catch basin", "manhole", "sanitary sewer",
            "water main", "fire hydrant", "curb and gutter", "sidewalk",
            "asphalt paving", "parking stall", "ada parking", "silt fence",
            "erosion control", "swale", "detention pond", "invert", "rim",
            "scale 1\" = 20'", "scale 1\" = 30'", "benchmark", "right of way",
        ],
        "std_prefixes": [("C", "1"), ("L", "1"), ("ESC", "1")],
        "nonstd_nos": ["ESC1", "SP-1", "CIV-01", "101", "Sheet 2", "006 p.2"],
    },
}

_DISC_TEMPLATES: dict[str, dict] = {
    "architectural": {
        "prefixes": ["A", "AD", "AS", "I", "ID"],
        "body": [
            "architectural", "partition", "door", "window", "millwork", "casework",
            "ceiling", "finish", "roof", "stair", "egress", "ada", "restroom",
            "wall type", "gypsum", "storefront", "elevation", "room",
        ],
    },
    "structural": {
        "prefixes": ["S", "SD", "SS"],
        "body": [
            "structural", "footing", "foundation", "slab", "rebar", "grade beam",
            "pier", "column", "w12", "w16", "hss", "steel beam", "bar joist",
            "metal deck", "shear wall", "anchor bolt", "weld", "moment frame",
            "psig", "ksi", "4000 psi", "concrete", "cmu", "lintel",
        ],
    },
    "mechanical": {
        "prefixes": ["M", "MH", "MP", "ME"],
        "body": [
            "mechanical", "hvac", "ductwork", "supply air", "return air",
            "exhaust fan", "rtu", "vav", "ahu", "thermostat", "cfm",
            "diffuser", "grille", "refrigerant", "condensate", "chilled water",
            "boiler", "tonnage", "static pressure", "damper",
        ],
    },
    "electrical": {
        "prefixes": ["E", "EL", "EP"],
        "body": [
            "electrical", "lighting", "power", "receptacle", "gfci", "panel",
            "switchgear", "transformer", "conduit", "circuit", "breaker",
            "120/208v", "277/480v", "three phase", "occupancy sensor",
            "exit sign", "emergency light", "fire alarm", "horn strobe", "pull station",
        ],
    },
    "plumbing": {
        "prefixes": ["P", "PL", "PP"],
        "body": [
            "plumbing", "domestic water", "cold water", "hot water", "sanitary",
            "waste and vent", "grease trap", "floor drain", "cleanout",
            "water heater", "backflow preventer", "water closet", "lavatory",
            "urinal", "gpm", "dfu", "wfu", "copper", "pvc", "cast iron",
        ],
    },
    "fire_protection": {
        "prefixes": ["F", "FP", "FA", "FS"],
        "body": [
            "fire protection", "sprinkler", "nfpa 13", "riser", "standpipe",
            "fdc", "fire department connection", "pendent", "upright",
            "sidewall", "wet pipe", "dry pipe", "flow switch", "tamper switch",
            "hydraulic calculation", "hazard", "coverage",
        ],
    },
    "civil": {
        "prefixes": ["C", "CD", "CG", "CU", "ESC", "L", "V"],
        "body": [
            "civil", "grading", "drainage", "stormwater", "utility", "sanitary",
            "sewer", "waterline", "hydrant", "contour", "spot elevation",
            "erosion", "sediment", "silt fence", "curb", "paving", "asphalt",
            "property line", "easement", "topographic", "survey",
        ],
    },
}


_BOILERPLATE_FILLER = [
    "scale", "1/4", "1'-0\"", "1/8", "typical", "typ", "verify", "in", "field",
    "contractor", "shall", "provide", "all", "new", "existing", "notes", "general",
    "see", "refer", "to", "sheet", "drawing", "project", "public", "set", "date",
    "revision", "checked", "drawn", "approved", "copyright", "reserved", "for",
    "use", "only", "city", "county", "state", "code", "compliance", "model", "by",
    "builder", "max", "min", "eq", "sim", "opp", "vif", "uno", "aff", "clr",
    "12'-0\"", "10'-6\"", "8'-0\"", "6'-0\"", "3'-0\"", "2'-8\"", "24", "36",
]


def _ocr_noise(rng: random.Random, text: str) -> str:
    if rng.random() > 0.35:
        return text
    swaps = [("o", "0"), ("l", "1"), ("rn", "m"), (" ", "  ")]
    a, b = rng.choice(swaps)
    return text.replace(a, b, 2)


def generate_dataset(seed: int = 42, n_projects: int = 120) -> tuple[list[dict], list[dict]]:
    """Generate train and held-out test sheets grouped by project (80/20 split)."""
    rng = random.Random(seed)
    all_rows: list[dict] = []

    for proj_id in range(n_projects):
        non_std = (proj_id % 2 == 1)  # half of projects use non-standard numbering
        split = "test" if proj_id >= int(n_projects * 0.8) else "train"

        # 1. Single-type sheets across all 10 types
        for stype, cfg in _TYPE_TEMPLATES.items():
            for _ in range(2):
                # Pick matching discipline
                if stype == "site_civil_plan":
                    disc = "civil"
                elif stype in ("finish_plan", "reflected_ceiling_plan", "roof_plan", "exterior_elevation", "interior_elevation"):
                    disc = "architectural"
                elif stype == "floor_plan":
                    disc = rng.choice(["architectural", "structural", "mechanical", "electrical", "plumbing", "fire_protection"])
                elif stype == "section":
                    disc = rng.choice(["architectural", "structural"])
                elif stype == "detail_sheet":
                    disc = rng.choice(["architectural", "structural", "mechanical", "electrical", "plumbing", "civil"])
                else:
                    disc = rng.choice(DISCIPLINES)

                dcfg = _DISC_TEMPLATES[disc]

                # Sheet number
                if non_std:
                    if rng.random() < 0.55:
                        sheet_no = rng.choice(cfg["nonstd_nos"])
                    else:
                        sheet_no = rng.choice(["", f"{rng.randint(1, 99):02d}", f"SHT {rng.randint(1, 40)}", f"DWG-{rng.randint(1, 30)}"])
                else:
                    if stype == "floor_plan" and disc != "architectural":
                        pref = rng.choice(dcfg["prefixes"])
                        digit = "1"
                    else:
                        pref, digit = rng.choice(cfg["std_prefixes"])
                        if disc != "architectural" and disc != "civil":
                            pref = rng.choice(dcfg["prefixes"])
                    sheet_no = f"{pref}{'-' if rng.random() < 0.4 else ''}{digit}{rng.randint(0, 2)}{rng.randint(1, 9)}"

                # Title (sometimes missing or generic stamp on non-standard / scanned sets)
                if non_std and rng.random() < 0.35:
                    title = rng.choice(["", "PERMIT SET", "FOR CONSTRUCTION", "ADMINISTRATION", "SHEET"])
                else:
                    title = rng.choice(cfg["titles"])
                    if disc in ("mechanical", "electrical", "plumbing", "fire_protection", "structural") and stype == "floor_plan":
                        title = f"{disc.replace('_', ' ').upper()} {title}"

                # Body text
                n_type_words = rng.randint(8, 16)
                n_disc_words = rng.randint(6, 12)
                words = rng.sample(cfg["body"], min(n_type_words, len(cfg["body"]))) + rng.sample(dcfg["body"], min(n_disc_words, len(dcfg["body"])))
                if rng.random() < 0.6:
                    words += rng.choices(_BOILERPLATE_FILLER, k=rng.randint(30, 120))
                rng.shuffle(words)
                body = _ocr_noise(rng, " | ".join(words))

                thumb = {
                    "width": 640,
                    "height": 420 if rng.random() < 0.9 else 640,
                    "ink_ratio": 0.24 if stype in ("schedule_sheet", "detail_sheet") else 0.12,
                    "horiz_edge_ratio": 0.35 if stype in ("exterior_elevation", "section") else 0.22,
                    "vert_edge_ratio": 0.20,
                }

                all_rows.append({
                    "project_id": f"proj_{proj_id:03d}",
                    "split": split,
                    "non_standard": non_std,
                    "sheet_no": sheet_no,
                    "title": title,
                    "text": body,
                    "thumbnail": thumb,
                    "types": [stype],
                    "discipline": disc,
                })

        # 2. Multi-label sheets (e.g. floor_plan + schedule_sheet, roof_plan + detail_sheet, finish_plan + schedule_sheet)
        multi_pairs = [
            ("floor_plan", "schedule_sheet", "FLOOR PLAN AND DOOR SCHEDULE", "architectural"),
            ("finish_plan", "schedule_sheet", "FLOOR FINISH PLAN & FINISH SCHEDULE", "architectural"),
            ("roof_plan", "detail_sheet", "ROOF PLAN & ROOFING DETAILS", "architectural"),
            ("site_civil_plan", "detail_sheet", "SITE PLAN AND CIVIL DETAILS", "civil"),
            ("floor_plan", "interior_elevation", "ENLARGED RESTROOM PLAN & INTERIOR ELEVATIONS", "architectural"),
        ]
        for t1, t2, mtitle, mdisc in rng.sample(multi_pairs, 3):
            c1, c2, dc = _TYPE_TEMPLATES[t1], _TYPE_TEMPLATES[t2], _DISC_TEMPLATES[mdisc]
            sheet_no = rng.choice(["A601", "A402", "105", ""]) if non_std else f"{dc['prefixes'][0]}1{rng.randint(1,9)}"
            title = "" if (non_std and rng.random() < 0.25) else mtitle
            words = (
                rng.sample(c1["body"], 8)
                + rng.sample(c2["body"], 8)
                + rng.sample(dc["body"], 6)
            )
            rng.shuffle(words)
            all_rows.append({
                "project_id": f"proj_{proj_id:03d}",
                "split": split,
                "non_standard": non_std,
                "sheet_no": sheet_no,
                "title": title,
                "text": " ".join(words),
                "thumbnail": {"width": 640, "height": 420, "ink_ratio": 0.20},
                "types": [t1, t2],
                "discipline": mdisc,
            })

        # 3. Unknown / low-signal / cover / blank sheets (should NOT be forced into a trade type)
        if proj_id % 3 == 0:
            all_rows.append({
                "project_id": f"proj_{proj_id:03d}",
                "split": split,
                "non_standard": non_std,
                "sheet_no": rng.choice(["", "00", "PAGE 1"]),
                "title": rng.choice(["", "COVER", "DRAWING PACKAGE"]),
                "text": rng.choice(["", "project manual issued for bid", "table of contents abbreviations"]),
                "thumbnail": None,
                "types": [],
                "discipline": "unknown",
            })

    train = [r for r in all_rows if r["split"] == "train"]
    test = [r for r in all_rows if r["split"] == "test"]
    return train, test


def _sigmoid(z: np.ndarray) -> np.ndarray:
    z = np.clip(z, -30.0, 30.0)
    return 1.0 / (1.0 + np.exp(-z))


def _softmax(z: np.ndarray) -> np.ndarray:
    z = z - z.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


def train_model(train_rows: list[dict], epochs: int = 160, lr: float = 1.8, l2: float = 4e-5) -> dict:
    X = np.stack([extract_features(r["sheet_no"], r["title"], r["text"], r.get("thumbnail")) for r in train_rows])
    n = len(train_rows)

    # Multi-label targets for sheet types
    Y_type = np.zeros((n, len(SHEET_TYPES)), dtype=np.float32)
    type_idx = {t: i for i, t in enumerate(SHEET_TYPES)}
    for i, r in enumerate(train_rows):
        for t in r["types"]:
            if t in type_idx:
                Y_type[i, type_idx[t]] = 1.0

    # Multi-class targets for discipline (exclude "unknown" from supervised softmax)
    disc_idx = {d: i for i, d in enumerate(DISCIPLINES)}
    disc_mask = np.array([r["discipline"] in disc_idx for r in train_rows])
    X_disc = X[disc_mask]
    Y_disc = np.zeros((len(X_disc), len(DISCIPLINES)), dtype=np.float32)
    disc_counts = np.zeros(len(DISCIPLINES), dtype=np.float32)
    for j, r in enumerate(r for r in train_rows if r["discipline"] in disc_idx):
        ci = disc_idx[r["discipline"]]
        Y_disc[j, ci] = 1.0
        disc_counts[ci] += 1.0
    # Sqrt inverse-frequency class weights so minority disciplines (MEP, FP, structural) are learned cleanly
    inv_freq = np.where(disc_counts > 0, np.sqrt(len(X_disc) / (len(DISCIPLINES) * np.maximum(disc_counts, 1.0))), 1.0)
    disc_sample_w = (Y_disc @ inv_freq)[:, None]

    W_type = np.zeros((DIM, len(SHEET_TYPES)), dtype=np.float32)
    b_type = np.zeros(len(SHEET_TYPES), dtype=np.float32)
    W_disc = np.zeros((DIM, len(DISCIPLINES)), dtype=np.float32)
    b_disc = np.zeros(len(DISCIPLINES), dtype=np.float32)

    # Train multi-label logistic regression with Adam-like momentum / SGD
    vWt = np.zeros_like(W_type)
    vbt = np.zeros_like(b_type)
    vWd = np.zeros_like(W_disc)
    vbd = np.zeros_like(b_disc)
    mu = 0.9

    for epoch in range(epochs):
        step_lr = lr * (0.94 ** epoch)
        # Sheet type head (positive upweighting for sparse multi-label targets)
        pt = _sigmoid(X @ W_type + b_type)
        err_t = (pt - Y_type) / n
        # Balance positive vs negative classes (~10% positive rate) so bias stays calibrated on long PDFs
        pos_w = np.where(Y_type > 0.5, 4.5, 1.0)
        err_t = err_t * pos_w
        gWt = X.T @ err_t + l2 * W_type
        gbt = err_t.sum(axis=0)
        vWt = mu * vWt - step_lr * gWt
        vbt = mu * vbt - step_lr * gbt
        W_type += vWt
        b_type += vbt

        # Discipline head
        pd = _softmax(X_disc @ W_disc + b_disc)
        err_d = ((pd - Y_disc) * disc_sample_w) / len(X_disc)
        gWd = X_disc.T @ err_d + l2 * W_disc
        gbd = err_d.sum(axis=0)
        vWd = mu * vWd - step_lr * gWd
        vbd = mu * vbd - step_lr * gbd
        W_disc += vWd
        b_disc += vbd

    return {
        "meta": {
            "model": "opentakeoff-sheet-classifier-v1",
            "dim": DIM,
            "type_threshold": TYPE_THRESHOLD,
            "disc_threshold": DISC_THRESHOLD,
            "sheet_types": SHEET_TYPES,
            "disciplines": DISCIPLINES,
            "train_rows": n,
            "license": "AGPL-3.0",
        },
        "W_type": np.round(W_type, 4).tolist(),
        "b_type": np.round(b_type, 4).tolist(),
        "W_disc": np.round(W_disc, 4).tolist(),
        "b_disc": np.round(b_disc, 4).tolist(),
    }


def main() -> None:
    train_rows, test_rows = generate_dataset(seed=42, n_projects=120)
    weights = train_model(train_rows)
    payload = json.dumps(weights, separators=(",", ":"))
    BACKEND_WEIGHTS.write_text(payload, encoding="utf-8")
    FRONTEND_WEIGHTS.write_text(payload, encoding="utf-8")
    print(
        f"Trained on {len(train_rows)} sheets (held-out: {len(test_rows)}). "
        f"Saved {len(payload) / 1024:.1f} KB to {BACKEND_WEIGHTS.name} and {FRONTEND_WEIGHTS.name}."
    )


if __name__ == "__main__":
    main()
