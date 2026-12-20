"""The one trade catalog: every trade a subcontractor or GC can pick in company setup, Settings and a project's Scope.

Owner 2026-10-31: "If they have a specific trade that's what they should be estimating. They should be able to select
any and all trades but we shouldn't show them anything they didn't select. Why do we show them flooring at all if they
didn't select flooring? This is for all trades." So every trade is listed equally, nothing is preselected, and a trade
appears in a project only when the company or the project picked it. Served to the browser by GET /api/trades.

Each entry:
    id        the value saved in settings.trades_in_scope (the historical vocabulary: "doors and windows", "wood base")
    label     what the chips and packages say
    measure   the measure a new condition of this trade usually starts on (area / linear / count / volume): a hint only
    measures  every measure the trade takes off, in the order its card lists them (a roofer measures the field in area,
              the edges in linear AND counts drains, vents and penetrations); defaults to (measure,)
    suite     the specialist suite its package carries (suites.registry), else None (general measurement)
    trade     the work package's trade (the identity conditions and scope rows carry: "doors_windows")
    package   the work package id a project gets for it
    aliases   other words people type for it (a typed "hvac" is Mechanical, "fire protection" is Fire sprinkler)

Ids already saved by companies and projects keep working: the first nine entries are the trades offered before
(flooring, drywall, doors and windows, paint, acoustical ceiling, wall covering, casework, wood base) with the package
ids and trades they always had. A typed trade outside the catalog still becomes its own package ("other").
"""
from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Trade:
    id: str
    label: str
    measure: str
    suite: str | None = None
    trade: str = ""
    package: str = ""
    aliases: tuple[str, ...] = ()
    measures: tuple[str, ...] = ()
    legacy: bool = False      # still understood (saved companies and projects), no longer offered as a pick
    draw: str = ""            # how it is drawn on a plan when that differs from how it is priced: drywall is priced in
                              # SF of board but drawn as wall runs (linear, times a height). Defaults to `measure`.

    def __post_init__(self):
        if not self.measures:
            object.__setattr__(self, "measures", (self.measure,))
        if not self.draw:
            object.__setattr__(self, "draw", self.measure)
        if not self.trade:
            object.__setattr__(self, "trade", self.id)
        if not self.package:
            object.__setattr__(self, "package", slug(self.id))


def slug(name: str) -> str:
    """A typed trade as a package id ("wood base" -> "wood-base"), the rule packages have always used."""
    return "-".join("".join(c if c.isalnum() else " " for c in str(name).lower()).split())[:70] or "trade"


GENERAL = Trade("general", "General", "area", aliases=("general takeoff", "gc", "general contractor", "general conditions"))

