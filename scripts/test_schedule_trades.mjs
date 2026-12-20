// Node tests for lib/scheduleTrades.js — each schedule's trades and sub-trades, the person's trades as the default
// filter, the dropdown's facets and the export file name. Run: node scripts/test_schedule_trades.mjs
import { classifySchedule, categoriesForTrade, categoriesForTrades, personTrades, tableCategories, tradeFacets,
  tableInTrades, tradeSummary, sheetDiscipline, exportFileName, ALL_KEYS } from "../frontend/src/lib/scheduleTrades.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const t = (title, headers = [], extra = {}) => ({ title: { text: title }, headers, rows: [], ...extra });
const is = (table, keys, opts) => { const got = classifySchedule(table, opts); ok(keys.every((k) => got.includes(k)) && got.length === keys.length, `${table.title.text} → ${keys.join(", ")}`, `got ${got.join(", ")}`); };

console.log("titles");
is(t("DOOR SCHEDULE", ["MARK", "TYPE", "HW SET"]), ["doors:doors", "doors:hardware"]);   // a hardware-set column is the hardware supplier's table too
is(t("DOOR SCHEDULE", ["MARK", "TYPE", "FRAME"]), ["doors:doors"]);
is(t("DOOR HARDWARE SCHEDULE"), ["doors:hardware"]);
is(t("WINDOW SCHEDULE"), ["doors:windows"]);
is(t("EXIT SIGN SCHEDULE"), ["electrical:lighting"]);
is(t("SIGNAGE SCHEDULE"), ["specialties:signage"]);
is(t("TOILET ACCESSORY SCHEDULE"), ["specialties:toilet"]);
is(t("LIGHT FIXTURE SCHEDULE", ["TYPE", "LAMPS", "VOLTS"]), ["electrical:lighting"]);
is(t("PANEL LP-1", ["CKT", "BREAKER"]), ["electrical:distribution"]);
is(t("AIR DISTRIBUTION SCHEDULE", ["MARK", "CFM", "NECK"]), ["mechanical:air-distribution"]);
is(t("AIR HANDLING UNIT SCHEDULE", ["TAG", "CFM", "MCA", "MOCP"]), ["mechanical:air-handling", "electrical:connections"]);
is(t("EXHAUST FAN SCHEDULE", ["TAG", "CFM"]), ["mechanical:fans", "electrical:connections"]);   // a fan or pump motor is wired by the electrician (round-12 keys; no split got worse)
is(t("VAV BOX SCHEDULE"), ["mechanical:terminal"]);
is(t("WATER HEATER SCHEDULE", ["TAG", "GAL", "VOLTS"]), ["plumbing:equipment", "electrical:connections"]);
is(t("PLUMBING FIXTURE SCHEDULE"), ["plumbing:fixtures"]);
is(t("SPRINKLER HEAD SCHEDULE"), ["fire:sprinklers"]);
is(t("FOOTING SCHEDULE"), ["structural:foundations"]);
is(t("LINTEL SCHEDULE"), ["structural:members"]);
is(t("PLANT SCHEDULE"), ["site:landscape"]);
is(t("PARTITION TYPES"), ["drywall:partitions", "general:reference"]);
is(t("CASEWORK SCHEDULE"), ["casework:casework"]);
is(t("SHEET INDEX"), ["general:reference"]);
is(t("MYSTERY TABLE"), ["other:unclassified"]);

