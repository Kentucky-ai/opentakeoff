#!/usr/bin/env python3
"""Build the public demo's project manual (backend/sandbox_assets/demo-specs.pdf).

The demo plan set (sandbox_assets/demo-plans.pdf) has no specification book, so specification questions on the demo had
nothing to read. This manual is written for the demo by OpenTakeoff, in CSI MasterFormat sections, from what the
drawings themselves schedule (finish legend on A621, door and window schedules on A611, plumbing schedules on P6.01,
mechanical schedules on M6.01, the lighting schedule on E6.01). Where the drawings leave a requirement to the
specifications (door hardware sets, wiring methods, installation tolerances), it states ordinary requirements for this
kind of building. It is NOT issued by the project's architect or engineers, and its cover says so.

    python scripts/make_demo_specs.py [out.pdf]
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

TITLE = "BAKER EMERGENCY OPERATIONS CENTER — DEMONSTRATION PROJECT MANUAL"
NOTICE = ("Prepared by OpenTakeoff for its public demonstration project, from the products and requirements scheduled "
          "on the demonstration drawing set. Not issued by the project's architect or engineers; not for bidding or "
          "construction.")

# (number, title, [(article heading, [paragraphs])]) — paragraphs are lettered A., B., ... in order.
SECTIONS = [
    ("01 10 00", "SUMMARY", [
        ("PART 1 - GENERAL", []),
        ("1.1 PROJECT", [
            "Project: Set E Emergency Operations Center, an addition of approximately 3,863 square feet to the existing "
            "County Sheriff's Office, 3410 K Street, Set E City, Oregon.",
            "The work includes a secure vestibule, conference room, main operations room, 911 call center, dispatch "
            "supervisor office, ham radio/communications room, IDF, storage, utilities, two restrooms and a janitor room.",
        ]),
        ("1.2 WORK UNDER OTHER CONTRACTS", [
            "Fire sprinkler and fire alarm systems are deferred submittals, design-build by the Contractor.",
            "Owner-furnished items: window shades are furnished and installed under Section 12 24 13.",
        ]),
        ("1.3 PRECEDENCE", [
            "Where the Drawings and these Specifications conflict, notify the Architect before bids are finalized. "
            "Absent a clarification, price the more stringent requirement.",
        ]),
    ]),
    ("01 25 00", "SUBSTITUTION PROCEDURES", [
        ("PART 1 - GENERAL", []),
        ("1.1 REQUIREMENTS", [
            "Products named as basis of design establish the required quality. Substitution requests are considered "
            "only when received 10 days before bids are due, with a side-by-side comparison of every scheduled attribute.",
            "Substitutions for flooring, wall base, acoustical ceiling and door hardware require physical samples.",
        ]),
    ]),
    ("01 78 39", "PROJECT RECORD DOCUMENTS AND ATTIC STOCK", [
        ("PART 1 - GENERAL", []),
        ("1.1 EXTRA MATERIALS", [
            "Carpet tile: furnish full cartons equal to 3 percent of the installed quantity of each color.",
            "Resilient flooring: furnish 200 square feet of each type and color.",
            "Resilient base: furnish 40 linear feet of each type and color.",
            "Acoustical ceiling panels: furnish 200 square feet of each type, plus 40 linear feet of exposed suspension "
            "system components.",
            "Paint: furnish 1 gallon of each color, labeled with the color name and room.",
        ]),
    ]),
    ("08 11 13", "HOLLOW METAL DOORS AND FRAMES", [
        ("PART 1 - GENERAL", []),
        ("1.1 SUMMARY", [
            "Section includes hollow metal doors and frames scheduled HM on Drawing A611, including frames for "
            "glazed openings (door type FG) and sidelights.",
        ]),
        ("1.2 SUBMITTALS", [
            "Shop drawings showing elevations, frame profiles, anchorage, hardware locations and glazing.",
        ]),
        ("PART 2 - PRODUCTS", []),
        ("2.1 DOORS", [
            "Interior doors: SDI A250.8 Level 2, Model 2, 18 gauge face sheets, 1-3/4 inches thick, honeycomb core.",
            "Exterior doors: SDI A250.8 Level 3, Model 2, 16 gauge galvannealed face sheets, polyurethane core.",
        ]),
        ("2.2 FRAMES", [
            "Interior frames: 16 gauge, welded, with three anchors per jamb.",
            "Exterior frames: 14 gauge galvannealed, welded.",
        ]),
        ("2.3 FINISHES", [
            "Factory primed. Field paint doors and frames PT-3 as scheduled, per Section 09 91 23.",
        ]),
        ("PART 3 - EXECUTION", []),
        ("3.1 INSTALLATION", [
            "Install frames plumb and square within 1/16 inch. Grout frames in masonry and concrete walls solid.",
        ]),
    ]),
    ("08 71 00", "DOOR HARDWARE", [
        ("PART 1 - GENERAL", []),
        ("1.1 SUMMARY", [
            "Section includes hardware for the doors scheduled on Drawing A611, by the hardware set number in the door "
            "schedule.",
        ]),
        ("1.2 FINISHES", [
            "Hardware finish: satin stainless steel, BHMA 630, where available; otherwise satin chromium plated, BHMA "
            "626. Closers: aluminum painted finish, BHMA 689. Finishes match throughout the project.",
        ]),
        ("PART 2 - PRODUCTS", []),
        ("2.1 HARDWARE SETS", [
            "Set 1 (secure vestibule pair, 100A): continuous geared hinges, electrified exit devices with request-to-exit, "
            "electric power transfer, surface closers with hold-open, threshold, gasketing, door sweeps, card reader by "
            "security contractor.",
            "Set 2 (office and conference, 105, 106B, 106C): 3 hinges, office lockset, surface closer, wall or floor stop, "
            "silencers.",
            "Set 3 (glazed corridor doors, 100C, 101): 3 hinges, classroom security lockset, surface closer, kick plate, "
            "floor stop.",
            "Set 4 (janitor, IDF, utilities, 102, 109, 110): 3 hinges, storeroom lockset, surface closer, floor stop.",
            "Set 5 (single-user restrooms, 103, 104): 3 hinges, privacy lockset with occupied indicator, surface closer, "
            "kick plate, mop plate, wall stop, coat hook.",
            "Set 6 (main operations and 911 call center, 106A, 111B): 3 hinges, electrified storeroom lockset, card "
            "reader by security contractor, surface closer, gasketing for sound, floor stop.",
            "Set 7 (connections to the existing building, 100B, 111A): 3 hinges, passage set, surface closer, floor stop.",
            "Set 8 (ham radio/communications, 107): 3 hinges, storeroom lockset, surface closer, sound gasketing, door "
            "bottom.",
            "Set 9 (storage pair, 108): hinges, manual flush bolts, storeroom lockset, overhead stop, astragal.",
        ]),
        ("2.2 PRODUCTS", [
            "Hinges: five-knuckle ball bearing, 4-1/2 by 4-1/2 inches, BHMA A156.1.",
            "Locksets: BHMA A156.2 Grade 1 cylindrical, lever trim, interchangeable core.",
            "Closers: BHMA A156.4 Grade 1, adjustable, surface mounted.",
            "Floor stops: per the drawings' general note, every door has a floor-mounted stop; where a floor stop does "
            "not apply, provide a wall stop with backing.",
        ]),
        ("PART 3 - EXECUTION", []),
        ("3.1 INSTALLATION", [
            "Mount hardware at the heights in DHI's recommended locations. Coordinate electrified hardware with the "
            "security and electrical contractors.",
        ]),
    ]),
    ("08 80 00", "GLAZING", [
        ("PART 1 - GENERAL", []),
        ("1.1 GLAZING TYPES", [
            "GL-1: 1/4 inch clear fully tempered glass, all interior glazing unless noted.",
            "GL-2: 1/4 inch tinted fully tempered glass.",
            "GL-3: 1 inch insulating glass unit, clear.",
            "GL-4: 1 inch insulating glass unit, tinted, low-e on surface 2; all exterior glazing unless noted.",
            "GL-5: fire-rated glazing, rating to match the opening.",
        ]),
        ("PART 2 - PRODUCTS", []),
        ("2.1 PERFORMANCE", [
            "Exterior insulating units: U-factor 0.30 maximum, SHGC 0.25 maximum, per the Oregon Energy Efficiency "
            "Specialty Code.",
        ]),
    ]),
    ("09 29 00", "GYPSUM BOARD", [
        ("PART 1 - GENERAL", []),
        ("1.1 SUMMARY", [
            "Section includes gypsum board on steel framing for the wall types on Drawing A601 and the GB-1 ceilings.",
        ]),
        ("PART 2 - PRODUCTS", []),
        ("2.1 BOARD", [
            "Interior walls: 5/8 inch Type X gypsum board, ASTM C1396.",
            "Tile in dry areas: 5/8 inch Type X glass-mat gypsum board. Tile in wet areas: cementitious backer board.",
            "Ceilings GB-1: 5/8 inch Type X gypsum board, painted PT-1.",
        ]),
        ("2.2 FINISH LEVELS", [
            "Level 4 at walls to receive paint; Level 5 at walls with gloss or semi-gloss paint and at walls with "
            "critical lighting; Level 2 above ceilings and behind wall panels.",
        ]),
        ("PART 3 - EXECUTION", []),
        ("3.1 INSTALLATION", [
            "Walls extend to the deck above unless noted. At walls with sound attenuation, seal top and bottom at the "
            "structure with acoustical sealant.",
        ]),
    ]),
    ("09 51 13", "ACOUSTICAL PANEL CEILINGS", [
        ("PART 1 - GENERAL", []),
        ("1.1 SUMMARY", ["Section includes ACT-1 acoustical panel ceilings and their suspension systems."]),
        ("PART 2 - PRODUCTS", []),
        ("2.1 ACT-1", [
            "Basis of design: Armstrong World Industries, Lyra, 24 by 48 inches, white, on a concealed grid.",
            "NRC 0.95 minimum; CAC 20 minimum; light reflectance 0.90 minimum.",
        ]),
        ("2.2 SUSPENSION", [
            "Intermediate-duty suspension system, ASTM C635, with 12-gauge hanger wire at 48 inches on center and near "
            "the ends of tees.",
        ]),
        ("PART 3 - EXECUTION", []),
        ("3.1 INSTALLATION", [
            "Install per ASTM C636 and the seismic requirements of the Oregon Structural Specialty Code. Center the "
            "layout on each room; border panels not less than half a panel.",
        ]),
    ]),
    ("09 65 13", "RESILIENT BASE AND ACCESSORIES", [
        ("PART 1 - GENERAL", []),
        ("1.1 SUMMARY", ["Section includes WB-1 resilient wall base and flooring transition strips."]),
        ("PART 2 - PRODUCTS", []),
        ("2.1 WB-1 WALL BASE", [
            "Basis of design: Tarkett, Johnsonite Traditional vinyl wall base, color Moon Rock 29, 6 inches high, 1/8 "
            "inch thick, with toe (coved) profile. Provide preformed outside corners.",
        ]),
        ("2.2 TRANSITIONS", [
            "Carpet tile to LVT: brushed aluminum bar transition strip, height to suit the adjoining materials.",
            "LVT to rubber tile: Schluter Schiene transition profile.",
            "Transitions occur under the center of the door unless noted otherwise.",
        ]),
        ("PART 3 - EXECUTION", []),
        ("3.1 INSTALLATION", [
            "Install base in lengths as long as practical, without gaps; scribe to the floor. Install base after the "
            "flooring.",
        ]),
    ]),
    ("09 65 19", "RESILIENT TILE FLOORING", [
        ("PART 1 - GENERAL", []),
        ("1.1 SUMMARY", ["Section includes RF-1 luxury vinyl tile, RF-2 static control tile and RT-1 rubber tile."]),
        ("1.2 SUBMITTALS", ["Product data, samples, and the moisture and pH test results for each slab area."]),
        ("PART 2 - PRODUCTS", []),
        ("2.1 RF-1 LUXURY VINYL TILE", [
            "Basis of design: Tarkett, iD Latitude Stone and Concrete collection, color 7549 Weathered Glaze, 18 by 18 "
            "inches, SKU 251176044. Wear layer 20 mil minimum.",
        ]),
        ("2.2 RF-2 STATIC CONTROL TILE", [
            "Basis of design: Armstrong Excelon SDT static dissipative tile, color Marble Beige 51950, 12 by 12 inches. "
            "Install with the manufacturer's conductive adhesive and grounding strips; electrical resistance per "
            "ASTM F150, 1.0 x 10^6 to 1.0 x 10^9 ohms.",
        ]),
        ("2.3 RT-1 RUBBER TILE", [
            "Basis of design: Roppe, Renew Fiesta, color R334 Leonado, textured hammered profile, 24 by 24 inches.",
        ]),
        ("PART 3 - EXECUTION", []),
        ("3.1 PREPARATION", [
            "Prepare the substrate per the manufacturer's written instructions. Test concrete slabs for moisture (ASTM "
            "F2170, 85 percent RH maximum unless the manufacturer permits more) and pH.",
            "Include in the base bid, as a separate line item, a standard scope of subfloor preparation. At existing "
            "floors, include a unit price per square foot for repair areas needing more preparation than the base bid "
            "includes.",
        ]),
        ("3.2 INSTALLATION", [
            "Install tile square with the room, with no tile less than half size at walls. Roll with a 100 pound roller.",
        ]),
    ]),
    ("09 68 13", "TILE CARPETING", [
        ("PART 1 - GENERAL", []),
        ("1.1 SUMMARY", ["Section includes CPTT-1 carpet tile."]),
        ("1.2 SUBMITTALS", [
            "Shop drawings indicating the seam diagram and carpet pattern direction for the Architect's approval.",
        ]),
        ("PART 2 - PRODUCTS", []),
        ("2.1 CPTT-1 CARPET TILE", [
            "Basis of design: Tarkett, Sky Atlas 11661 collection, color Pigmented Sepia 65410, 36 by 18 inches, SKU "
            "609083010, Flex-Aire Cushion RS backing.",
        ]),
        ("PART 3 - EXECUTION", []),
        ("3.1 INSTALLATION", [
            "Install with the manufacturer's recommended releasable adhesive. Keep the carpet direction consistent; "
            "unless noted, run seams perpendicular to natural light, minimize seams and seal all seams.",
            "Install carpet tile under removable flat-wire covers and access floors where shown.",
        ]),
    ]),
    ("09 77 23", "FABRIC-WRAPPED AND DECORATIVE WALL PANELS", [
        ("PART 1 - GENERAL", []),
        ("1.1 WP-1", [
            "Basis of design: Altro Tegulis wall panel, color Urban Mineral, 4 by 10 inch horizontal running bond "
            "pattern, installed with the manufacturer's adhesive and trims at restroom wet walls.",
        ]),
    ]),
    ("09 91 23", "INTERIOR PAINTING", [
        ("PART 1 - GENERAL", []),
        ("1.1 SUMMARY", [
            "Section includes painting of gypsum board walls and ceilings, hollow metal doors and frames, and the items "
            "the finish plan says to paint to match the wall: miscellaneous metals, fire extinguisher cabinets, cabinet "
            "unit heaters, electrical panels and access panels in gypsum board ceilings.",
        ]),
        ("PART 2 - PRODUCTS", []),
        ("2.1 COLORS", [
            "PT-1 general paint: Sherwin-Williams, Modern Gray, matte.",
            "PT-2 accent paint: Sherwin-Williams, Mega Greige, matte.",
            "PT-3 doors and frames: Sherwin-Williams Pro Industrial waterborne acrylic, semi-gloss, color selected by the "
            "Architect.",
        ]),
        ("2.2 SYSTEMS", [
            "Gypsum board: one coat latex primer and two finish coats of interior latex, matte (PT-1, PT-2).",
            "Ferrous metal: one coat rust-inhibitive primer and two finish coats of waterborne acrylic, semi-gloss (PT-3).",
        ]),
        ("PART 3 - EXECUTION", []),
        ("3.1 APPLICATION", [
            "Apply to the manufacturer's recommended dry film thickness. Finish coats complete and uniform, without "
            "holidays or lap marks. Do not paint over labels of electrical and fire protection equipment.",
        ]),
    ]),
    ("10 28 00", "TOILET, BATH AND LAUNDRY ACCESSORIES", [
        ("PART 1 - GENERAL", []),
        ("1.1 SUMMARY", [
            "Section includes the accessories scheduled on Drawing A621, including the Everfab shower stall accessories "
            "and the Bradley ADA lavatory station, oil-rubbed bronze finish where scheduled.",
        ]),
        ("PART 3 - EXECUTION", []),
        ("3.1 INSTALLATION", [
            "Mount at the heights required by ICC A117.1-2017, on blocking provided under Section 06 10 00.",
        ]),
    ]),
    ("22 40 00", "PLUMBING FIXTURES", [
        ("PART 1 - GENERAL", []),
        ("1.1 SUMMARY", ["Section includes the fixtures scheduled on Drawing P6.01."]),
        ("PART 2 - PRODUCTS", []),
        ("2.1 FIXTURES", [
            "WC-1 water closet, floor mounted, ADA: American Standard 3641001.020, vitreous china, 1.28 gpf, elongated "
            "bowl, with Sloan Regal 111-1.6 exposed manual flush valve and Zurn Z5955SS-EL open front seat.",
            "SH-1 shower stall: Everfab S3838RFA1-R one-piece transfer shower with Symmons 1-100-X thermostatic/pressure "
            "balancing valve, 1.5 gpm showerhead and Zurn Z415-BZ1-DP drain.",
            "TV-1 tempering valve: Powers HydroGuard LFLM490, ASSE 1017, set at 120 degrees F.",
            "TPV-1 trap primer: Precision Plumbing Products P1-500 with distribution unit.",
            "RD-1 roof drain: Zurn Z165, 12 inch combination main and overflow drain.",
        ]),
        ("PART 3 - EXECUTION", []),
        ("3.1 INSTALLATION", [
            "Coordinate mounting heights and handing with the architectural drawings. Seal fixtures to walls and floors "
            "with mildew-resistant silicone sealant.",
        ]),
    ]),
    ("23 37 13", "DIFFUSERS, REGISTERS AND GRILLES", [
        ("PART 1 - GENERAL", []),
        ("1.1 SUMMARY", ["Section includes the air devices scheduled on Drawing M6.01."]),
        ("PART 2 - PRODUCTS", []),
        ("2.1 AIR DEVICES", [
            "CD-1 ceiling supply diffuser: Fictional Air MCD, 4-way adjustable modular core, steel, white, round neck.",
            "RG-1 ceiling return grille: Fictional Air 50F eggcrate, steel, white, 1/2 by 1/2 by 1/2 inch grid, core only in ACT.",
            "EG-1 ceiling exhaust grille: Fictional Air 350FL single deflection, aluminum, white, 3/4 inch blade spacing.",
            "Maximum sound pressure: 30 dBA. Border type to match the ceiling.",
        ]),
    ]),
    ("23 74 13", "PACKAGED ROOFTOP AIR-CONDITIONING UNITS", [
        ("PART 1 - GENERAL", []),
        ("1.1 SUMMARY", [
            "Section includes RTU-01 (main operations zone, 1,835 sf) and RTU-02 (conference zone, 875 sf), and ERV-01 "
            "serving the 911 call center, as scheduled on Drawing M6.01.",
        ]),
        ("PART 2 - PRODUCTS", []),
        ("2.1 UNITS", [
            "Packaged gas/electric rooftop units with economizer, MERV 13 filters, factory roof curb and BACnet "
            "controller. Outdoor air at the scheduled rates of Drawing M6.01 (RTU-01 330 cfm, RTU-02 150 cfm).",
            "Natural gas at 2 psi downstream of the meter; connect to the existing gas piping on the roof.",
        ]),
        ("PART 3 - EXECUTION", []),
        ("3.1 START-UP", ["Factory-authorized start-up and a written test and balance report before substantial completion."]),
    ]),
    ("26 05 19", "LOW-VOLTAGE ELECTRICAL POWER CONDUCTORS AND CABLES", [
        ("PART 1 - GENERAL", []),
        ("1.1 SUMMARY", ["Section includes building wire and cable rated 600 V and less."]),
        ("PART 2 - PRODUCTS", []),
        ("2.1 CONDUCTORS", [
            "Copper, Type THHN/THWN-2, in raceway. Minimum branch circuit size #12 AWG; #10 AWG for 120 V home runs over "
            "75 feet.",
            "Type MC cable is permitted for concealed branch circuits in stud walls and above accessible ceilings, not "
            "for home runs.",
        ]),
        ("PART 3 - EXECUTION", []),
        ("3.1 INSTALLATION", [
            "Size conductors #1 AWG and smaller on the 60 degree C column; larger conductors on the 75 degree C column. "
            "Limit voltage drop to 2 percent on feeders and 3 percent on branch circuits.",
        ]),
    ]),
    ("26 05 33", "RACEWAYS AND BOXES FOR ELECTRICAL SYSTEMS", [
        ("PART 1 - GENERAL", []),
        ("1.1 SUMMARY", ["Section includes conduit, fittings and boxes."]),
        ("PART 2 - PRODUCTS", []),
        ("2.1 RACEWAYS", [
            "Indoors: EMT with steel compression fittings, 3/4 inch minimum. Below slab and in earth: Schedule 40 PVC. "
            "Exposed to damage and outdoors: rigid galvanized steel.",
        ]),
        ("PART 3 - EXECUTION", []),
        ("3.1 INSTALLATION", [
            "Confirm conduit fill for telecommunications cable types with the Owner before the slab pour. Provide pull "
            "strings in empty raceways.",
        ]),
    ]),
    ("26 27 26", "WIRING DEVICES", [
        ("PART 1 - GENERAL", []),
        ("1.1 SUMMARY", ["Section includes receptacles, switches and wall plates."]),
        ("PART 2 - PRODUCTS", []),
        ("2.1 DEVICES", [
            "Receptacles: specification grade, 20 A, 125 V, NEMA 5-20R; GFCI where required by code; tamper resistant "
            "where required.",
            "Receptacles within the designated critical operations area (DCOA) have an illuminated face or indicator "
            "light; basis of design Hubbell 2182WLTRA. DCOA branch circuits are not shared with other branch circuits.",
            "Switches: specification grade, 20 A, 120/277 V.",
            "Wall plates: smooth nylon, color to match the devices.",
        ]),
    ]),
    ("26 51 00", "INTERIOR LIGHTING", [
        ("PART 1 - GENERAL", []),
        ("1.1 SUMMARY", ["Section includes the luminaires scheduled on Drawing E6.01 and their controls."]),
        ("PART 2 - PRODUCTS", []),
        ("2.1 LUMINAIRES", [
            "S1: LED strip light, surface, 3500K, 80+ CRI, 38 W, 3000 lumens, frosted acrylic drop lens, lengths per "
            "drawings.",
            "S3: 4 foot edge-lit linear LED, surface, 3500K, 22 W, 2550 lumens; basis of design Fluxwerx Profile series.",
            "V1: nominal 24 inch linear vanity light, wall, 3500K, 14 W, 1292 lumens; basis of design Eureka Moonrise "
            "series.",
            "X1: single face recessed exit sign, red, 5 W, clear acrylic, brushed aluminum; basis of design Lithonia "
            "EDGR series.",
            "Drivers: integral electronic, 0-10 V dimming to 10 percent, universal voltage.",
        ]),
        ("2.2 EMERGENCY", [
            "Provide UL 924 bypass relay devices for all designated emergency egress lighting so it rises to 100 percent "
            "on loss of normal power.",
        ]),
        ("PART 3 - EXECUTION", []),
        ("3.1 INSTALLATION", [
            "Verify voltage with the branch circuit and size transformers and wire to limit voltage drop to 2 percent "
            "over the whole run.",
        ]),
    ]),
]


def build(out: Path) -> None:
    title = ParagraphStyle("t", fontName="Helvetica-Bold", fontSize=13, leading=17, spaceAfter=10)
    head = ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=10.5, leading=14, spaceBefore=8, spaceAfter=4)
    body = ParagraphStyle("b", fontName="Helvetica", fontSize=9.5, leading=13, leftIndent=18, spaceAfter=3)
    small = ParagraphStyle("s", fontName="Helvetica-Oblique", fontSize=9, leading=12)
    story = [Paragraph(TITLE, title), Paragraph(NOTICE, small), Spacer(1, 0.3 * inch),
             Paragraph("TABLE OF CONTENTS", head)]
    story += [Paragraph(f"SECTION {number} - {name}", body) for number, name, _ in SECTIONS]
    for number, name, articles in SECTIONS:
        story += [PageBreak(), Paragraph(f"SECTION {number}", title), Paragraph(name, title)]
        for heading, paragraphs in articles:
            story.append(Paragraph(heading, head))
            for i, text in enumerate(paragraphs):
                # a number never starts a line: a wrapped "BHMA 626." read as list item 626
                story.append(Paragraph(f"{chr(65 + i)}. " + re.sub(r" (?=\d)", "&nbsp;", text), body))
        story.append(Paragraph(f"END OF SECTION {number}", head))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.drawString(0.75 * inch, 0.5 * inch, "Set E EOC demonstration project manual — prepared by OpenTakeoff, "
                                                   "not issued by the design team")
        canvas.drawRightString(7.75 * inch, 0.5 * inch, str(doc.page))
        canvas.restoreState()

    SimpleDocTemplate(str(out), pagesize=letter, leftMargin=0.75 * inch, rightMargin=0.75 * inch,
                      topMargin=0.75 * inch, bottomMargin=0.75 * inch, title=TITLE, author="OpenTakeoff (demonstration)",
                      invariant=1).build(story, onFirstPage=footer, onLaterPages=footer)


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "backend" / "sandbox_assets" / "demo-specs.pdf"
    build(target)
    print(target, target.stat().st_size)