TRADES: tuple[Trade, ...] = (
    Trade("flooring", "Flooring", "area", "flooring",
          aliases=("floor", "floors", "floor covering", "floor coverings", "carpet", "resilient", "resilient flooring",
                   "tile", "ceramic tile", "lvt", "vct", "terrazzo", "epoxy flooring", "division 9 flooring"), measures=("area", "linear")),
    Trade("drywall", "Drywall & framing", "area", "drywall",
          aliases=("gypsum board", "gwb", "metal framing", "metal studs", "partitions", "interior framing", "drywall and framing"), measures=("area", "linear"),
          draw="linear"),
    Trade("paint", "Paint", "area", aliases=("painting", "painter", "coatings", "wall finishes"), measures=("area", "linear", "count"),
          draw="linear"),
    Trade("acoustical ceiling", "Acoustical ceiling", "area", "acoustical_ceilings",
          aliases=("acoustical ceilings", "ceiling", "ceilings", "act", "acoustical"), measures=("area", "linear", "count")),
    Trade("wall covering", "Wall covering", "area", aliases=("wallcovering", "wallpaper", "vinyl wall covering"), measures=("area", "linear"),
          draw="linear"),
    # Doors and Windows are two trades (owner 2026-12-03: "they should be different in app, especially if they have a
    # model dedicated to each"): doors, frames and hardware and windows are usually bid by different subs, and a doors
    # takeoff never counts windows. Both use the Doors & Windows suite, each for its own object. The combined trade stays
    # for companies and projects that saved it (legacy: understood, not offered).
    Trade("doors", "Doors", "count", "doors_windows", trade="doors", package="doors",
          aliases=("door", "doors frames hardware", "doors frames and hardware", "door hardware", "frames", "hardware",
                   "hollow metal", "wood doors"), measures=("count",)),
    Trade("windows", "Windows", "count", "doors_windows", trade="windows", package="windows",
          aliases=("window",), measures=("count", "area")),
    Trade("doors and windows", "Doors & windows", "count", "doors_windows", trade="doors_windows", package="doors_windows",
          aliases=("doors_windows", "doors & windows", "openings"), measures=("count", "area"), legacy=True),
    Trade("casework", "Casework & millwork", "linear", aliases=("millwork", "cabinets", "countertops", "architectural woodwork"), measures=("linear", "count")),
    Trade("wood base", "Finish carpentry", "linear", aliases=("finish carpentry", "trim", "wood trim"), measures=("linear", "count")),
    Trade("roofing", "Roofing", "area", "roofing", aliases=("roof", "roofer", "roofs", "sheet metal roofing"), measures=("area", "linear", "count")),
    Trade("waterproofing", "Waterproofing & insulation", "area",
          aliases=("waterproofing and insulation", "dampproofing", "air barrier", "sealants"), measures=("area", "linear")),
    # 2026-11-21 (Pass 2): wall batts, roof/deck board and spray foam; math and rows in suites/insulation
    Trade("insulation", "Insulation", "area", "insulation",
          aliases=("batt insulation", "wall insulation", "roof insulation", "rigid insulation", "spray foam", "foam insulation",
                   "sound attenuation", "thermal insulation", "insulating"), measures=("area", "linear")),
    Trade("concrete", "Concrete", "volume", aliases=("cast in place concrete", "flatwork", "rebar", "foundations"), measures=("volume", "area", "linear")),
    Trade("masonry", "Masonry", "area", aliases=("cmu", "brick", "stone", "block"), measures=("area", "linear", "count")),
    Trade("structural steel", "Structural steel", "count", aliases=("steel", "steel erection", "misc metals", "miscellaneous metals"), measures=("count", "linear")),
    Trade("carpentry", "Rough carpentry & framing", "linear",
          aliases=("rough carpentry", "wood framing", "framing lumber", "carpentry and framing"), measures=("linear", "area", "count")),
    Trade("electrical", "Electrical", "count", "electrical", aliases=("electric", "electrician", "power", "lighting"), measures=("count", "linear")),
    Trade("low voltage", "Low voltage", "count",
          aliases=("data", "telecom", "telecommunications", "structured cabling", "security", "audio visual", "av"), measures=("count", "linear")),
    Trade("fire alarm", "Fire alarm", "count", aliases=("fire alarm system", "fa"), measures=("count", "linear")),
    Trade("plumbing", "Plumbing", "count", "plumbing", aliases=("plumber", "plumbing fixtures", "medical gas"), measures=("count", "linear")),
    Trade("mechanical", "Mechanical / HVAC", "count", aliases=("hvac", "sheet metal", "ductwork", "mechanical piping", "hydronics"), measures=("count", "linear")),
    Trade("fire sprinkler", "Fire sprinkler", "count",
          aliases=("fire sprinklers", "fire protection", "sprinkler", "sprinklers", "fire suppression"), measures=("count", "linear")),
    Trade("sitework", "Site & civil", "area", aliases=("site", "civil", "site work", "paving", "utilities", "earthwork", "grading"), measures=("area", "linear", "volume", "count")),
    Trade("landscaping", "Landscaping", "area", aliases=("landscape", "irrigation", "planting"), measures=("area", "count", "linear")),
    Trade("glazing", "Glazing & storefront", "area", "glazing", aliases=("storefront", "curtain wall", "glass", "glass and glazing"), measures=("area", "count", "linear")),
    # 2026-11-20: siding with its soffit and fascia, the open-source app's exterior suites (suites/siding, soffit_fascia)
    Trade("siding", "Siding, soffit & fascia", "area", "siding",
          aliases=("lap siding", "vinyl siding", "fiber cement siding", "soffit", "soffits", "fascia", "soffit and fascia",
                   "exterior trim"), measures=("area", "linear")),
    Trade("specialties", "Specialties", "count",
          aliases=("division 10", "toilet partitions", "toilet accessories", "signage", "lockers", "visual display boards",
                   "wall protection", "fire extinguishers", "window treatments"), measures=("count", "linear")),
    # 2026-12-08: selective demolition is bid as its own trade (D-sheets: remove doors, partitions, flooring); it was
    # typed by hand and fell to General's area measure. Doors and fixtures removed are counted, partitions run linear.
    # 2026-12-10: divisions 11-14 (library import: elevators, food service, blinds, metal buildings arrived with no trade)
    Trade("equipment", "Equipment", "count", aliases=('food service equipment', 'kitchen equipment', 'appliances', 'residential appliances', 'loading dock equipment', 'laboratory equipment', 'athletic equipment', 'division 11'), measures=('count',)),
    Trade("furnishings", "Furnishings", "count", aliases=('window treatments', 'blinds', 'shades', 'furniture', 'entrance mats', 'site furnishings', 'division 12'), measures=('count', 'linear', 'area')),
    Trade("special construction", "Special construction", "area", aliases=('pre-engineered metal building', 'metal building', 'pre-engineered building', 'division 13'), measures=('area', 'count')),
    Trade("conveying", "Conveying", "count", aliases=('elevator', 'elevators', 'escalator', 'wheelchair lift', 'dumbwaiter', 'division 14'), measures=('count',)),
    Trade("demolition", "Demolition", "area",
          aliases=("demo", "selective demolition", "demolition and removal", "interior demolition", "abatement",
                   "asbestos abatement", "hazardous materials", "division 2"), measures=("area", "linear", "count", "volume")),
    # 2026-12-10: division 01 (library setup: temporary fence, toilets, dumpsters, scaffolding, site services by the month)
    Trade("general conditions", "General conditions", "count",
          aliases=("general requirements", "temporary facilities", "temporary construction", "temporary works", "site services",
                   "division 1", "division 01", "gc general conditions", "temporary fence", "temporary power"),
          measures=("count", "linear", "area")),
)