console.log("finish schedules belong to every finish trade they print");
is(t("ROOM FINISH SCHEDULE", ["ROOM", "NAME", "FLOOR", "BASE", "WALLS", "CEILING"]), ["flooring:finishes", "flooring:base", "paint:finishes", "ceilings:finishes"]);
is(t("FINISH LEGEND", ["CODE", "DESCRIPTION"], { rows: [{ key: "CPT-1" }, { key: "PT-2" }, { key: "WC-1" }] }), ["flooring:finishes", "paint:finishes", "wallcovering:finishes"]);
is(t("ROOM SCHEDULE", ["ROOM", "NAME", "FLOOR"]), ["general:rooms", "flooring:finishes"]);
// FAA ATCT G102/G103 (founder test 2026-11-25): a FLOOR AREA column is an area, not a floor finish — these code tables
// showed under the Flooring filter. Room lists with only areas, gross-area tabulations and egress tables stay General.
is(t("JUNCTION FLOOR OCCUPANT LOAD", ["PROGRAM USE", "FLOOR AREA (SQ.FT.)", "OCCUPANT LOAD FACTOR (SQ.FT. PER PERSON)", "CALCULATED OCCUPANT LOAD"]), ["general:reference"]);
is(t("CAB OCCUPANT LOAD", ["PROGRAM USE", "FLOOR AREA (SQ.FT.)", "OCCUPANT LOAD FACTOR", "CALCULATED OCCUPANT LOAD"]), ["general:reference"]);
is(t("ROOM SCHEDULE / NET AREA TABULATION", ["ROOM NO.", "ROOM NAME", "NET AREA"]), ["general:rooms"]);
is(t("GROSS AREA TABULATION (TALLEST TOWER HEIGHT)", ["LEVEL", "AREA (GSF)"]), ["general:rooms"]);
is(t("ROOM SCHEDULE", ["ROOM", "NAME", "FLOOR LEVEL", "FLOOR AREA"]), ["general:rooms"]);
is(t("ROOM SCHEDULE", ["ROOM", "NAME", "FLOOR AREA", "FLOOR FINISH", "BASE"]), ["general:rooms", "flooring:finishes", "flooring:base"]);
// FAA ATCT G001/G102: drawing indexes and code tables are reference, whatever discipline their title names.
is(t("INDEX - STRUCTURAL", ["COL1", "COL2"]), ["general:reference"]);
is(t("INDEX - FIRE PROTECTION", ["COL1", "COL2"]), ["general:reference"]);
is(t("INDEX OF DRAWINGS", ["SHEET NUMBER", "SHEET NAME"]), ["general:reference"]);
is(t("EGRESS DISTANCE", ["COL1", "PROVIDED", "MAXIMUM PERMITTED"]), ["general:reference"]);
is(t("CAB MULLION SCHEDULE", ["NO.", "USE"]), ["doors:windows"]);
ok(!classifySchedule(t("PLUMBING MATERIAL LIST", ["MARK", "DESCRIPTION"])).some((k) => /^(flooring|paint|ceilings):/.test(k)), "PLUMBING MATERIAL LIST is not a finish schedule");
// U1805 A-sheets: an exterior finish schedule (siding, metal panel, exterior paint) is not floors or ceilings.
is(t("EXTERIOR FINISH SCHEDULE", ["MARK", "BASIS OF DESIGN MANUFACTURER", "BASIS OF DESIGN PRODUCT LINE", "SIZE", "FINISH", "COLOR"]), ["paint:finishes"]);
is(t("FINISH SCHEDULE", ["RM #", "ROOM NAME", "FLOOR", "BASE", "WALL", "CEILING", "NOTES"]), ["flooring:finishes", "flooring:base", "paint:finishes", "ceilings:finishes"]);
is(t("SCHEDULE", ["ROOM", "FLOOR", "CEILING"], { kind: "room-finish" }), ["flooring:finishes", "ceilings:finishes"]);

console.log("ambiguous titles settle from columns, then the sheet");
is(t("FIXTURE SCHEDULE", ["MARK", "LAMPS", "VOLTS"]), ["electrical:lighting"]);
is(t("FIXTURE SCHEDULE", ["MARK", "CW", "HW", "WASTE"]), ["plumbing:fixtures"]);
is(t("FIXTURE SCHEDULE", ["MARK", "DESCRIPTION"]), ["plumbing:fixtures", "electrical:lighting"]);
is(t("FIXTURE SCHEDULE", ["MARK", "DESCRIPTION"]), ["electrical:lighting"], { sheetLabel: "E-601" });
is(t("PUMP SCHEDULE", ["TAG", "GPM"]), ["plumbing:equipment", "electrical:connections"], { sheetLabel: "P-501" });
is(t("PUMP SCHEDULE", ["TAG", "GPM"]), ["mechanical:pumps", "electrical:connections"], { sheetLabel: "M-501" });
is(t("EQUIPMENT SCHEDULE", ["TAG", "CFM", "MCA"]), ["mechanical:other", "electrical:connections"]);
is(t("SCHEDULE", ["A", "B"]), ["mechanical:other"], { sheetLabel: "607-M-402" });
ok(sheetDiscipline("FP-101") === "fire" && sheetDiscipline("E2.1") === "electrical" && sheetDiscipline("1.M-203") === "mechanical"
  && sheetDiscipline("A-101") === "" && sheetDiscipline("plans-4") === "", "sheet discipline letters");


