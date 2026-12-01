"""Construction concept vocabulary (2026-10-28): the words an estimator asks in and the words drawings print for the same
thing, by trade and CSI division. General industry vocabulary, never one project's; no product brands.

A question asks "freeze protection" and the plumbing sheets print HEAT TRACE / HEAT TAPE / SELF-REGULATING CABLE; it
asks "backflow" and the riser diagram prints RPZ / DCVA. Each concept is

    (concept, division, ask forms, printed forms, countable)

- ask forms: how a question names it (true synonyms, any case; the last word matched with its plural / -ing forms).
  A printed form is never an ask form unless listed: "pipe insulation" is printed evidence of freeze protection, not a
  name for it, so a question about pipe insulation is not expanded to heat trace.
- printed forms: what sheets, schedules and specs print for it (phrases and abbreviations, upper case). They are OR
  alternatives for the concept's words only: the other words of a question are still required.
  Abbreviations are kept to the ones that rarely mean anything else on a set (HB, FCO, RPZ, EWC, OS…); one that means
  several things (SD: smoke detector / supply diffuser / storm drain; FD: floor drain / fire damper; WH: water heater /
  wall hydrant; HP; SS) is left out unless the concept owns it everywhere.
- countable: an item a count asks for ("how many new manholes"), routed to count_facts.

find(text)  → the concepts a question names: [{"concept", "said", "span", "printed", "division"}]
COUNT_RX    → a regex of every countable concept's ask forms
"""
from __future__ import annotations

import re
from functools import lru_cache