_KEY = lambda text: " ".join(str(text or "").lower().replace("&", " and ").replace("_", " ").replace("/", " ").replace("-", " ").split())  # noqa: E731
_INDEX: dict[str, Trade] = {}
for _t in (GENERAL, *TRADES):
    for _name in (_t.id, _t.trade, _t.package, _t.label, *_t.aliases):
        _INDEX.setdefault(_KEY(_name), _t)


def find(name) -> Trade | None:
    """The catalog trade a saved or typed name means (id, package trade, package id, label or alias), else None."""
    return _INDEX.get(_KEY(name))


def suites_for(names) -> set[str]:
    """The specialist suites the named trades carry ("doors and windows" -> doors_windows)."""
    return {t.suite for t in (find(n) for n in names or []) if t is not None and t.suite}


# The fixed takeoff procedures (procedures/trades, AI takeoff and run_takeoff) by the catalog trades they belong to. A
# procedure is offered on a project only for one of its own trades (owner 2026-10-31: "when someone picks their trade,
# they shouldn't get other trades' condition suggestions"). Generic counts and runs belong to every trade.
PROCEDURE_TRADES: dict[str, tuple[str, ...]] = {
    "floors": ("flooring",), "walls": ("paint", "wall covering"), "framing": ("drywall", "carpentry"),
    "ceilings": ("acoustical ceiling",), "paint": ("paint",), "doors_windows": ("doors and windows", "doors", "windows"),
    "glazing": ("glazing",), "siding": ("siding",), "electrical": ("electrical",), "low_voltage": ("low voltage",),
    "plumbing_fixtures": ("plumbing",), "plumbing_piping": ("plumbing",), "mechanical": ("mechanical",),
    "hvac_ductwork": ("mechanical",), "fire_alarm": ("fire alarm",), "fire_sprinkler": ("fire sprinkler",),
    "roofing": ("roofing",), "concrete": ("concrete",), "masonry": ("masonry",), "steel": ("structural steel",),
    "insulation": ("insulation",), "waterproofing": ("waterproofing",), "casework": ("casework", "wood base"),
    "specialties": ("specialties",), "signage": ("specialties",), "site": ("sitework",), "landscaping": ("landscaping",),
}
GENERIC_PROCEDURES = frozenset({"linear_runs", "counts"})