console.log("schedule-trade vocabulary (titles/headers as printed; scripts/schedule_benchmark has the full key)");
is(t("DOOR AND HARDWARE SCHEDULE", ["NO.", "SIZE", "TYPE", "HDW SET"]), ["doors:doors", "doors:hardware"]);
is(t("DOOR & WINDOW SCHEDULE", ["MARK", "WIDTH", "HEIGHT"]), ["doors:doors", "doors:windows"]);
is(t("DOOR SCHEDULE AND SIGNAGE", ["DOOR NO.", "SIGN"]), ["specialties:signage", "doors:doors"]);
is(t("MOMENT FRAME SCHEDULE", ["MARK", "BEAM", "COLUMN"]), ["structural:members"]);   // not a door frame
is(t("CEILING FAN SCHEDULE", ["MARK", "SIZE"]), ["mechanical:fans", "electrical:connections"]);                   // not a ceiling finish
is(t("AIR DEVICE SCHEDULE", ["MARK", "SIZE", "CFM"]), ["mechanical:air-distribution"]);
is(t("TOILET ROOM ACCESSORIES", ["MARK", "ITEM"]), ["specialties:toilet"]);
is(t("WALL FINISH SCHEDULE", ["ROOM", "WALL MATERIAL"]), ["paint:finishes", "wallcovering:finishes"]);
is(t("COLOR SCHEDULE", ["MARK", "COLOR"]), ["paint:finishes"]);
is(t("CONTROL VALVE SCHEDULE", ["TAG", "SIZE", "CV"]), ["mechanical:controls"]);
is(t("MEDICAL GAS OUTLET SCHEDULE", ["ROOM", "O2", "VAC"]), ["plumbing:equipment"]);
is(t("STORM PIPE SCHEDULE", ["PIPE", "SIZE", "SLOPE"]), ["site:civil"]);
is(t("PIPE TABLE", ["PIPE", "MATERIAL", "LENGTH"]), ["site:civil"], { sheetLabel: "C-501" });
is(t("LIGHT GAUGE FRAMING SCHEDULE", ["MARK", "GAUGE"]), ["structural:members"]);
is(t("CONTROL JOINT SCHEDULE", ["MARK", "SPACING"]), ["structural:concrete"]);
is(t("SOUND MASKING SCHEDULE", ["ZONE", "DEVICE"]), ["electrical:low-voltage"]);
is(t("PUMP SCHEDULE", ["TAG", "GPM", "HP"]), ["mechanical:pumps", "plumbing:equipment", "electrical:connections"]);   // no sheet letter, only GPM: either trade's; motor horsepower is an electrical load (measured: round 12 keys it, no split got worse)
is(t("EQUIPMENT SCHEDULE", ["NO.", "DESCRIPTION", "PROVIDED BY", "INSTALLED BY"]), ["specialties:equipment"]);
is(t("PLUMBING EQUIPMENT SCHEDULE", ["TAG", "DESCRIPTION"]), ["plumbing:other"]);
// reference tables are never a trade's schedule, whatever discipline word the title carries
for (const title of ["KEYNOTE LEGEND", "PLUMBING CALCULATION IBC TABLE 2902.1", "PARKING SUMMARY", "SITE DATA"]) is(t(title, ["NO.", "NOTE"]), ["general:reference"]);
// a trade's own legend is also that trade's (to verify its devices against); a generic legend is General only
is(t("LIGHTING LEGEND", ["SYMBOL", "DESCRIPTION"]), ["electrical:lighting", "general:reference"]);
is(t("HVAC LEGEND", ["SYMBOL", "DESCRIPTION"]), ["mechanical:other", "general:reference"]);
is(t("PLUMBING SYMBOLS", ["SYMBOL", "DESCRIPTION"]), ["plumbing:other", "general:reference"]);
is(t("FIRE ALARM LEGEND", ["SYMBOL", "DESCRIPTION"]), ["electrical:low-voltage", "fire:sprinklers", "general:reference"]);
is(t("FIRE PROTECTION LEGEND", ["SYMBOL"]), ["fire:sprinklers", "general:reference"]);
is(t("SYMBOL LEGEND", ["SYMBOL", "DESCRIPTION"]), ["general:reference"]);
is(t("GENERAL SYMBOLS", ["SYMBOL"]), ["general:reference"]);
is(t("MECHANICAL EQUIPMENT SCHEDULES", ["TAG"]), ["mechanical:other", "electrical:connections"], { sheetLabel: "E7.0" });
is(t("FINISH LEGEND", ["CODE", "DESCRIPTION"], { rows: [{ key: "CPT-1" }] }), ["flooring:finishes"]);   // a product legend stays a schedule
is(t("DOOR SCHEDULE NOTES", ["NO.", "NOTE"]), ["doors:doors", "general:reference"]);
is(t("SEQUENCE OF OPERATION", ["ITEM"]), ["mechanical:controls", "general:reference"]);
is(t("FIRE ALARM - SEQUENCE OF OPERATIONS", []), ["electrical:low-voltage", "fire:sprinklers", "general:reference"]);
is(t("INTERIOR FINISH NOTES", ["NO.", "NOTE"]), ["flooring:finishes", "paint:finishes", "ceilings:finishes", "general:reference"]);
is(t("PLUMBING ABBREVIATIONS", ["ABBR", "MEANING"]), ["plumbing:other", "general:reference"]);
is(t("DOOR SCHEDULE ABBREVIATIONS", ["ABBR", "MEANING"]), ["doors:doors", "general:reference"]);
is(t("ABBREVIATIONS", ["ABBR", "MEANING"]), ["general:reference"], { sheetLabel: "A-001" });
// South Ridge Church (round-1 screenshots): these sat under "Other schedules"
is(t("PATH OF TRAVEL SCHEDULE", ["MARK", "FROM ROOM", "LENGTH"]), ["general:reference"]);
is(t("LIGHTGAGE METAL DETAILS (TABLE 1/2/3 CONNECTORS)", ["STUD WIDTH", "CONNECTOR"]), ["structural:members"]);
is(t("WIRING SCHEDULE", ["MARK", "CONDUCTORS"]), ["electrical:distribution"]);
is(t("PEMB REACTIONS", ["FRAME LINE", "COL LINE", "H", "Vmax"]), ["structural:members"]);
is(t("PLUMBING PUMP SCHEDULE - WATTAGE", ["MARK", "TYPE", "GPM", "WATTS", "VOLTS"]), ["plumbing:equipment", "electrical:connections"], { sheetLabel: "M-101" });
is(t("FIXTURE AND EQUIPMENT SCHEDULE", ["MARK", "DESCRIPTION", "CFCI", "OFOI"]), ["specialties:equipment"]);
is(t("LABORATORY SERVICE FITTING SCHEDULE", ["ABBREV.", "FITTING TYPE", "MOUNTING"]), ["plumbing:fixtures", "casework:casework"]);
is(t("UNIFORM LOAD SCHEDULE", ["MARK", "DESCRIPTION", "SUPERIMPOSED DEAD", "LIVE", "SNOW"]), ["structural:members"]);
// notes a trade names, or prints on its own sheets, are that trade's too; sheet-wide notes stay General only
is(t("STRUCTURAL GENERAL NOTES", ["NO.", "NOTE"]), ["structural:other", "general:reference"]);
is(t("LANDSCAPE KEYNOTES", ["KEY", "NOTE"]), ["site:landscape", "general:reference"]);
is(t("PLUMBING NOTES", ["NO.", "NOTE"]), ["plumbing:other", "general:reference"]);
is(t("LIMIT OF DISTURBANCE NOTES", ["NO.", "NOTE"]), ["site:civil", "general:reference"], { sheetLabel: "C-407" });
is(t("GENERAL NOTES", ["NO.", "NOTE"]), ["general:reference"], { sheetLabel: "A-001" });
is(t("GENERAL NOTES", ["NO.", "NOTE"]), ["electrical:other", "general:reference"], { sheetLabel: "E-001" });
// real set (Massillon West Elementary): architectural panel schedules are not electrical panelboards
is(t("METAL PANEL ELEVATIONS AND SCHEDULES", ["COL1", "COL2"]), ["specialties:protection"]);
is(t("ACOUSTIC PANEL SCHEDULE", ["ROOM NUMBER", "QTY.", "TAG"]), ["ceilings:finishes"]);
is(t("CODE INFORMATION", ["COL1", "COL2"]), ["general:reference"]);
// untitled tables: the columns, then the rows' tags, then the sheet
is(t("", ["ROOM NO.", "ROOM NAME", "FLOOR", "BASE", "WALLS", "CEILING"]), ["flooring:finishes", "flooring:base", "paint:finishes", "ceilings:finishes"]);
is(t("SCHEDULE", ["ROOM NO.", "NAME", "FLOOR", "WALLS", "CEILING"]), ["flooring:finishes", "paint:finishes", "ceilings:finishes"]);
is(t("", ["TAG", "DESCRIPTION"], { rows: [{ key: "AHU-1" }, { key: "AHU-2" }] }), ["mechanical:other"]);
is(t("", ["MARK", "DESCRIPTION"], { rows: [{ key: "WC-1" }, { key: "LAV-1" }, { key: "UR-1" }] }), ["plumbing:other"]);
is(t("", ["TAG", "SERVICE"], { rows: [{ key: "AHU-1" }] }), ["mechanical:other"], { sheetLabel: "M-601" });
// a wood base column is the finish carpenter's; resilient base is flooring only
is(t("ROOM FINISH SCHEDULE", ["ROOM", "FLOOR", "WOOD BASE", "WALLS"]), ["flooring:finishes", "flooring:base", "carpentry:trim", "paint:finishes"]);
is(t("ROOM FINISH SCHEDULE", ["ROOM", "FLOOR", "BASE"], { rows: [{ key: "101", cells: { BASE: { text: "STAINED WOOD" } } }] }), ["flooring:finishes", "flooring:base", "carpentry:trim"]);