# fmt: off
CONCEPTS: tuple = (
    # ── 01 / 02 general, existing conditions ──
    ("asbestos abatement", "02", ("asbestos abatement", "asbestos removal", "asbestos"), ("ASBESTOS", "ACM", "ASBESTOS-CONTAINING", "ASBESTOS CONTAINING", "ABATEMENT", "HAZARDOUS MATERIAL"), False),
    ("lead paint", "02", ("lead paint", "lead-based paint", "lead based paint"), ("LEAD-BASED PAINT", "LEAD BASED PAINT", "LBP", "LEAD CONTAINING PAINT"), False),
    ("sawcut", "02", ("sawcut", "saw cut", "saw-cut", "sawcutting"), ("SAWCUT", "SAW CUT", "SAW-CUT", "SAWCUTTING"), False),
    ("salvage", "02", ("salvage", "salvaged", "reuse"), ("SALVAGE", "SALVAGED", "RELOCATE", "RE-USE", "REUSE", "RETURN TO OWNER", "TURN OVER TO OWNER"), False),
    ("advance notice", "01", ("advance notice", "notice period", "notification lead time", "notification period", "notice requirement", "prior notice", "notification time", "notice lead time"), ("ADVANCE NOTICE", "PRIOR NOTICE", "DAYS PRIOR", "DAY PRIOR", "WEEK PRIOR", "WEEKS PRIOR", "HOURS PRIOR", "HOURS NOTICE", "DAYS NOTICE", "PRIOR WRITTEN NOTICE", "DAYS IN ADVANCE", "HOURS IN ADVANCE", "WEEK IN ADVANCE", "WEEKS IN ADVANCE"), False),
    ("work hours", "01", ("work hours", "working hours", "construction hours", "hours of work", "start/stop hours", "start and stop hours", "work schedule restrictions", "after-hours work", "after hours work", "night work", "weekend work", "day-of-week limits", "day of week limits", "work day limits", "workday limits"), ("WORKING HOURS", "WORK HOURS", "HOURS OF WORK", "NORMAL OPERATING HOURS", "OPERATING HOURS", "NORMAL BUSINESS HOURS", "BUSINESS HOURS", "AFTER HOURS", "AFTER-HOURS", "OFF-HOURS", "OFF HOURS", "NIGHT WORK", "NIGHTS AND WEEKENDS", "NIGHTS", "WEEKENDS", "WEEKEND", "OCCUPIED HOURS", "UNOCCUPIED HOURS"), False),
    ("noise limits", "01", ("noise limits", "noise restrictions", "noise limit", "noise control", "quiet hours"), ("NOISE", "QUIET HOURS", "DECIBEL", "DBA", "SOUND LEVEL"), False),
    ("phasing", "01", ("phasing", "phasing dates", "phasing plan", "construction phasing", "phase schedule", "sequence of work", "construction sequence"), ("PHASING", "PHASED CONSTRUCTION", "PHASING PLAN", "CONSTRUCTION PHASE", "SEQUENCE OF WORK", "CONSTRUCTION SEQUENCE", "SEQUENCING"), False),
    # ── 03 concrete ──
    ("welded wire reinforcement", "03", ("welded wire", "wire mesh", "welded wire fabric", "welded wire reinforcement", "wire fabric"), ("WWF", "WWR", "WWM", "WELDED WIRE", "WIRE MESH", "W.W.F."), False),
    ("scope", "01", ("scope", "in scope", "scope of work", "work included", "included in the work"), ("SECTION INCLUDES", "WORK INCLUDES", "WORK INCLUDED", "SCOPE OF WORK", "SUMMARY OF WORK", "SCOPE"), False),
    ("slab on grade", "03", ("slab on grade", "slab-on-grade", "sog"), ("SLAB ON GRADE", "SLAB-ON-GRADE", "SOG", "S.O.G."), False),
    ("control joint", "03", ("control joint", "contraction joint", "sawcut joint"), ("CONTROL JOINT", "CONTRACTION JOINT", "SAWCUT JOINT", "SAW CUT JOINT", "TOOLED JOINT", "CJ", "C.J."), False),
    ("expansion joint", "03", ("expansion joint", "isolation joint"), ("EXPANSION JOINT", "ISOLATION JOINT", "EXP JOINT", "EXP. JT", "EJ", "E.J.", "IJ"), False),
    ("anchor bolt", "03", ("anchor bolt", "anchor rod"), ("ANCHOR BOLT", "ANCHOR ROD", "A.B.", "HEADED ANCHOR"), True),
    ("housekeeping pad", "03", ("housekeeping pad", "equipment pad", "concrete pad"), ("HOUSEKEEPING PAD", "EQUIPMENT PAD", "CONCRETE PAD", "CONC PAD", "CONC. PAD", "HKP"), True),
    ("footing", "03", ("footing", "spread footing", "continuous footing"), ("FOOTING", "FTG", "FTG.", "SPREAD FOOTING", "CONT. FOOTING", "CONTINUOUS FOOTING", "PIER FOOTING"), False),
    ("grout", "03", ("grout", "non-shrink grout"), ("GROUT", "NON-SHRINK", "NONSHRINK", "NON SHRINK"), False),
    ("concrete masonry", "04", ("cmu", "concrete block", "concrete masonry", "block wall", "masonry unit"), ("CMU", "C.M.U.", "CONCRETE MASONRY", "CONCRETE BLOCK", "CONC. BLOCK", "MASONRY UNIT"), False),
    ("masonry", "04", ("masonry", "masonry wall", "masonry walls", "block masonry"), ("MASONRY", "CMU", "C.M.U.", "BRICK", "MAS. WALL"), False),
    ("brick veneer", "04", ("brick veneer", "face brick", "brick"), ("FACE BRICK", "BRICK VENEER", "MASONRY VENEER", "BRICK", "MODULAR BRICK"), False),
    ("bond beam", "04", ("bond beam",), ("BOND BEAM", "BOND BM", "BB"), False),
    ("cast stone", "04", ("cast stone",), ("CAST STONE", "PRECAST STONE", "ARCHITECTURAL PRECAST"), False),
    ("masonry reinforcing", "04", ("joint reinforcing", "joint reinforcement", "ladder reinforcing", "truss reinforcing"), ("JOINT REINFORCING", "JOINT REINFORCEMENT", "LADDER TYPE", "TRUSS TYPE", "DUR-O-WALL", "HORIZONTAL REINFORCING"), False),
    # ── 05 metals ──
    ("metal deck", "05", ("metal deck", "steel deck", "roof deck", "composite deck", "floor deck"), ("METAL DECK", "STEEL DECK", "ROOF DECK", "COMPOSITE DECK", "FLOOR DECK", "MTL DECK", "MTL. DECK"), False),
    ("steel joist", "05", ("joist", "bar joist", "steel joist", "open web joist"), ("BAR JOIST", "STEEL JOIST", "OPEN WEB", "OPEN-WEB", "K-SERIES", "JOIST"), False),
    ("metal stud", "05", ("metal stud", "steel stud", "cold-formed framing", "cold formed framing", "light gauge framing", "metal framing"), ("METAL STUD", "MTL STUD", "MTL. STUD", "STEEL STUD", "COLD-FORMED", "COLD FORMED", "CFMF", "LIGHT GAUGE", "LIGHT-GAUGE"), False),
    ("handrail", "05", ("handrail", "hand rail"), ("HANDRAIL", "HAND RAIL", "HR", "H.R.", "WALL RAIL"), False),
    ("guardrail", "05", ("guardrail", "guard rail", "guard"), ("GUARDRAIL", "GUARD RAIL", "GUARD", "RAILING"), False),
    ("bollard", "05", ("bollard", "pipe bollard"), ("BOLLARD", "PIPE BOLLARD", "STEEL BOLLARD", "CONCRETE FILLED PIPE"), True),
    ("embed plate", "05", ("embed plate", "embed", "embedded plate"), ("EMBED", "EMBED PLATE", "EMBEDMENT PLATE", "EMBEDDED PLATE", "EMB. PL"), False),
    ("loose lintel", "05", ("lintel", "loose lintel", "steel lintel"), ("LINTEL", "LOOSE LINTEL", "LNTL", "STEEL LINTEL", "LL"), True),
    ("ladder", "05", ("ladder", "ship's ladder", "roof ladder", "ships ladder"), ("LADDER", "SHIP'S LADDER", "SHIPS LADDER", "ROOF LADDER", "ACCESS LADDER"), True),
    ("miscellaneous metals", "05", ("miscellaneous metals", "misc metals", "miscellaneous metal"), ("MISCELLANEOUS METAL", "MISC. METAL", "MISC METAL", "METAL FABRICATIONS"), False),
    # ── 06 wood, plastics, composites ──
    ("bottom plate", "06", ("bottom plate", "sole plate", "sill plate", "bottom track", "base plate of the wall", "wall plate at the slab"), ("BOTTOM PLATE", "SOLE PLATE", "SILL PLATE", "PT SILL", "P.T. SILL", "TREATED SILL", "BOTTOM TRACK", "BOTTOM RUNNER"), False),
    ("blocking", "06", ("blocking", "wood blocking", "backing"), ("BLOCKING", "WOOD BLOCKING", "BACKING", "BLKG", "BLKG.", "FIRE-RETARDANT TREATED", "FRT"), False),
    ("sheathing", "06", ("sheathing", "plywood sheathing"), ("SHEATHING", "SHTG", "PLYWOOD", "PLYWD", "OSB", "GYPSUM SHEATHING"), False),
    ("woodwork grade", "06", ("casework grade", "millwork grade", "woodwork grade", "cabinet grade", "cabinetry grade", "awi grade", "aws grade", "woodwork quality grade", "woodwork standard"), ("ARCHITECTURAL WOODWORK STANDARDS", "ARCHITECTURAL WOODWORK STANDARD", "WOODWORK STANDARDS", "ARCHITECTURAL WOODWORK INSTITUTE", "AWI", "AWMAC", "CUSTOM GRADE", "PREMIUM GRADE", "ECONOMY GRADE", "QUALITY STANDARDS"), False),
    ("casework", "06", ("casework", "millwork", "cabinets", "cabinetry"), ("CASEWORK", "MILLWORK", "CABINET", "CABINETS", "CABINETRY", "BASE CABINET", "UPPER CABINET", "WALL CABINET"), False),
    ("countertop", "06", ("countertop", "counter top", "counter"), ("COUNTERTOP", "COUNTER TOP", "CTOP", "SOLID SURFACE", "PLASTIC LAMINATE", "P-LAM", "P.LAM", "QUARTZ", "COUNTER"), False),
    ("pressure treated wood", "06", ("pressure treated", "treated lumber", "treated wood"), ("PRESSURE TREATED", "PRESSURE-TREATED", "TREATED WOOD", "TREATED LUMBER", "P.T."), False),
    # ── 07 thermal and moisture protection ──
    ("dampproofing", "07", ("dampproofing", "damp proofing", "damp-proofing", "damproofing", "below grade waterproofing", "foundation waterproofing"), ("DAMPPROOFING", "DAMPROOFING", "DAMP PROOFING", "DAMP-PROOFING", "BITUMINOUS DAMPPROOFING", "BITUMINOUS DAMPROOFING", "071113"), False),
    ("waterproofing", "07", ("waterproofing", "waterproof"), ("WATERPROOFING", "WATERPROOF", "MEMBRANE", "DAMPPROOFING", "DAMP PROOFING", "DAMP-PROOFING", "FLUID-APPLIED", "FLUID APPLIED", "BENTONITE", "SEALANT"), False),
    ("dampproofing", "07", ("dampproofing", "damp proofing", "damp-proofing"), ("DAMPPROOFING", "DAMP PROOFING", "DAMP-PROOFING", "WATERPROOFING", "BITUMINOUS COATING"), False),
    ("vapor barrier", "07", ("vapor barrier", "vapor retarder", "vapour barrier", "vapour retarder", "moisture barrier"), ("VAPOR BARRIER", "VAPOR RETARDER", "VAPOUR BARRIER", "VAPOUR RETARDER", "POLYETHYLENE", "POLY SHEET", "VISQUEEN", "UNDERSLAB VAPOR", "UNDER-SLAB VAPOR"), False),
    ("air barrier", "07", ("air barrier", "weather barrier", "weather-resistive barrier", "house wrap", "building wrap", "wrb"), ("AIR BARRIER", "WEATHER BARRIER", "WEATHER-RESISTIVE BARRIER", "WEATHER RESISTIVE BARRIER", "WATER-RESISTIVE BARRIER", "WRB", "BUILDING WRAP", "HOUSE WRAP", "HOUSEWRAP", "AIR/VAPOR BARRIER", "AVB"), False),
    ("insulation", "07", ("insulation", "insulated"), ("INSULATION", "INSUL", "INSUL.", "BATT", "RIGID INSULATION", "POLYISO", "POLYISOCYANURATE", "XPS", "EPS", "MINERAL WOOL", "SPRAY FOAM", "R-VALUE"), False),
    ("sound insulation", "07", ("sound insulation", "sound batt", "sound batts", "acoustic insulation", "acoustical insulation", "acoustic batt", "acoustical batt", "sound attenuation", "sound attenuation blanket", "sound attenuating"), ("SOUND INSULATION", "SOUND BATT", "ACOUSTIC BATT", "ACOUSTICAL BATT", "ACOUSTICAL INSULATION", "ACOUSTIC INSULATION", "SOUND ATTENUATION", "SOUND ATTENUATING", "SAB", "SOUND BLANKET"), False),
    ("firestopping", "07", ("fire stopping", "firestopping", "firestop", "fire stop", "fire caulk", "fire caulking", "penetration seal", "penetration firestop"), ("FIRESTOP", "FIRE STOP", "FIRE-STOP", "FIRESTOPPING", "FIRE STOPPING", "FIRESTOPPED", "PENETRATION SEAL", "THROUGH-PENETRATION", "THRU-PENETRATION", "THROUGH PENETRATION", "FIRE SEALANT", "SMOKE SEAL", "UL SYSTEM"), False),
    ("fireproofing", "07", ("fireproofing", "fire proofing", "spray fireproofing", "intumescent"), ("FIREPROOFING", "FIRE PROOFING", "SFRM", "SPRAYED FIRE", "SPRAY-APPLIED FIRE", "SPRAYED FIRE-RESISTIVE", "INTUMESCENT"), False),
    ("joint sealant", "07", ("sealant", "caulk", "caulking", "joint sealant"), ("SEALANT", "CAULK", "CAULKING", "JOINT SEALANT", "BACKER ROD"), False),
    ("flashing", "07", ("flashing", "counterflashing", "counter flashing"), ("FLASHING", "FLASH", "COUNTERFLASHING", "COUNTER FLASHING", "CTR FLASHING", "THRU-WALL FLASHING", "THROUGH-WALL FLASHING", "SHEET METAL FLASHING", "DRIP EDGE"), False),
    ("roofing", "07", ("roofing", "roof membrane", "roof covering"), ("ROOFING", "ROOF MEMBRANE", "TPO", "EPDM", "PVC MEMBRANE", "MODIFIED BITUMEN", "MOD BIT", "MOD-BIT", "SBS", "BUILT-UP ROOF", "BUR", "SHINGLES", "STANDING SEAM", "METAL ROOF"), False),
    ("downspout", "07", ("downspout", "down spout", "rain leader", "leader"), ("DOWNSPOUT", "DOWN SPOUT", "DS", "D.S.", "RAIN LEADER", "LEADER"), True),
    ("gutter", "07", ("gutter", "gutters"), ("GUTTER", "BOX GUTTER", "SEAMLESS GUTTER"), False),
    ("coping", "07", ("coping", "parapet cap", "cap flashing"), ("COPING", "METAL COPING", "CAP FLASHING", "PARAPET CAP"), False),
    ("roof hatch", "07", ("roof hatch", "roof access hatch", "scuttle"), ("ROOF HATCH", "ROOF ACCESS HATCH", "SCUTTLE", "ACCESS HATCH"), True),
    ("eifs", "07", ("eifs", "exterior insulation and finish", "synthetic stucco"), ("EIFS", "E.I.F.S.", "EXTERIOR INSULATION AND FINISH", "EXTERIOR INSULATION & FINISH"), False),
    ("siding", "07", ("siding", "lap siding", "fiber cement siding"), ("SIDING", "LAP SIDING", "FIBER CEMENT", "FIBER-CEMENT", "VINYL SIDING", "BOARD AND BATTEN"), False),
    ("expansion joint cover", "07", ("expansion joint cover", "joint cover"), ("EXPANSION JOINT COVER", "EXP. JOINT COVER", "JOINT COVER", "EJC"), False),
    # ── 08 openings ──
    ("door hardware", "08", ("door hardware", "finish hardware", "hardware set"), ("HARDWARE SET", "HARDWARE GROUP", "HW SET", "HDW", "HDWR", "FINISH HARDWARE", "DOOR HARDWARE"), False),
    ("hollow metal", "08", ("hollow metal", "hm door", "hm frame", "steel door", "metal door"), ("HOLLOW METAL", "HM", "H.M.", "HOLLOW MTL", "STEEL DOOR", "METAL DOOR"), False),
    ("storefront", "08", ("storefront", "store front", "aluminum storefront"), ("STOREFRONT", "STORE FRONT", "ALUMINUM STOREFRONT", "ALUM. STOREFRONT", "ALUM STOREFRONT", "ALUMINUM ENTRANCE"), False),
    ("curtain wall", "08", ("curtain wall", "curtainwall"), ("CURTAIN WALL", "CURTAINWALL", "CURTAIN-WALL", "GLAZED CURTAIN"), False),
    ("overhead door", "08", ("overhead door", "roll-up door", "rollup door", "roll up door", "coiling door", "garage door", "sectional door", "overhead coiling door"), ("OVERHEAD DOOR", "OHD", "O.H.D.", "COILING DOOR", "OVERHEAD COILING", "ROLL-UP", "ROLLUP", "ROLLING DOOR", "SECTIONAL DOOR", "SECTIONAL OVERHEAD"), True),
    ("access panel", "08", ("access panel", "access door"), ("ACCESS PANEL", "ACCESS DOOR", "ACC. PANEL", "ACCESS PNL"), True),
    ("door closer", "08", ("door closer", "closer"), ("CLOSER", "DOOR CLOSER", "CLOSURE"), True),
    ("panic hardware", "08", ("panic hardware", "panic bar", "panic device", "exit device", "crash bar", "push bar"), ("PANIC HARDWARE", "PANIC BAR", "PANIC DEVICE", "EXIT DEVICE", "CRASH BAR", "PUSH BAR", "RIM EXIT", "RIM DEVICE"), True),
    ("louver", "08", ("louver", "louvre"), ("LOUVER", "LOUVRE", "LVR", "LVR.", "WALL LOUVER"), True),
    ("tempered glass", "08", ("tempered glass", "safety glass", "safety glazing", "tempered glazing"), ("TEMPERED", "TEMP.", "SAFETY GLASS", "SAFETY GLAZING", "HEAT-STRENGTHENED", "LAMINATED GLASS"), False),
    ("insulated glass", "08", ("insulated glass", "insulating glass", "double pane", "double glazed", "igu"), ("INSULATED GLASS", "INSULATING GLASS", "IGU", "IG UNIT", "INSUL. GLASS", "DOUBLE GLAZED", "DUAL PANE"), False),
    ("skylight", "08", ("skylight", "sky light", "roof window"), ("SKYLIGHT", "SKY LIGHT", "ROOF WINDOW", "UNIT SKYLIGHT"), True),
    ("weatherstripping", "08", ("weatherstripping", "weather stripping", "weatherstrip", "door sweep", "door seal", "gasketing"), ("WEATHERSTRIP", "WEATHER STRIP", "WEATHERSTRIPPING", "GASKETING", "GASKET", "DOOR SWEEP", "DOOR BOTTOM", "DOOR SEAL", "PERIMETER SEAL"), False),
    ("threshold", "08", ("threshold", "saddle"), ("THRESHOLD", "THRESH", "SADDLE"), True),
    # ── 09 finishes ──
    ("acoustical ceiling", "09", ("acoustical ceiling", "acoustic ceiling", "acoustical ceiling tile", "acoustic ceiling tile", "ceiling tile", "drop ceiling", "dropped ceiling", "suspended ceiling", "lay-in ceiling", "lay in ceiling", "acoustical tile", "acoustical panel"), ("ACT", "ACP", "LAY-IN", "LAY IN", "ACOUSTICAL TILE", "ACOUSTIC TILE", "ACOUSTICAL CEILING", "ACOUSTICAL PANEL", "ACOUSTIC PANEL", "SUSPENDED CEILING", "SUSPENDED ACOUSTICAL", "CEILING TILE"), False),
    ("gypsum board", "09", ("gypsum board", "gyp board", "sheetrock", "wallboard", "gypsum wallboard"), ("GYPSUM BOARD", "GYP BD", "GYP. BD.", "GWB", "GYPSUM WALLBOARD", "WALLBOARD", "GYPSUM", "GYP"), False),
    ("ceiling grid", "09", ("ceiling grid", "grid", "suspension system", "t-bar"), ("CEILING GRID", "GRID", "SUSPENSION SYSTEM", "T-BAR", "TEE BAR", "EXPOSED GRID"), False),
    ("resilient flooring", "09", ("resilient flooring", "resilient floor", "vinyl flooring", "sheet vinyl", "vinyl tile"), ("RESILIENT", "VCT", "LVT", "LVP", "SHEET VINYL", "VINYL TILE", "VINYL COMPOSITION", "LUXURY VINYL", "RUBBER FLOORING", "RUBBER TILE", "RF"), False),
    ("rubber base", "09", ("rubber base", "vinyl base", "cove base", "wall base", "resilient base"), ("RUBBER BASE", "RB", "R.B.", "VINYL BASE", "VB", "COVE BASE", "WALL BASE", "RESILIENT BASE", "RESIL. BASE", "RES. BASE"), False),
    ("carpet tile", "09", ("carpet tile", "carpet tiles", "modular carpet"), ("CARPET TILE", "CPT", "CPT.", "MODULAR CARPET", "CARPET"), False),
    ("ceramic tile", "09", ("ceramic tile", "tile floor", "porcelain tile"), ("CERAMIC TILE", "CT", "PORCELAIN TILE", "PT", "QUARRY TILE", "QT", "CER. TILE"), False),
    ("epoxy flooring", "09", ("epoxy flooring", "epoxy floor", "resinous flooring", "resinous floor", "epoxy"), ("EPOXY", "RESINOUS", "RESINOUS FLOORING", "EPOXY FLOORING", "EPOXY FLOOR", "URETHANE CEMENT", "SEAMLESS FLOORING"), False),
    ("sealed concrete", "09", ("sealed concrete", "concrete sealer", "sealed conc"), ("SEALED CONCRETE", "SEALED CONC", "SEALED CONC.", "CONCRETE SEALER", "CONC. SEALER", "SC", "CLEAR SEALER"), False),
    ("polished concrete", "09", ("polished concrete", "ground concrete"), ("POLISHED CONCRETE", "POLISHED CONC", "GROUND AND POLISHED", "DENSIFIED CONCRETE"), False),
    ("high performance coating", "09", ("epoxy paint", "high performance coating", "epoxy coating"), ("EPOXY PAINT", "EPOXY COATING", "HIGH PERFORMANCE COATING", "HIGH-PERFORMANCE COATING", "HPC", "EP"), False),
    ("wall covering", "09", ("wall covering", "wallcovering", "wallpaper", "vinyl wall covering"), ("WALL COVERING", "WALLCOVERING", "VWC", "VINYL WALL COVERING", "WALLPAPER", "WALL PAPER"), False),
    ("tile backer", "09", ("cement board", "tile backer", "backer board", "cementitious backer"), ("CEMENT BOARD", "CEMENTITIOUS BACKER", "CEMENT BACKER", "CBU", "BACKER BOARD", "TILE BACKER", "GLASS-MAT"), False),
    ("stucco", "09", ("stucco", "cement plaster", "portland cement plaster"), ("STUCCO", "CEMENT PLASTER", "PORTLAND CEMENT PLASTER", "EXTERIOR PLASTER"), False),
    ("furring", "09", ("furring", "furring channel", "hat channel", "z furring"), ("FURRING", "FURR", "FURRING CHANNEL", "HAT CHANNEL", "Z-FURRING", "Z FURRING", "RESILIENT CHANNEL", "RC-1"), False),
    ("shaft wall", "09", ("shaft wall", "shaftwall"), ("SHAFT WALL", "SHAFTWALL", "SHAFT LINER", "CH-STUD", "C-H STUD", "CH STUD"), False),
    ("transition strip", "09", ("transition strip", "transition", "reducer strip"), ("TRANSITION STRIP", "TRANSITION", "REDUCER STRIP", "REDUCER", "EDGE STRIP", "SCHLUTER"), False),
    ("stair nosing", "09", ("stair nosing", "nosing", "stair tread"), ("NOSING", "STAIR NOSING", "STAIR TREAD", "TREAD", "RUBBER TREAD"), False),
    # ── 10 specialties ──
    ("grab bar", "10", ("grab bar", "grab bars", "grabbar"), ("GRAB BAR", "GRABBAR", "GB", "G.B."), True),
    ("toilet partition", "10", ("toilet partition", "toilet partitions", "toilet compartment", "toilet stall", "bathroom partition"), ("TOILET PARTITION", "TOILET COMPARTMENT", "TOILET STALL", "STALL", "HDPE PARTITION", "PHENOLIC PARTITION", "SOLID PLASTIC PARTITION"), True),
    ("urinal screen", "10", ("urinal screen", "privacy screen", "urinal partition"), ("URINAL SCREEN", "PRIVACY SCREEN", "URINAL PARTITION", "URINAL DIVIDER"), True),
    ("toilet accessories", "10", ("toilet accessories", "toilet accessory", "restroom accessories", "bathroom accessories"), ("TOILET ACCESSORIES", "TOILET ACCESSORY", "TOILET ROOM ACCESSORIES", "TA"), False),
    ("fire extinguisher", "10", ("fire extinguisher", "extinguisher"), ("FIRE EXTINGUISHER", "EXTINGUISHER", "FE", "F.E.", "PFE"), True),
    ("fire extinguisher cabinet", "10", ("fire extinguisher cabinet", "extinguisher cabinet"), ("FIRE EXTINGUISHER CABINET", "EXTINGUISHER CABINET", "FEC", "F.E.C."), True),
    ("toilet paper dispenser", "10", ("toilet paper dispenser", "toilet tissue dispenser", "tissue dispenser", "toilet paper holder"), ("TOILET PAPER DISPENSER", "TOILET TISSUE DISPENSER", "TISSUE DISPENSER", "TOILET PAPER HOLDER", "TPD", "TTD"), True),
    ("paper towel dispenser", "10", ("paper towel dispenser", "towel dispenser", "paper towel"), ("PAPER TOWEL DISPENSER", "TOWEL DISPENSER", "PAPER TOWEL", "PTD", "TOWEL DISP"), True),
    ("soap dispenser", "10", ("soap dispenser",), ("SOAP DISPENSER", "SOAP DISP", "SOAP DISP.", "LIQUID SOAP"), True),
    ("hand dryer", "10", ("hand dryer", "hand drier", "electric hand dryer"), ("HAND DRYER", "HAND DRIER", "ELECTRIC HAND DRYER", "EHD"), True),
    ("baby changing station", "10", ("baby changing station", "baby changer", "changing station", "diaper changing station", "changing table"), ("BABY CHANGING", "CHANGING STATION", "DIAPER CHANGING", "CHANGING TABLE", "BCS"), True),
    ("mirror", "10", ("mirror",), ("MIRROR", "MIR", "MIR."), True),
    ("corner guard", "10", ("corner guard", "corner protection"), ("CORNER GUARD", "CG", "C.G.", "CORNER PROTECTION"), True),
    ("wall protection", "10", ("wall protection", "crash rail", "bumper guard", "wall guard"), ("WALL PROTECTION", "CRASH RAIL", "BUMPER GUARD", "WALL GUARD", "HANDRAIL/BUMPER", "IMPACT RESISTANT"), False),
    ("marker board", "10", ("marker board", "markerboard", "whiteboard", "white board", "dry erase board"), ("MARKER BOARD", "MARKERBOARD", "WHITEBOARD", "WHITE BOARD", "DRY ERASE", "DRY-ERASE", "MB"), True),
    ("tack board", "10", ("tack board", "tackboard", "bulletin board", "cork board"), ("TACK BOARD", "TACKBOARD", "BULLETIN BOARD", "CORK BOARD", "CORKBOARD", "TB"), True),
    ("locker", "10", ("locker", "lockers"), ("LOCKER", "LOCKERS", "METAL LOCKER", "LKR"), True),
    ("signage", "10", ("signage", "room sign", "ada sign", "tactile sign", "sign"), ("SIGNAGE", "SIGN", "ROOM SIGN", "ADA SIGN", "TACTILE SIGN", "ROOM IDENTIFICATION", "BRAILLE"), True),
    ("flagpole", "10", ("flagpole", "flag pole"), ("FLAGPOLE", "FLAG POLE"), True),
    # ── 11 / 12 / 14 equipment, furnishings, conveying ──
    ("food service equipment", "11", ("kitchen equipment", "food service equipment", "foodservice equipment"), ("FOOD SERVICE EQUIPMENT", "FOODSERVICE", "FOOD SERVICE", "KITCHEN EQUIPMENT", "FSE"), False),
    ("projection screen", "11", ("projection screen", "projector screen"), ("PROJECTION SCREEN", "PROJECTOR SCREEN", "MOTORIZED SCREEN", "SCREEN"), True),
    ("athletic equipment", "11", ("athletic equipment", "sports equipment", "gym equipment", "gymnasium equipment", "athletic gear", "recreation equipment"), ("BATTING CAGE", "BATTING CAGES", "BASKETBALL GOAL", "BASKETBALL BACKSTOP", "BACKSTOP", "DIVIDER CURTAIN", "GYM DIVIDER", "VOLLEYBALL", "SCOREBOARD", "WALL PAD", "WALL PADDING", "WALL PADS", "CLIMBING WALL", "SAND PIT", "PITCHING MOUND", "NETTING", "BLEACHERS", "TELESCOPING STANDS", "WRESTLING MAT", "GYMNASTIC", "SPORTS FLOOR"), False),
    ("dock leveler", "11", ("dock leveler", "dock leveller", "loading dock leveler"), ("DOCK LEVELER", "DOCK LEVELLER", "LEVELER", "DOCK BUMPER"), True),
    ("window treatment", "12", ("window treatment", "blinds", "window blinds", "roller shade", "window shade", "shades"), ("WINDOW TREATMENT", "BLIND", "BLINDS", "ROLLER SHADE", "WINDOW SHADE", "SHADE", "MINI-BLIND", "MINIBLIND"), False),
    ("entrance mat", "12", ("entrance mat", "walk-off mat", "walk off mat", "floor mat", "entry mat", "recessed mat"), ("ENTRANCE MAT", "WALK-OFF", "WALK OFF", "WALKOFF", "ENTRY MAT", "FLOOR MAT", "RECESSED MAT", "ENTRANCE GRILLE", "FOOT GRILLE"), False),
    ("elevator", "14", ("elevator", "lift"), ("ELEVATOR", "ELEV", "ELEV.", "HYDRAULIC ELEVATOR", "TRACTION ELEVATOR", "LIFT"), True),
    # ── 21 fire suppression ──
    ("sprinkler head", "21", ("sprinkler head", "sprinkler heads", "fire sprinkler head"), ("SPRINKLER HEAD", "SPRINKLER", "PENDENT", "UPRIGHT", "SIDEWALL", "CONCEALED HEAD", "SPK", "SPRK"), True),
    ("fire department connection", "21", ("fire department connection", "fdc", "siamese connection", "siamese"), ("FIRE DEPARTMENT CONNECTION", "FDC", "F.D.C.", "SIAMESE"), True),
    ("fire riser", "21", ("fire riser", "sprinkler riser", "fire sprinkler riser", "riser"), ("FIRE RISER", "SPRINKLER RISER", "RISER", "ALARM VALVE", "ALARM CHECK VALVE", "FIRE SERVICE ENTRY"), True),
    ("post indicator valve", "21", ("post indicator valve", "piv"), ("POST INDICATOR VALVE", "PIV", "P.I.V."), True),
    ("standpipe", "21", ("standpipe", "stand pipe", "hose valve", "hose connection"), ("STANDPIPE", "STAND PIPE", "HOSE VALVE", "FIRE HOSE VALVE", "FHV", "HOSE CONNECTION"), True),
    # ── 22 plumbing ──
    ("invert elevation", "22", ("invert elevation", "invert", "inverts", "pipe invert", "flow line", "flowline"), ("INVERT", "INV.", "INV", "I.E.", "IE", "INVERT ELEVATION", "INVERT ELEV", "FL", "FLOW LINE", "FLOWLINE"), False),
    ("heat trace", "22", ("heat trace", "heat tracing", "heat traced", "heat tape", "pipe heating cable", "self-regulating cable", "self regulating cable", "electric heat trace"), ("HEAT TRACE", "HEAT TRACED", "HEAT TRACING", "HEAT TAPE", "SELF-REGULATING CABLE", "SELF REGULATING CABLE", "SELF-REGULATING HEAT", "HEATING CABLE", "PIPE-HEATING CABLE", "ELECTRIC TRACE"), False),
    ("freeze protection", "22", ("freeze protection", "freeze-protection", "frost protection", "freeze protect"), ("FREEZE PROTECTION", "HEAT TRACE", "HEAT TRACED", "HEAT TRACING", "HEAT TAPE", "SELF-REGULATING CABLE", "SELF REGULATING CABLE", "SELF-REGULATING HEAT", "HEATING CABLE", "ELECTRIC TRACE", "PIPE INSULATION", "FREEZE-PROOF", "FREEZEPROOF", "NON-FREEZE"), False),
    ("backflow preventer", "22", ("backflow", "backflow preventer", "backflow prevention", "backflow device", "backflow assembly", "rpz", "reduced pressure zone", "double check valve", "dcva"), ("BACKFLOW", "BACKFLOW PREVENTER", "BACK FLOW", "REDUCED PRESSURE", "REDUCED PRESSURE ZONE", "RPZ", "RPBP", "RPBA", "RPDA", "RP ASSEMBLY", "DOUBLE CHECK", "DOUBLE CHECK VALVE", "DCVA", "DCDA", "BFP", "B.F.P.", "VACUUM BREAKER", "PRESSURE VACUUM BREAKER"), True),
    ("hose bibb", "22", ("hose bibb", "hose bib", "hose bibbs", "hose spigot", "spigot", "hose faucet", "outdoor faucet"), ("HOSE BIBB", "HOSE BIB", "HB", "H.B.", "WALL HYDRANT", "SILLCOCK", "SILL COCK", "HOSE FAUCET"), True),
    ("wall hydrant", "22", ("wall hydrant", "frost-free hydrant", "frost free hydrant", "freezeproof hydrant", "non-freeze hydrant"), ("WALL HYDRANT", "NON-FREEZE", "NONFREEZE", "FREEZEPROOF", "FREEZE-PROOF", "FROST-FREE", "FROST FREE", "FROSTPROOF", "HOSE BIBB", "HB", "NFWH"), True),
    ("cleanout", "22", ("cleanout", "clean out", "clean-out", "cleanouts"), ("CLEANOUT", "CLEAN OUT", "CLEAN-OUT", "CO", "C.O.", "FCO", "WCO", "GCO", "DCO", "ECO", "FLOOR CLEANOUT", "WALL CLEANOUT", "GRADE CLEANOUT", "TWO-WAY CLEANOUT", "DOUBLE CLEANOUT"), True),
    ("electric water cooler", "22", ("electric water cooler", "water cooler", "drinking fountain", "water fountain", "bottle filler", "bottle filling station", "ewc"), ("ELECTRIC WATER COOLER", "WATER COOLER", "EWC", "E.W.C.", "DRINKING FOUNTAIN", "DF", "D.F.", "BOTTLE FILLER", "BOTTLE FILLING", "WATER FOUNTAIN", "HI-LO", "HI/LO"), True),
    ("floor drain", "22", ("floor drain", "floor drains"), ("FLOOR DRAIN", "FD", "F.D.", "FLR DR", "FLR. DR."), True),
    ("floor sink", "22", ("floor sink", "floor sinks", "indirect waste receptor"), ("FLOOR SINK", "FS", "F.S.", "FLR SINK", "INDIRECT WASTE RECEPTOR"), True),
    ("roof drain", "22", ("roof drain", "roof drains"), ("ROOF DRAIN", "RD", "R.D.", "PRIMARY ROOF DRAIN"), True),
    ("overflow drain", "22", ("overflow drain", "overflow roof drain", "secondary roof drain", "secondary drain", "emergency overflow"), ("OVERFLOW DRAIN", "OVERFLOW ROOF DRAIN", "OD", "O.D.", "ORD", "SECONDARY DRAIN", "SECONDARY ROOF DRAIN", "EMERGENCY OVERFLOW", "OVERFLOW SCUPPER"), True),
    ("trench drain", "22", ("trench drain", "channel drain", "slot drain", "strip drain"), ("TRENCH DRAIN", "CHANNEL DRAIN", "SLOT DRAIN", "STRIP DRAIN", "TD"), True),
    ("water heater", "22", ("water heater", "hot water heater", "domestic water heater", "tankless water heater"), ("WATER HEATER", "EWH", "GWH", "DWH", "IWH", "TANKLESS", "HOT WATER HEATER", "DOMESTIC WATER HEATER", "INSTANTANEOUS WATER HEATER"), True),
    ("mop sink", "22", ("mop sink", "mop basin", "service sink", "janitor sink", "utility sink", "mop receptor"), ("MOP SINK", "MOP BASIN", "MOP RECEPTOR", "SERVICE SINK", "JANITOR SINK", "JANITOR'S SINK", "UTILITY SINK", "MS", "MB"), True),
    ("eyewash", "22", ("eyewash", "eye wash", "eyewash station", "emergency eyewash"), ("EYEWASH", "EYE WASH", "EYE/FACE WASH", "EW", "E.W.", "EEW", "EMERGENCY EYEWASH"), True),
    ("emergency shower", "22", ("emergency shower", "safety shower", "drench shower", "combination shower"), ("EMERGENCY SHOWER", "SAFETY SHOWER", "DRENCH SHOWER", "COMBINATION SHOWER", "COMBINATION EMERGENCY", "SHOWER/EYEWASH"), True),
    ("grease interceptor", "22", ("grease interceptor", "grease trap"), ("GREASE INTERCEPTOR", "GREASE TRAP", "GI", "G.I.", "GT", "HYDROMECHANICAL GREASE"), True),
    ("oil separator", "22", ("oil separator", "oil water separator", "oil/water separator", "oil interceptor", "sand oil interceptor", "sand interceptor"), ("OIL SEPARATOR", "OIL WATER SEPARATOR", "OIL/WATER SEPARATOR", "OWS", "OIL INTERCEPTOR", "SAND/OIL", "SAND OIL", "SAND INTERCEPTOR", "TRIPLE BASIN"), True),
    ("water meter", "22", ("water meter", "meter"), ("WATER METER", "WM", "W.M.", "METER", "METER PIT", "METER VAULT"), True),
    ("shutoff valve", "22", ("shutoff valve", "shut-off valve", "shut off valve", "isolation valve", "ball valve", "gate valve"), ("SHUTOFF VALVE", "SHUT-OFF VALVE", "SHUT OFF VALVE", "ISOLATION VALVE", "BALL VALVE", "GATE VALVE", "SOV", "BV", "GV"), True),
    ("pressure reducing valve", "22", ("pressure reducing valve", "pressure regulator", "prv", "pressure reducer"), ("PRESSURE REDUCING VALVE", "PRESSURE REDUCING", "PRESSURE REGULATOR", "PRV", "P.R.V.", "PRESSURE REGULATING"), True),
    ("thermostatic mixing valve", "22", ("mixing valve", "thermostatic mixing valve", "tempering valve", "tmv"), ("THERMOSTATIC MIXING VALVE", "MIXING VALVE", "TMV", "T.M.V.", "TEMPERING VALVE", "MASTER MIXING", "ASSE 1070", "ASSE 1017"), True),
    ("expansion tank", "22", ("expansion tank", "thermal expansion tank"), ("EXPANSION TANK", "EXP TANK", "EXP. TANK", "THERMAL EXPANSION TANK", "ET"), True),
    ("recirculation pump", "22", ("recirculation pump", "recirc pump", "circulating pump", "circulator", "hot water return pump"), ("RECIRCULATION PUMP", "RECIRC PUMP", "RECIRCULATING PUMP", "CIRCULATING PUMP", "CIRCULATOR", "HWRP", "HWCP", "CP"), True),
    ("trap primer", "22", ("trap primer", "trap seal primer", "trap seal"), ("TRAP PRIMER", "TRAP SEAL PRIMER", "TRAP SEAL", "PRIMER VALVE", "TSP"), True),
    ("vent through roof", "22", ("vent through roof", "vent thru roof", "roof vent", "plumbing vent", "vtr"), ("VTR", "V.T.R.", "VENT THRU ROOF", "VENT THROUGH ROOF", "VENT THRU RF"), True),
    ("sanitary sewer", "22", ("sanitary sewer", "sanitary line", "sewer line", "sanitary piping", "waste line", "sewer"), ("SANITARY SEWER", "SANITARY", "SAN", "SAN.", "SAN SEWER", "SANITARY SERVICE", "SEWER", "SEWER SERVICE", "WASTE"), False),
    ("storm sewer", "33", ("storm sewer", "storm drain", "storm line", "storm piping", "storm drainage"), ("STORM SEWER", "STORM DRAIN", "STORM", "STM", "STM.", "STORM PIPE", "STORM DRAINAGE"), False),
    ("domestic water", "22", ("domestic water", "potable water", "water line", "water piping", "water supply"), ("DOMESTIC WATER", "DOMESTIC COLD WATER", "DOMESTIC HOT WATER", "DCW", "DHW", "DHWR", "POTABLE WATER", "COLD WATER", "HOT WATER", "WATER SERVICE", "WATER LINE"), False),
    ("natural gas", "22", ("natural gas", "gas piping", "gas line", "gas pipe", "gas service"), ("NATURAL GAS", "NAT GAS", "NAT. GAS", "GAS PIPING", "GAS PIPE", "GAS LINE", "GAS SERVICE", "GAS METER", "NG"), False),
    ("pipe insulation", "22", ("pipe insulation", "pipe covering", "piping insulation"), ("PIPE INSULATION", "PIPING INSULATION", "PIPE COVERING", "INSULATION JACKET", "INSULATED PIPING"), False),
    # ── 23 HVAC ──
    ("demand control ventilation", "23", ("demand control ventilation", "demand-controlled ventilation", "demand controlled ventilation", "dcv", "ventilation control"), ("DEMAND CONTROL", "DEMAND-CONTROL", "DEMAND CONTROLLED", "DCV", "CO2 SENSOR", "CO2 SENSORS", "CO2 CONTROL", "CARBON DIOXIDE", "CO2 SETPOINT"), False),
    ("air handling unit", "23", ("air handler", "air handling unit", "ahu"), ("AIR HANDLING UNIT", "AIR HANDLER", "AHU", "A.H.U."), True),
    ("fan coil unit", "23", ("fan coil", "fan coil unit", "fcu"), ("FAN COIL", "FAN COIL UNIT", "FCU", "F.C.U."), True),
    ("vav box", "23", ("vav box", "vav", "variable air volume", "terminal unit", "vav terminal"), ("VAV", "V.A.V.", "VARIABLE AIR VOLUME", "TERMINAL UNIT", "VAV BOX", "FPVAV", "FPB"), True),
    ("unit heater", "23", ("unit heater", "cabinet unit heater", "wall heater", "space heater"), ("UNIT HEATER", "UH", "U.H.", "CUH", "CABINET UNIT HEATER", "CABINET HEATER", "WALL HEATER", "EUH"), True),
    ("condensing unit", "23", ("condensing unit", "condenser", "outdoor unit"), ("CONDENSING UNIT", "CONDENSER", "ACCU", "CU", "C.U.", "OUTDOOR UNIT", "ODU"), True),
    ("split system", "23", ("split system", "mini-split", "mini split", "ductless split", "ductless"), ("SPLIT SYSTEM", "MINI-SPLIT", "MINI SPLIT", "MINISPLIT", "DUCTLESS", "DUCTLESS SPLIT", "INDOOR UNIT", "IDU"), True),
    ("heat pump", "23", ("heat pump", "heat pumps"), ("HEAT PUMP", "WSHP", "ASHP", "GSHP", "WATER SOURCE HEAT PUMP"), True),
    ("thermostat", "23", ("thermostat", "t-stat", "tstat", "temperature sensor"), ("THERMOSTAT", "T-STAT", "TSTAT", "T'STAT", "TEMPERATURE SENSOR", "TEMP SENSOR", "SPACE SENSOR"), True),
    ("fire damper", "23", ("fire damper", "smoke damper", "fire smoke damper", "fire/smoke damper", "combination fire smoke damper"), ("FIRE DAMPER", "SMOKE DAMPER", "FIRE/SMOKE DAMPER", "FIRE SMOKE DAMPER", "COMBINATION FIRE/SMOKE", "FSD", "F/SD", "FD/SD"), True),
    ("volume damper", "23", ("volume damper", "balancing damper", "manual volume damper", "manual damper"), ("VOLUME DAMPER", "BALANCING DAMPER", "MANUAL VOLUME DAMPER", "MANUAL DAMPER", "MVD", "VD", "BD"), True),
    ("duct insulation", "23", ("duct insulation", "duct wrap", "duct liner", "duct lining", "insulated duct"), ("DUCT INSULATION", "DUCT WRAP", "DUCTWRAP", "DUCT LINER", "DUCT LINING", "INSULATED DUCT", "EXTERNALLY INSULATED", "INTERNALLY LINED", "ACOUSTICALLY LINED"), False),
    ("flexible duct", "23", ("flex duct", "flexible duct", "flex"), ("FLEX DUCT", "FLEXIBLE DUCT", "FLEX", "FLEX. DUCT"), False),
    ("condensate drain", "23", ("condensate", "condensate drain", "condensate line", "condensate piping"), ("CONDENSATE", "CONDENSATE DRAIN", "COND DRAIN", "COND. DRAIN", "CONDENSATE PIPING", "CONDENSATE LINE", "CD", "AC CONDENSATE"), False),
    ("refrigerant piping", "23", ("refrigerant piping", "refrigerant line", "refrigerant lines", "line set", "lineset"), ("REFRIGERANT", "REFRIGERANT PIPING", "REFRIGERANT LINE", "REF PIPING", "LINE SET", "LINESET", "SUCTION LINE", "LIQUID LINE", "RS/RL", "RL/RS"), False),
    ("energy recovery ventilator", "23", ("energy recovery ventilator", "energy recovery unit", "erv", "hrv", "heat recovery ventilator"), ("ENERGY RECOVERY", "ERV", "E.R.V.", "ERU", "HRV", "HEAT RECOVERY", "DOAS"), True),
    ("kitchen hood", "23", ("kitchen hood", "exhaust hood", "range hood", "type i hood", "type ii hood", "hood"), ("KITCHEN HOOD", "EXHAUST HOOD", "RANGE HOOD", "TYPE I HOOD", "TYPE II HOOD", "TYPE 1 HOOD", "TYPE 2 HOOD", "HOOD"), True),
    ("make-up air unit", "23", ("make-up air", "makeup air", "make up air", "make-up air unit", "mau"), ("MAKE-UP AIR", "MAKEUP AIR", "MAKE UP AIR", "MAU", "MUA", "M.A.U."), True),
    ("building automation", "23", ("building automation", "controls", "bas", "bms", "ddc controls", "energy management system"), ("BUILDING AUTOMATION", "BAS", "BMS", "DDC", "EMS", "ENERGY MANAGEMENT", "BUILDING MANAGEMENT", "TEMPERATURE CONTROLS", "CONTROLS CONTRACTOR"), False),
    ("ductwork", "23", ("ductwork", "duct work", "ducts", "duct"), ("DUCTWORK", "DUCT WORK", "DUCT", "SUPPLY DUCT", "RETURN DUCT", "EXHAUST DUCT", "SPIRAL DUCT"), False),
    # ── 26 electrical ──
    ("exit sign", "26", ("exit sign", "exit signs", "exit light", "exit fixture"), ("EXIT SIGN", "EXIT", "EXIT LIGHT", "EXIT FIXTURE", "EX SIGN", "COMBO EXIT", "EXIT/EMERGENCY", "EXIT/EM"), True),
    ("emergency light", "26", ("emergency light", "emergency lighting", "emergency fixture", "egress lighting", "battery pack", "emergency battery"), ("EMERGENCY LIGHT", "EMERGENCY LIGHTING", "EMERGENCY FIXTURE", "EM", "EMER", "EMERG.", "EM BATTERY", "EMERGENCY BATTERY", "BATTERY PACK", "BATTERY UNIT", "EGRESS LIGHT", "NIGHT LIGHT", "NL"), True),
    ("occupancy sensor", "26", ("occupancy sensor", "occupancy sensors", "motion sensor", "vacancy sensor", "occ sensor", "motion detector"), ("OCCUPANCY SENSOR", "OCC SENSOR", "OCC. SENSOR", "OS", "VACANCY SENSOR", "VS", "MOTION SENSOR", "CEILING SENSOR", "WALL SENSOR", "DUAL TECHNOLOGY", "PIR SENSOR", "OCCUPANCY/VACANCY"), True),
    ("daylight sensor", "26", ("daylight sensor", "photosensor", "photo sensor", "photocell", "daylight harvesting"), ("DAYLIGHT SENSOR", "PHOTOSENSOR", "PHOTO SENSOR", "PHOTOCELL", "PHOTO CELL", "DAYLIGHT HARVESTING", "DAYLIGHTING SENSOR"), True),
    ("dimmer", "26", ("dimmer", "dimming switch", "dimmer switch"), ("DIMMER", "DIMMING", "DIMMER SWITCH", "0-10V", "SLIDE DIMMER"), True),
    ("panelboard", "26", ("panelboard", "electrical panel", "breaker panel", "load center", "panel board"), ("PANELBOARD", "PANEL BOARD", "PNL", "PNL.", "LOAD CENTER", "LOADCENTER", "BREAKER PANEL", "DISTRIBUTION PANEL"), True),
    ("disconnect", "26", ("disconnect", "disconnect switch", "safety switch", "fused disconnect", "non-fused disconnect"), ("DISCONNECT", "DISC.", "DISC SW", "DISCONNECT SWITCH", "SAFETY SWITCH", "FUSED DISCONNECT", "NON-FUSED", "NFD", "FD SW"), True),
    ("transformer", "26", ("transformer", "xfmr"), ("TRANSFORMER", "XFMR", "XFRMR", "XFMR.", "TRANS."), True),
    ("generator", "26", ("generator", "emergency generator", "standby generator", "backup generator", "genset"), ("GENERATOR", "GEN", "GEN.", "GENSET", "EMERGENCY GENERATOR", "STANDBY GENERATOR", "ENGINE GENERATOR"), True),
    ("transfer switch", "26", ("transfer switch", "automatic transfer switch", "ats"), ("TRANSFER SWITCH", "AUTOMATIC TRANSFER", "ATS", "A.T.S.", "MTS", "MANUAL TRANSFER"), True),
    ("conduit", "26", ("conduit", "raceway"), ("CONDUIT", "RACEWAY", "EMT", "RGS", "IMC", "PVC CONDUIT", "FLEXIBLE METAL CONDUIT", "FMC", "LFMC", "C."), False),
    ("grounding", "26", ("grounding", "ground rod", "grounding electrode", "bonding"), ("GROUNDING", "GROUND ROD", "GROUNDING ELECTRODE", "GEC", "GROUND BAR", "TGB", "TMGB", "BONDING", "GROUND"), False),
    ("junction box", "26", ("junction box", "j-box", "jbox", "pull box"), ("JUNCTION BOX", "J-BOX", "JBOX", "J.B.", "JB", "PULL BOX", "PB"), True),
    ("floor box", "26", ("floor box", "floor outlet", "poke-thru", "poke through", "poke thru"), ("FLOOR BOX", "FLOOR OUTLET", "POKE-THRU", "POKE THRU", "POKE-THROUGH", "POKE THROUGH", "FB"), True),
    ("gfci receptacle", "26", ("gfci", "gfi", "ground fault", "gfci receptacle", "gfci outlet"), ("GFCI", "GFI", "G.F.I.", "G.F.C.I.", "GROUND FAULT", "GROUND-FAULT", "GF"), True),
    ("weatherproof receptacle", "26", ("weatherproof receptacle", "weatherproof outlet", "outdoor receptacle", "exterior receptacle", "weatherproof"), ("WEATHERPROOF", "WP", "W.P.", "WEATHER RESISTANT", "WR", "IN-USE COVER", "IN USE COVER", "WHILE-IN-USE"), True),
    ("electrical service", "26", ("electrical service", "electric service", "service entrance", "main service", "switchboard", "main distribution"), ("SERVICE ENTRANCE", "MAIN SERVICE", "ELECTRICAL SERVICE", "ELECTRIC SERVICE", "UTILITY SERVICE", "SWITCHBOARD", "SWBD", "MDP", "MSB", "MAIN DISTRIBUTION", "SERVICE EQUIPMENT"), False),
    ("lighting control", "26", ("lighting control", "lighting controls", "lighting control panel", "relay panel", "lighting contactor"), ("LIGHTING CONTROL", "LCP", "RELAY PANEL", "LIGHTING CONTACTOR", "LIGHTING RELAY", "ROOM CONTROLLER", "NETWORK LIGHTING"), True),
    ("surge protection", "26", ("surge protection", "surge protector", "surge protective device", "spd", "tvss"), ("SURGE PROTECTION", "SURGE PROTECTIVE", "SURGE PROTECTOR", "SPD", "TVSS", "SURGE SUPPRESSION"), True),
    ("ev charger", "26", ("ev charger", "ev charging", "electric vehicle charger", "charging station", "evse"), ("EV CHARGER", "EV CHARGING", "EVSE", "ELECTRIC VEHICLE", "EV STATION", "CHARGING STATION"), True),
    ("solar", "26", ("solar", "solar panels", "photovoltaic", "pv system", "solar array"), ("PHOTOVOLTAIC", "SOLAR", "PV", "P.V.", "SOLAR PANEL", "SOLAR ARRAY", "SOLAR MODULE", "PV MODULE"), False),
    ("site lighting", "26", ("light pole", "site lighting", "parking lot light", "pole light", "area light", "site light", "pole"), ("LIGHT POLE", "POLE", "POLE BASE", "POLE LIGHT", "POLE MOUNTED", "SITE LIGHT", "SITE LIGHTING", "PARKING LOT LIGHT", "AREA LIGHT"), True),
    ("light switch", "26", ("light switch", "wall switch", "switches", "switch"), ("SWITCH", "TOGGLE SWITCH", "WALL SWITCH", "LIGHT SWITCH", "3-WAY", "3 WAY", "4-WAY"), True),
    # ── 27 communications / 28 electronic safety ──
    ("data outlet", "27", ("data outlet", "data drop", "data jack", "data port", "voice data outlet", "telecom outlet", "network jack", "communication outlet"), ("DATA OUTLET", "DATA DROP", "DATA JACK", "DATA PORT", "VOICE/DATA", "VOICE DATA", "TEL/DATA", "TELE/DATA", "TELECOM OUTLET", "COMMUNICATION OUTLET", "COMMUNICATIONS OUTLET", "NETWORK JACK", "CAT 6", "CAT6"), True),
    ("wireless access point", "27", ("wireless access point", "access point", "wifi", "wi-fi", "wap"), ("WIRELESS ACCESS POINT", "WAP", "W.A.P.", "WIFI", "WI-FI", "WIRELESS AP"), True),
    ("telecom pathway", "27", ("telecom pathway", "telecommunications pathway", "communications pathway", "data pathway", "cabling pathway", "fiber pathway", "telecom conduit", "data conduit"), ("INNERDUCT", "INNER DUCT", "INNER-DUCT", "TELECOM CONDUIT", "COMMUNICATIONS CONDUIT", "DATA CONDUIT", "PATHWAY", "PULL STRING", "PULL BOX", "CONDUIT SLEEVE"), False),
    ("cable tray", "27", ("cable tray", "ladder tray", "basket tray", "wire basket"), ("CABLE TRAY", "LADDER TRAY", "BASKET TRAY", "WIRE BASKET"), False),
    ("j-hook", "27", ("j-hook", "j hook", "jhook", "cable hanger", "cable hook", "non-continuous cable support"), ("J-HOOK", "J HOOK", "JHOOK", "CABLE HANGER", "CABLE HOOK", "CABLE SUPPORT", "BRIDLE RING", "NON-CONTINUOUS CABLE SUPPORT"), True),
    ("security camera", "28", ("security camera", "camera", "cctv", "surveillance camera", "video surveillance"), ("SECURITY CAMERA", "CAMERA", "CCTV", "C.C.T.V.", "SURVEILLANCE", "IP CAMERA", "VIDEO SURVEILLANCE"), True),
    ("intercom", "27", ("intercom", "paging", "public address", "pa system"), ("INTERCOM", "PAGING", "PUBLIC ADDRESS", "PA SYSTEM", "P.A.", "PAGING SPEAKER"), True),
    ("nurse call", "27", ("nurse call", "emergency call", "pull cord", "staff call"), ("NURSE CALL", "EMERGENCY CALL", "PULL CORD", "STAFF CALL", "CALL STATION", "DOME LIGHT"), True),
    ("telephone backboard", "27", ("telephone backboard", "plywood backboard", "telecom backboard", "backboard"), ("TELEPHONE BACKBOARD", "TELEPHONE BOARD", "PLYWOOD BACKBOARD", "TELECOM BACKBOARD", "TBB", "BACKBOARD"), True),
    ("fire alarm", "28", ("fire alarm", "fire alarm system", "facp", "fire alarm panel"), ("FIRE ALARM", "FACP", "F.A.C.P.", "FA", "F.A.", "FIRE ALARM CONTROL", "FAAP", "ANNUNCIATOR", "FAA"), False),
    ("smoke detector", "28", ("smoke detector", "smoke detectors", "smoke alarm", "duct detector", "duct smoke detector"), ("SMOKE DETECTOR", "SMOKE DET", "SMOKE DET.", "SMK DET", "SMOKE ALARM", "DUCT DETECTOR", "DUCT SMOKE", "DUCT DET"), True),
    ("pull station", "28", ("pull station", "manual pull station", "fire alarm pull station", "manual station"), ("PULL STATION", "MANUAL PULL", "MANUAL STATION", "MPS", "FAPS"), True),
    ("horn strobe", "28", ("horn strobe", "horn/strobe", "strobe", "notification device", "notification appliance", "speaker strobe"), ("HORN/STROBE", "HORN STROBE", "HORN-STROBE", "STROBE", "H/S", "SPEAKER/STROBE", "SPEAKER STROBE", "NOTIFICATION APPLIANCE", "NOTIFICATION DEVICE", "VISUAL ALARM"), True),
    ("heat detector", "28", ("heat detector", "heat detectors", "rate of rise detector"), ("HEAT DETECTOR", "HEAT DET", "HEAT DET.", "RATE OF RISE", "RATE-OF-RISE", "FIXED TEMPERATURE"), True),
    ("carbon monoxide detector", "28", ("carbon monoxide detector", "co detector", "co sensor", "carbon monoxide alarm"), ("CARBON MONOXIDE", "CO DETECTOR", "CO DET", "CO SENSOR", "CO ALARM", "CO/SMOKE"), True),
    ("access control", "28", ("access control", "card reader", "card access", "badge reader", "prox reader", "electric strike", "mag lock"), ("ACCESS CONTROL", "CARD READER", "CARD ACCESS", "BADGE READER", "PROX READER", "PROXIMITY READER", "ELECTRIC STRIKE", "ELEC. STRIKE", "MAGLOCK", "MAG LOCK", "MAGNETIC LOCK", "REX", "ACS"), True),
    ("intrusion detection", "28", ("intrusion detection", "security alarm", "burglar alarm", "intrusion alarm", "door contact"), ("INTRUSION", "SECURITY ALARM", "BURGLAR ALARM", "INTRUSION DETECTION", "DOOR CONTACT", "GLASS BREAK", "KEYPAD"), True),
    # ── 31 earthwork ──
    ("earthwork", "31", ("earthwork", "cut and fill", "cut/fill", "mass grading", "excavation"), ("EARTHWORK", "CUT AND FILL", "CUT/FILL", "CUT & FILL", "EXCAVATION", "EXCAVATE", "MASS GRADING", "GRADING"), False),
    ("structural fill", "31", ("structural fill", "engineered fill", "compacted fill", "select fill", "backfill"), ("STRUCTURAL FILL", "ENGINEERED FILL", "COMPACTED FILL", "SELECT FILL", "BACKFILL", "FILL MATERIAL", "BORROW"), False),
    ("termite treatment", "31", ("termite treatment", "termite", "soil treatment", "soil poisoning", "pest control"), ("TERMITE", "SOIL TREATMENT", "SOIL POISON", "TERMITICIDE", "PEST CONTROL"), False),
    ("dewatering", "31", ("dewatering", "dewater"), ("DEWATERING", "DEWATER", "WELLPOINT", "WELL POINT", "SUMP PUMPING"), False),
    ("shoring", "31", ("shoring", "sheet pile", "sheet piling", "trench box", "excavation support"), ("SHORING", "SHEET PILE", "SHEET PILING", "SHEETING", "TRENCH BOX", "EXCAVATION SUPPORT", "SOLDIER PILE"), False),
    ("drilled pier", "31", ("drilled pier", "caisson", "drilled shaft", "pier"), ("DRILLED PIER", "CAISSON", "DRILLED SHAFT", "PIER", "AUGERED PIER"), True),
    ("pile", "31", ("pile", "piling", "piles", "helical pile", "helical pier"), ("PILE", "PILING", "HELICAL PILE", "HELICAL PIER", "HELICAL ANCHOR", "AUGERCAST", "AUGER CAST", "H-PILE", "MICROPILE"), True),
    ("erosion control", "31", ("erosion control", "sediment control", "silt fence", "swppp", "inlet protection"), ("EROSION CONTROL", "SEDIMENT CONTROL", "SILT FENCE", "SEDIMENT FENCE", "SILT SOCK", "FILTER SOCK", "INLET PROTECTION", "CONSTRUCTION ENTRANCE", "SWPPP", "EROSION CONTROL MAT", "STRAW WATTLE", "WATTLE"), False),
    ("geotextile", "31", ("geotextile", "filter fabric", "geogrid", "stabilization fabric", "landscape fabric"), ("GEOTEXTILE", "FILTER FABRIC", "GEOGRID", "STABILIZATION FABRIC", "SEPARATION FABRIC", "GEO-TEXTILE", "LANDSCAPE FABRIC", "WEED BARRIER"), False),
    # ── 32 exterior improvements ──
    ("asphalt paving", "32", ("asphalt", "asphalt paving", "asphalt pavement", "blacktop", "bituminous paving", "hot mix"), ("ASPHALT", "ASPHALTIC", "ASPH", "ASPH.", "HMA", "HOT MIX", "BITUMINOUS", "AC PAVEMENT", "A.C. PAVING", "ACP", "BLACKTOP"), False),
    ("concrete paving", "32", ("concrete paving", "concrete pavement", "rigid pavement", "concrete drive"), ("CONCRETE PAVING", "CONCRETE PAVEMENT", "CONC. PAVEMENT", "CONC PAVING", "PCC", "P.C.C.", "RIGID PAVEMENT", "HEAVY DUTY CONCRETE"), False),
    ("sidewalk", "32", ("sidewalk", "concrete walk", "walkway"), ("SIDEWALK", "CONCRETE WALK", "CONC. WALK", "CONC WALK", "WALKWAY", "WALK"), False),
    ("curb and gutter", "32", ("curb and gutter", "curb & gutter", "curb", "curbing"), ("CURB AND GUTTER", "CURB & GUTTER", "C&G", "C & G", "CURB", "CURBING", "VERTICAL CURB", "ROLL CURB", "HEADER CURB"), False),
    ("pavement marking", "32", ("striping", "pavement marking", "pavement striping", "parking striping", "parking stripes", "stripe"), ("STRIPING", "STRIPE", "PAVEMENT MARKING", "PAVEMENT STRIPING", "PAINTED STRIPE", "PARKING STRIPE", "TRAFFIC PAINT", "THERMOPLASTIC"), False),
    ("wheel stop", "32", ("wheel stop", "parking bumper", "car stop", "parking block", "parking stop"), ("WHEEL STOP", "WHEELSTOP", "PARKING BUMPER", "CAR STOP", "PARKING BLOCK", "PARKING STOP", "TIRE STOP"), True),
    ("detectable warning", "32", ("detectable warning", "truncated domes", "truncated dome", "tactile warning"), ("DETECTABLE WARNING", "TRUNCATED DOME", "TACTILE WARNING", "DWS", "DETECTABLE WARNING SURFACE"), True),
    ("curb ramp", "32", ("curb ramp", "ada ramp", "handicap ramp", "accessible ramp", "curb cut"), ("CURB RAMP", "ADA RAMP", "HC RAMP", "H.C. RAMP", "HANDICAP RAMP", "ACCESSIBLE RAMP", "CURB CUT", "PEDESTRIAN RAMP"), True),
    ("fence", "32", ("fence", "fencing", "chain link", "chain-link fence"), ("FENCE", "FENCING", "CHAIN LINK", "CHAIN-LINK", "CHAINLINK", "CLF", "ORNAMENTAL FENCE", "PRIVACY FENCE"), False),
    ("turf", "32", ("sod", "seeding", "grass", "lawn", "turf", "hydroseed"), ("SOD", "SEED", "SEEDING", "HYDROSEED", "HYDRO-SEED", "TURF", "LAWN", "GRASS"), False),
    ("topsoil", "32", ("topsoil", "top soil", "planting soil"), ("TOPSOIL", "TOP SOIL", "PLANTING SOIL", "PLANTING MIX"), False),
    ("mulch", "32", ("mulch",), ("MULCH", "SHREDDED BARK", "HARDWOOD MULCH", "PINE STRAW"), False),
    ("irrigation", "32", ("irrigation", "irrigation system", "lawn sprinklers", "drip irrigation"), ("IRRIGATION", "IRR.", "DRIP LINE", "DRIPLINE", "SPRAY HEAD", "ROTOR", "IRRIGATION CONTROLLER"), False),
    ("retaining wall", "32", ("retaining wall", "retaining walls", "segmental retaining wall", "seat wall"), ("RETAINING WALL", "RET. WALL", "RET WALL", "SEGMENTAL RETAINING", "SRW", "MSE WALL", "MODULAR BLOCK WALL"), False),
    ("site furnishings", "32", ("site furnishings", "bench", "benches", "trash receptacle", "bike rack", "picnic table"), ("SITE FURNISHING", "BENCH", "TRASH RECEPTACLE", "LITTER RECEPTACLE", "BIKE RACK", "BICYCLE RACK", "PICNIC TABLE"), True),
    # ── 33 utilities ──
    ("manhole", "33", ("manhole", "manholes", "man hole", "sewer manhole"), ("MANHOLE", "MAN HOLE", "MH", "M.H.", "SMH", "SSMH", "STMH", "SDMH", "SANITARY MANHOLE", "STORM MANHOLE"), True),
    ("catch basin", "33", ("catch basin", "catch basins", "storm inlet", "curb inlet", "drop inlet", "grate inlet", "inlet"), ("CATCH BASIN", "CB", "C.B.", "STORM INLET", "CURB INLET", "DROP INLET", "GRATE INLET", "INLET", "DI"), True),
    ("area drain", "33", ("area drain", "yard drain", "area drains"), ("AREA DRAIN", "AD", "A.D.", "YARD DRAIN", "YD"), True),
    ("fire hydrant", "33", ("fire hydrant", "hydrant", "fire hydrants"), ("FIRE HYDRANT", "HYDRANT", "FH", "F.H.", "HYD", "HYD.", "HYDRANT ASSEMBLY"), True),
    ("headwall", "33", ("headwall", "head wall", "end section", "flared end section", "endwall"), ("HEADWALL", "HEAD WALL", "ENDWALL", "END WALL", "END SECTION", "FLARED END", "FES"), True),
    ("riprap", "33", ("riprap", "rip rap", "rip-rap", "rock lining"), ("RIPRAP", "RIP RAP", "RIP-RAP", "ROCK RIPRAP", "STONE RIPRAP", "SCOUR STOP"), False),
    ("underdrain", "33", ("underdrain", "under drain", "foundation drain", "french drain", "perforated pipe", "subsurface drain"), ("UNDERDRAIN", "UNDER DRAIN", "FOUNDATION DRAIN", "FRENCH DRAIN", "PERFORATED PIPE", "PERF. PIPE", "PERF PIPE", "SUBSURFACE DRAIN", "FOOTING DRAIN"), False),
    ("aggregate base", "32", ("aggregate base", "base course", "crushed stone", "gravel base", "stone base"), ("AGGREGATE BASE", "AGG. BASE", "AGG BASE", "BASE COURSE", "CRUSHED STONE", "CRUSHED AGGREGATE", "GRAVEL BASE", "STONE BASE", "ABC", "GAB", "DGA"), False),
    ("tapping sleeve", "33", ("tapping sleeve", "tap", "wet tap", "tapping saddle"), ("TAPPING SLEEVE", "TAPPING SADDLE", "TS&V", "WET TAP", "TAP"), True),
    ("detention", "33", ("detention pond", "retention pond", "stormwater detention", "detention", "retention basin", "bioretention"), ("DETENTION", "RETENTION", "DETENTION POND", "RETENTION POND", "DETENTION BASIN", "BIORETENTION", "STORMWATER MANAGEMENT", "UNDERGROUND DETENTION"), False),
    ("lift station", "33", ("lift station", "pump station", "grinder pump", "sewage pump", "ejector pump"), ("LIFT STATION", "PUMP STATION", "GRINDER PUMP", "SEWAGE EJECTOR", "EJECTOR PUMP", "SEWAGE PUMP", "DUPLEX PUMP"), True),
    ("utility pole", "33", ("utility pole", "power pole", "telephone pole"), ("UTILITY POLE", "POWER POLE", "U.P.", "TELEPHONE POLE", "GUY WIRE"), True),
)
# fmt: on