def project_trades(record) -> set[str]:
    """The trades a project bids: its work packages' trades as catalog ids (a typed trade stays as typed). A project
    from before work packages is a Flooring project (project_scope.projection's legacy default)."""
    from project_scope import projection
    out = set()
    for package in projection(record or {})["work_packages"]:
        name = str(package.get("trade") or "").strip().lower()
        if not name or name == "general":
            continue
        known = find(name) or find(package.get("suite_id") or "")
        out.add(known.id if known else name)
    return out


def procedure_selected(name: str, record) -> bool:
    """Is this takeoff procedure one of the project's own trades? Generic ones (counts, runs, generic:<code>) always are;
    a procedure no catalog trade covers (cladding) only when the project typed that trade."""
    name = str(name or "").strip().lower()
    if not name or name in GENERIC_PROCEDURES or name.startswith("generic:"):
        return True
    mine = project_trades(record)
    owners = PROCEDURE_TRADES.get(name)
    if owners is None:
        known = find(name)
        return (known.id if known else name) in mine
    return any(owner in mine for owner in owners)


def as_dicts() -> list[dict]:
    """Every trade a person can pick, in catalog order, General excluded (it is always there, never a pick)."""
    return [{**asdict(t), "aliases": list(t.aliases), "measures": list(t.measures)} for t in TRADES if not t.legacy]