console.log("the person's trades");
const J = (x) => JSON.stringify(x);
ok(J(categoriesForTrade("Flooring")) === J(["flooring:finishes", "flooring:base"]), "a trade selects all its sub-trades");
ok(J(categoriesForTrade("door hardware")) === J(["doors:hardware"]), "a sub-trade alias selects only that sub");
ok(J(categoriesForTrade("wood base")) === J(["carpentry:trim"]), "onboarding's Finish carpentry value");
ok(categoriesForTrade("Doors & windows").length === 3, "onboarding's Doors & windows value");
ok(categoriesForTrade("HVAC").every((k) => k.startsWith("mechanical:")), "HVAC is mechanical");
ok(categoriesForTrade("electrical contractor").every((k) => k.startsWith("electrical:")), "a word match");
ok(J(categoriesForTrade("fire sprinklers")) === J(["fire:sprinklers"]), "plural aliases");
ok(J(categoriesForTrade("Glass block")) === J(["kw:glass block"]), "an unknown trade becomes a keyword facet");
ok(J(categoriesForTrades(["general"])) === J({ keys: [], general: true }), "general takeoff means every trade");
ok(J(personTrades({ packages: [{ trade: "plumbing" }], company: ["flooring"] })) === J(["plumbing"]), "the project's trades win");
ok(J(personTrades({ packages: [{ trade: "general" }], company: ["flooring"] })) === J(["flooring"]), "a general-only project falls back to the company's");
ok(ALL_KEYS.length === new Set(ALL_KEYS).size, "category keys are unique");