# abbreviations that are also ordinary words: never an ask form, and never matched as a word of a question
_ENGLISH = frozenset("EXIT TAP HOOD FLEX TREAD WALK CURB STORM SEWER WASTE GRID STALL SHADE SHADES SCREEN LIFT METER "
                     "GROUND TEMP CAP GUARD COUNTER CONTROLS RISER LEADER SADDLE TRANSITION REDUCER BACKING EMBED "
                     "STRIPE TAP EPOXY".split())


def _ask_rx(form: str) -> str:
    """A question-side spelling of a concept form: words apart by space or hyphen (or run together); the last word with
    its plural and -ed / -ing forms ("heat trace" → heat traced, heat tracing; "manhole" → manholes)."""
    words = [w for w in re.split(r"[\s\-/]+", form.lower()) if w]
    if not words:
        return ""
    last = words[-1]
    if len(last) >= 5:
        stem = re.sub(r"(?:ing|ed|es|e|s)$", "", last)
        tail = re.escape(stem if len(stem) >= 4 else last) + r"[a-z]*"
    else:
        tail = re.escape(last) + r"(?:s|es|d|ed|ing)?"
    head = r"[\s\-/]*".join(re.escape(w) for w in words[:-1])
    return r"(?<![a-z0-9])" + (head + r"[\s\-/]*" if head else "") + tail + r"(?![a-z0-9])"