# The standard cost codes of each trade (CSI MasterFormat numbers with plain titles), the first the division heading.
# A company's cost library is seeded with the codes of the trades it picked, plus General's, and nothing else
# (costbook.sync_trade_cost_codes; e2e 2026-10-31: a roofing + electrical company was seeded with Flooring, Painting and
# Carpentry and no Roofing). The same sets the cost-code picker offers (frontend lib/costCodes.js TRADE_CODE_SETS;
# tests/test_trade_cost_codes.py keeps the two equal). Keyed by catalog id.
COST_CODES: dict[str, tuple[tuple[str, str], ...]] = {
    "general": (("01 00 00", "General requirements"), ("01 50 00", "Temporary facilities and controls")),
    "concrete": (("03 00 00", "Concrete"), ("03 20 00", "Concrete reinforcing"), ("03 30 00", "Cast-in-place concrete")),
    "masonry": (("04 00 00", "Masonry"), ("04 21 00", "Clay unit masonry"), ("04 22 00", "Concrete unit masonry")),
    "structural steel": (("05 00 00", "Metals"), ("05 12 00", "Structural steel framing"), ("05 50 00", "Metal fabrications")),
    "carpentry": (("06 10 00", "Rough carpentry"), ("06 16 00", "Sheathing")),
    "wood base": (("06 20 00", "Finish carpentry"), ("06 22 00", "Millwork")),
    "casework": (("06 41 00", "Architectural wood casework"), ("12 36 00", "Countertops")),
    "roofing": (("07 00 00", "Thermal and moisture protection"), ("07 22 00", "Roof and deck insulation"),
                ("07 31 00", "Shingles and shakes"), ("07 54 00", "Thermoplastic membrane roofing"),
                ("07 62 00", "Sheet metal flashing and trim"), ("07 71 00", "Roof specialties"), ("07 72 00", "Roof accessories")),
    "waterproofing": (("07 10 00", "Dampproofing and waterproofing"), ("07 21 00", "Thermal insulation"),
                      ("07 27 00", "Air barriers"), ("07 92 00", "Joint sealants")),
    "insulation": (("07 21 00", "Thermal insulation"), ("07 22 00", "Roof and deck insulation"),
                   ("07 21 19", "Foamed-in-place insulation")),
    "doors": (("08 00 00", "Openings"), ("08 11 13", "Hollow metal doors and frames"), ("08 14 00", "Wood doors"),
              ("08 71 00", "Door hardware")),
    "windows": (("08 00 00", "Openings"), ("08 50 00", "Windows"), ("08 53 00", "Plastic windows"), ("08 54 00", "Composite windows")),
    "doors and windows": (("08 00 00", "Openings"), ("08 11 13", "Hollow metal doors and frames"), ("08 14 00", "Wood doors"),
                          ("08 50 00", "Windows"), ("08 71 00", "Door hardware")),
    "siding": (("07 46 00", "Siding"), ("07 62 00", "Sheet metal flashing and trim")),
    "glazing": (("08 41 00", "Entrances and storefronts"), ("08 44 00", "Curtain wall"), ("08 80 00", "Glazing")),
    "drywall": (("09 20 00", "Plaster and gypsum board"), ("09 21 16", "Gypsum board assemblies"),
                ("09 22 16", "Non-structural metal framing")),
    "flooring": (("09 60 00", "Flooring"), ("09 30 00", "Tiling"), ("09 65 00", "Resilient flooring"), ("09 68 00", "Carpeting")),
    "acoustical ceiling": (("09 51 00", "Acoustical ceilings"), ("09 53 00", "Acoustical ceiling suspension")),
    "wall covering": (("09 72 00", "Wall coverings"),),
    "paint": (("09 90 00", "Painting and coating"), ("09 91 23", "Interior painting"), ("09 91 13", "Exterior painting")),
    "specialties": (("10 00 00", "Specialties"), ("10 21 13", "Toilet compartments"), ("10 28 00", "Toilet and bath accessories"),
                    ("10 44 00", "Fire protection specialties")),
    "fire sprinkler": (("21 00 00", "Fire suppression"), ("21 13 00", "Fire-suppression sprinkler systems")),
    "plumbing": (("22 00 00", "Plumbing"), ("22 11 00", "Facility water distribution"), ("22 13 00", "Facility sanitary sewerage"),
                 ("22 40 00", "Plumbing fixtures")),
    "mechanical": (("23 00 00", "Heating, ventilating and air conditioning"), ("23 31 00", "HVAC ducts and casings"),
                   ("23 37 00", "Air outlets and inlets"), ("23 36 00", "Air terminal units")),
    "electrical": (("26 00 00", "Electrical"), ("26 05 33", "Raceways and boxes"), ("26 05 19", "Low-voltage conductors and cables"),
                   ("26 24 16", "Panelboards"), ("26 27 26", "Wiring devices"), ("26 51 00", "Interior lighting")),
    "low voltage": (("27 00 00", "Communications"), ("27 10 00", "Structured cabling"), ("28 10 00", "Access control")),
    "fire alarm": (("28 46 00", "Fire detection and alarm"),),
    "sitework": (("31 00 00", "Earthwork"), ("32 12 00", "Flexible paving"), ("32 16 00", "Curbs and gutters"), ("33 00 00", "Utilities")),
    "landscaping": (("32 84 00", "Planting irrigation"), ("32 90 00", "Planting")),
    "demolition": (("02 41 00", "Demolition"), ("02 41 19", "Selective demolition")),
    "general conditions": (("01 50 00", "Temporary facilities and controls"), ("01 52 00", "Construction facilities"),
                           ("01 56 00", "Temporary barriers and enclosures"), ("01 74 00", "Cleaning and waste management")),
    "equipment": (('11 00 00', 'Equipment'), ('11 40 00', 'Foodservice equipment'), ('11 30 00', 'Residential equipment')),
    "furnishings": (('12 00 00', 'Furnishings'), ('12 20 00', 'Window treatments'), ('12 48 00', 'Rugs and mats')),
    "special construction": (('13 00 00', 'Special construction'), ('13 34 19', 'Metal building systems')),
    "conveying": (('14 00 00', 'Conveying equipment'), ('14 20 00', 'Elevators')),
}


def label_for(trade_id: str) -> str:
    """The label a catalog id prints as ("electrical" -> "Electrical", "general" -> "General")."""
    known = find(trade_id)
    return known.label if known is not None else str(trade_id or "")


def company_primary(primary, names) -> str:
    """The company's primary trade (settings.primary_trade) only while it is one of its trades (settings.trades_in_scope),
    else "". The Library's trade list saves the trades alone, so a primary dropped there stayed saved and still led
    (tester 2026-12-15: Foreman ran the HVAC first run for a company that no longer bid HVAC)."""
    want = str(primary or "").strip().lower()
    if not want:
        return ""
    picked = [str(n).strip().lower() for n in names or [] if str(n).strip()]
    known = find(want)
    if want in picked or (known is not None and any(find(n) is known for n in picked)):
        return str(primary).strip()
    return ""


def company_trade_ids(names) -> list[str]:
    """The catalog ids of the trades a company saved (settings.trades_in_scope), in its order. A typed trade outside the
    catalog is left out: it has no standard codes."""
    out: list[str] = []
    for name in names or []:
        known = find(name)
        if known is not None and known.id != GENERAL.id and known.id not in out:
            out.append(known.id)
    return out