console.log("round-10 policies");
is(t("DOOR & FRAME SPECIFICATIONS", ["MARK", "DESCRIPTION"]), ["doors:doors", "general:reference"], { sheetLabel: "A6.01" });
is(t("CABINETRY SPECIFICATIONS", []), ["casework:casework", "general:reference"], { sheetLabel: "A7.01" });
is(t("FRAME LEGEND", []), ["doors:doors", "general:reference"], { sheetLabel: "A-652" });
is(t("RCP LEGEND", []), ["ceilings:finishes", "general:reference"], { sheetLabel: "A1.02" });
is(t("ACCESSORIES LEGEND", ["MARK", "DESCRIPTION"]), ["specialties:toilet"], { sheetLabel: "A7.01" });
is(t("Wall Schedule", ["Mark", "Width", "Type", "Comments"]), ["drywall:partitions"], { sheetLabel: "A1.02" });
is(t("MEP Notes", []), ["mechanical:other", "plumbing:other", "electrical:other", "general:reference"], { sheetLabel: "A0.0" });
is(t("MEP DESIGN-BUILD NOTES", []), ["mechanical:other", "general:reference"], { sheetLabel: "M1.0" });
ok(classifySchedule(t("ELECTRIC HEAVY DUTY FORCED HEATERS", ["MARK", "MANUFACTURER", "MODEL"]), { sheetLabel: "M1.0" }).includes("electrical:connections"), "electric heaters are wired by the electrician too");