@lru_cache(maxsize=1)
def _index() -> list:
    """[(compiled ask regex, n words, concept tuple)], longest forms first (so "fire extinguisher cabinet" wins over
    "fire extinguisher")."""
    rows = []
    for c in CONCEPTS:
        name, _div, ask, printed, _countable = c
        forms = list(dict.fromkeys([name, *ask]))
        for f in forms:
            if f.upper() in _ENGLISH:
                continue
            rx = _ask_rx(f)
            if rx:
                rows.append((re.compile(rx, re.I), len(f), c))
    rows.sort(key=lambda r: -r[1])
    return rows


def find(text: str) -> list[dict]:
    """The concepts a question names, longest spelling first, never two over the same words:
    [{"concept", "said" (as the question spells it, lower case), "span", "printed" (every printed and asked spelling,
    upper case), "division", "countable"}]."""
    s = str(text or "")
    taken: list[tuple[int, int]] = []
    out = []
    for rx, _n, c in _index():
        for m in rx.finditer(s):
            a, b = m.span()
            if any(a < y and x < b for x, y in taken):
                continue
            taken.append((a, b))
            name, div, ask, printed, countable = c
            spellings = list(dict.fromkeys([*(p.upper() for p in printed), *(f.upper() for f in (name, *ask))]))
            said = " ".join(m.group(0).lower().replace("-", " ").split())
            out.append({"concept": name, "said": said, "span": (a, b), "division": div, "countable": countable,
                        "printed": [p for p in spellings if p.lower() != said and p.lower().replace("-", " ") != said]})
    out.sort(key=lambda x: x["span"][0])
    return out


def _count_rx() -> re.Pattern:
    forms = sorted({f for c in CONCEPTS if c[4] for f in (c[0], *c[2]) if f.upper() not in _ENGLISH and len(f) >= 4},
                   key=len, reverse=True)
    return re.compile("|".join(_ask_rx(f) for f in forms), re.I)


COUNT_RX = _count_rx()