is(t("WALL SCHEDULE", ["MARK", "WALL", "VERTICAL"]), ["structural:members"], { sheetLabel: "S-601" });
is(t("WALL SCHEDULE", ["MARK", "WIDTH"]), ["drywall:partitions"], { sheetLabel: "A-601" });

console.log("equipment lists: specialties or casework (KEYING.md)");
const rowsOf = (...texts) => texts.map((x, i) => ({ key: String(i + 1), cells: { DESCRIPTION: { text: x } } }));
is(t("EQUIPMENT SCHEDULE", ["NO.", "DESCRIPTION"], { rows: rowsOf("EXAM CHAIR", "AUTOCLAVE") }), ["specialties:equipment"]);
is(t("EQUIPMENT SCHEDULE", ["NO.", "DESCRIPTION"], { rows: rowsOf("EXAM CHAIR", "BASE CABINET WITH SOLID SURFACE COUNTERTOP") }), ["specialties:equipment", "casework:casework"]);
is(t("FUME HOOD SCHEDULE", ["TAG", "WIDTH"]), ["casework:casework"], { sheetLabel: "Q1.1" });
is(t("PLUMBING FIXTURE SCHEDULE", ["MARK", "DESCRIPTION"], { rows: rowsOf("KITCHEN SINK", "LAVATORY") }), ["plumbing:fixtures"]);

console.log("kitchen hoods (KEYING.md)");
is(t("KITCHEN HOOD SCHEDULE", ["TAG", "SIZE", "CFM"]), ["specialties:equipment", "mechanical:other"], { sheetLabel: "M-301" });
ok(classifySchedule(t("EXHAUST HOOD SCHEDULE", ["TAG", "CFM", "VOLTS", "AMPS"]), { sheetLabel: "M-301" }).includes("electrical:connections"), "a hood schedule with connection columns is electrical too");
ok(!classifySchedule(t("GRAVITY HOOD SCHEDULE", ["TAG", "SIZE"]), { sheetLabel: "M-301" }).includes("specialties:equipment"), "a gravity hood is not foodservice equipment");

console.log("assemblies and plumbing on M sheets (round 15)");
is(t("INTERIOR WALL ASSEMBLIES", ["TYPE", "DESCRIPTION"]), ["drywall:partitions", "general:reference"], { sheetLabel: "A121" });
is(t("FLOOR ASSEMBLIES", ["TYPE", "DESCRIPTION"]), ["flooring:finishes", "general:reference"], { sheetLabel: "A123" });
ok(classifySchedule(t("DOMESTIC HOT WATER TANKS", ["TAG", "GALLONS"]), { sheetLabel: "M003" }).includes("plumbing:equipment"), "domestic hot water tanks on an M sheet are plumbing");
is(t("FINISH PLAN GENERAL NOTES", []), ["flooring:finishes", "paint:finishes", "ceilings:finishes", "general:reference"], { sheetLabel: "A201" });

console.log("facets and filtering");
const tables = [t("DOOR SCHEDULE"), t("ROOM FINISH SCHEDULE", ["FLOOR", "WALLS"]), t("GLASS BLOCK SCHEDULE"), t("MYSTERY")].map((x, i) => ({ ...x, index: i }));
const mine = categoriesForTrades(["flooring", "glass block"]);
const cats = new Map(tables.map((x) => [x.index, tableCategories(x, { keywords: mine.keys.filter((k) => k.startsWith("kw:")) })]));
ok(cats.get(2).includes("kw:glass block"), "a keyword facet matches its title");
const facets = tradeFacets(cats, mine.keys);
ok(facets.map((f) => f.id).join(",") === "flooring,paint,doors,other,kw:glass block", "facets in taxonomy order, keyword last", facets.map((f) => f.id).join(","));
ok(facets.find((f) => f.id === "flooring").subs.some((s) => s.key === "flooring:base" && s.count === 0 && s.mine), "your trade's subs show even at 0");
ok(facets.find((f) => f.id === "doors").count === 2 && !facets.find((f) => f.id === "doors").mine, "counts per trade (the glass block schedule is glazing too)");
const sel = new Set(["flooring:finishes"]);
ok(tables.filter((x) => tableInTrades(cats.get(x.index), sel)).length === 1, "a selection keeps only its tables");
ok(tables.filter((x) => tableInTrades(cats.get(x.index), null)).length === 4, "null keeps every table");
ok(tables.filter((x) => tableInTrades(cats.get(x.index), new Set())).length === 0, "an empty selection keeps none");
ok(tradeSummary(null, facets) === "All trades" && tradeSummary(new Set(), facets) === "No trades", "summary: all, none");
ok(tradeSummary(new Set(["flooring:finishes", "kw:glass block"]), facets, { mineKeys: ["flooring:finishes", "kw:glass block"] }) === "My trades · Flooring, Glass Block", "summary: mine",
  tradeSummary(new Set(["flooring:finishes", "kw:glass block"]), facets, { mineKeys: ["flooring:finishes", "kw:glass block"] }));
ok(tradeSummary(new Set(["doors:doors"]), facets) === "Doors & windows", "summary: one trade");

console.log("a braced wall's panel is structural (live 2026-12-14)");
is(t("BRACE WALL-WOOD STRUCTURAL PANEL (WSP)", ["MARK", "TYPE", "LENGTH"]), ["structural:members"]);
is(t("BRACED WALL PANEL SCHEDULE", ["MARK", "METHOD", "LENGTH"]), ["structural:members"], { sheetLabel: "S-2" });
ok(classifySchedule(t("PANEL SCHEDULE LP-1", ["CKT", "LOAD", "BREAKER"])).includes("electrical:distribution"), "an electrical panel stays electrical");
// the indexer files it as a "reference" table with no trade: no path guesses Electrical from its "PANEL"
for (const [headers, sheetLabel] of [[[], ""], [[], "E-1"], [["MARK", "TYPE", "LENGTH"], "A-101"], [["PANEL", "NAILING", "EDGE"], "S-2"]]) {
  const ref = t("BRACE WALL-WOOD STRUCTURAL PANEL (WSP)", headers, { kind: "reference" });
  const got = tableCategories(ref, { sheetLabel });
  ok(got.length && !got.some((k) => k.startsWith("electrical:")), `a reference-kind braced wall panel on ${sheetLabel || "no sheet"} is not Electrical`, `got ${got.join(", ")}`);
  ok(classifySchedule({ ...ref, title: "BRACE WALL-WOOD STRUCTURAL PANEL (WSP)" }, { sheetLabel }).every((k) => !k.startsWith("electrical:")), "nor with a plain-string title");
}

console.log("export names");
ok(exportFileName([t("Door Schedule")]) === "door-schedule.csv" && exportFileName([t("A"), t("B")]) === "schedules-2.csv", "file names");

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall schedule trade checks passed");
