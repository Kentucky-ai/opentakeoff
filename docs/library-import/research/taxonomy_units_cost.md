# Importer research: taxonomy, abbreviations, units, waste, labor, AI cost, matching

Date of research: 2026-12-10. Web facts carry a URL. Items marked (KB) are from general estimating knowledge, not verified online in this pass; verify before treating as authoritative. Not legal advice.

---
## 1. Trade classification without AI

### 1a. Licensing: can we ship MasterFormat / OmniClass?

Findings (all fetched 2026-12-10):
- CSI's MasterFormat single-user EULA prohibits copying/distributing the product, removing CSI notices, using its trademarks without permission, and "Incorporate all or any portion of the CSI Product into commercial construction software". https://www.csiresources.org/mf-eula
- CSI/Crosswalk: "Using CSI standards in your end-user product or software requires a license." "Commercial use of MasterFormat, UniFormat, and OmniClass requires a current license." https://crosswalk.squarespace.com/licensing
- CSI's MasterFormat terms page points all license questions to masterformat@csinet.org; it says only "some resources available to subscribers only" and a limited lookup of numbers/titles exists for non-subscribers. https://www.csiresources.org/standards/masterformat/terms-of-use , https://www.csiresources.org/standards/overview
- Trade press (2026-05-29): CSI is moving to an annual subscription (CSI Dynamic Standards), and is reportedly suing software companies in the US and Canada over MasterFormat classifications; whether numbering systems/taxonomies are copyrightable is the open question. CSI says it owns 100% of MasterFormat, UniFormat and OmniClass. Source is one-sided (a critic); CSI disputes parts. https://www.buildingenclosureonline.com/articles/94893-construction-industry-revolts-over-new-csi-licensing-plan
- OmniClass: **I could not confirm "free with attribution".** Every CSI/Crosswalk page I found says OmniClass is licensed (three licensing options, enterprise quote via omniclass@csinet.org; included in a firm-wide subscription) and that commercial use needs a license. I could not fetch an OmniClass-specific EULA (the csiresources pages returned only a footer link to Terms & Conditions). The "free" memory is probably the older omniclass.org era; treat it as stale. https://www.csiresources.org/omniclass , https://crosswalk.squarespace.com/licensing

Recommendation (safe approach):
1. Do NOT ship the MasterFormat or OmniClass text, the 6-digit section lists, or level-2+ titles. Do not use OmniClass at all unless CSI grants a license in writing.
2. Ship an **app-owned trade taxonomy** with our own ids and our own wording (e.g. `trade: "finishes"`, label "Finishes (drywall, ceilings, paint, flooring)"). Our labels can be descriptive trade names ("Concrete", "Masonry", "Metals", "Wood & Plastics", "Thermal & Moisture Protection", "Openings", "Finishes", "Specialties", "Fire Suppression", "Plumbing", "HVAC", "Electrical", "Communications", "Electronic Safety & Security", "Earthwork", "Exterior Improvements", "Utilities"). Those are generic English trade names, but they are also the level-1 MasterFormat titles, so treat them as a risk-reduced rather than risk-free choice.
3. Keep the division *number* as an optional, user-visible mapping field only if counsel/CSI clears it. Safest interim: store an internal stable id and expose "CSI division no." as a user-editable column that is empty by default or filled by an optional user-supplied mapping file. Alternatively email masterformat@csinet.org to ask whether level-1 numbers+titles in software need a license (they say commercial use does).
4. The lexicon below uses division numbers only as working labels in this document; rename to your own ids in code.

### 1b. Algorithm (deterministic)

1. Normalize: lowercase; replace `″ " in. inch` with `"`; expand fractions; strip punctuation to spaces except `/ - # .`; tokenise; run abbreviation dictionary (section 2) so `gwb`, `gyp bd`, `sheetrock` all become `gypsum board`.
2. Score each division = sum of weights of matched phrases (phrase match beats single word; weight 3 for unambiguous phrase, 2 for strong word, 1 for weak/ambiguous token). Use word-boundary regex `(?<![a-z0-9])term(?![a-z0-9])`.
3. Negative/context rules (examples): `sc` is solid core only if a `door|dr` token is present, else schedule; `mc` is metal-clad cable only with `cable|awg|conductor|#\d+`, else moisture content; `cy` is cubic yard only as a unit token after a number; `pvc` + (`conduit|sch 40 elec|j-box`) -> 26, + (`dwv|sewer|sch 40 pipe|drain`) -> 22, + (`sdr|c900|water main|underground`) -> 33; `copper` + (`type l|m|k|pipe|tube`) -> 22/23, + (`thhn|wire|awg`) -> 26; `steel` + (`stud|track|25 ga|20 ga`) -> 09 (non-structural framing), + (`beam|w\d+x\d+|hss|angle|joist|deck`) -> 05; `door` + (`hm|hollow metal|wd|wood|sc|hc|frame|hardware`) -> 08; `insulation` + (`pipe|duct`) -> 22/23, else 07; `sealant|caulk` -> 07 unless `fire|firestop` (07 too). `fire` + `sprinkler|head|riser|standpipe|fdc` -> 21; `fire alarm|smoke detector|horn strobe|FACP` -> 28; `fire rated door` -> 08; `fire caulk/firestop` -> 07.
4. Winner = highest score; if top score < threshold or top two within 1 point -> `unclassified` (never guess). Return top 2 with scores so the UI can show a chooser. Add per-user override memory (supplier item code or normalized name -> trade) which beats the lexicon.
5. Use the unit as a weak signal: `CY` -> 03/31/32; `SQ` (roofing square) -> 07; `MLF/LF + conductor` -> 26; `SY` -> 09 (carpet) or 32 (sod/paving); `TON` -> 05/23 (rebar/AC) ; `MBF/BF` -> 06.

### 1c. Starter lexicon (>= 25 per major division; abbreviations first). `~` = prefix/stem match. [A] = ambiguous, needs context rule.

**03 Concrete**: concrete, conc, cast-in-place, cip, ready mix, readymix, rmx, psi / 3000 psi / 4000 psi, slab on grade, sog, slab, footing, ftg, foundation wall, grade beam, pier, pile cap, rebar, reinforcing, reinf, #3 #4 #5 ... #11 (when with `bar|rebar|grade 60`), grade 60, deformed bar, wwf, welded wire, wire mesh (slab), dowel, epoxy-coated, formwork, forms, form ply, sonotube, plyform, vapor barrier (under slab) [A], curing compound, hardener, admixture, fly ash, shotcrete, grout (non-masonry) [A], precast, tilt-up, post-tension / pt cable, cy [A], sidewalk/curb (-> 32), expansion joint filler, anchor bolt, anchor rod, embed plate [A -> 05], screed, pump truck.

**04 Masonry**: cmu, concrete masonry unit, block, concrete block, 8x8x16, 12x8x16, split-face, sf block, ground-face, brick, face brick, common brick, king brick, modular brick, mortar, type s mortar, type n mortar, masonry cement, grout (cells/ block cell fill) , bond beam, lintel block, joint reinforcement, ladder wire, truss wire, dur-o-wal (brand), masonry anchor, veneer tie, flashing (masonry) [A -> 07], weep, cavity wall, stone veneer, cast stone, cultured stone, limestone, granite panel, mortar net, rebar for cmu (vertical) [A], glass block, cmu cap, glazed block, fire brick, refractory.

**05 Metals**: structural steel, str steel, wide flange, w-shape, w12x26 (regex `\bw\d{1,2}x\d{2,3}\b`), hss, tube steel, pipe column, angle, l4x4x1/4 (regex `\bl\d+x\d+x`), channel, c-channel (heavy), mc/c shape `c\d+x\d+` , beam, girder, column, base plate, bearing plate, steel joist, bar joist, k-series, lh-series, joist girder, metal deck, steel deck, roof deck, floor deck, composite deck, b-deck, shear stud, nelson stud, cold-formed (structural), light-gauge structural, misc metals, misc iron, lintel (steel), shelf angle, handrail, guardrail, railing, stair stringer, steel stair, pan stair, ladder, bollard, embed, anchor bolt [A], ornamental metal, grating, checker plate, trench cover, expansion joint cover, a36, a992, a500, galvanized, galv, hdg, weld, bolt a325, canopy, steel fabrication, fab, erect.

**06 Wood & Plastics (wood, composites, millwork)**: lumber, 2x4, 2x6, 2x8, 2x10, 2x12, 4x4, 6x6 (regex `\b\d{1,2}x\d{1,2}\b` + `spf|df|hf|syp|stud|joist|rafter|plate|ptd`), spf, df, hem-fir, syp, #2, stud grade, kd, kiln dried, pt / ptd (pressure treated), treated lumber, plywood, ply, cdx, osb, sheathing, advantech, zip system, lvl, psl, glulam, glu-lam, i-joist, tji, open-web truss, roof truss, floor truss, blocking, backing, nailer, plate (sill/top), sill plate, sill seal [A -> 07], rafter, joist, header, fascia board, trim (wood), millwork, casework, cabinet, base cabinet, wall cabinet, countertop, plam / plastic laminate [A -> 09/06], solid surface, quartz [A], stool, crown molding, baseboard (wood), mdf, hardwood plywood, ac plywood, fire-retardant (frt) plywood, blocking frt, composite decking, trex, deck board, wood siding, hardie [A -> 07], wood stair, wd.

**07 Thermal & Moisture**: roofing, roof, shingle, asphalt shingle, ar shingle, modified bitumen, mod bit, sbs, app, built-up, bur, tpo, pvc membrane (roof), epdm, 60 mil, 45 mil, mechanically attached, fully adhered, ballasted, standing seam, metal roof, r-panel, flashing, counterflashing, coping, edge metal, gravel stop, gutter, downspout, scupper, roof drain [A -> 22], roof hatch [A -> 08/10], pitch pocket, insulation, batt, r-13, r-19, r-30, r-38, fiberglass batt, mineral wool, rockwool, roxul, safe n sound, spray foam, spf (spray foam) [A vs lumber spf], iso, polyiso, xps, eps, rigid insulation, tapered insulation, cover board, densdeck, dens-deck, vapor retarder, vapor barrier (wall/roof), air barrier, wrb, house wrap, tyvek (brand), peel and stick, building paper, felt, 15# felt, ice and water, ice & water shield, underlayment, sealant, caulk, caulking, backer rod, silicone, urethane sealant, firestop, fire stop, intumescent, expansion joint, waterproofing, dampproofing, bentonite, below grade membrane, eifs, dryvit, stucco [A], lap siding, fiber cement, hardiplank, metal wall panel, acm, mcm, louver [A -> 23], soffit, fascia (metal), roof curb [A], skylight (-> 08 glazing).

**08 Openings**: door, dr, hollow metal, hm, hm frame, hmf, kd frame, welded frame, borrowed lite, sidelite, transom, wood door, wd door, sc (solid core), hc (hollow core), flush door, stile and rail, fire rated door, 20 min, 45 min, 90 min, 3070 / 3'-0" x 7'-0" (regex `\b\d'-?\d+"?\s*x\s*\d'-?\d+`), 3680, 6870, overhead door, coiling door, roll-up, sectional door, dock leveler [A -> 11], storefront, curtain wall, aluminum frame, window, vinyl window, fixed lite, glazing, glass, igu, insulated glass, low-e, tempered, laminated glass, 1" igu, 1/4" clear, mirror [A -> 10/08], hardware, hdwr, hinge, butt hinge, continuous hinge, lockset, lock, mortise lock, cylindrical lock, deadbolt, exit device, panic bar, von duprin (brand), closer, door closer, lcn (brand), stop, wall stop, floor stop, kick plate, push plate, pull, threshold, weatherstrip, gasketing, astragal, flush bolt, coordinator, card reader [A -> 28], key, keying, cylinder, ic core, access door, roof hatch, auto operator, door operator, automatic door, revolving door, vision kit, lite kit, louver (door), door bottom, sweep, smoke seal.

**09 Finishes**: gwb, gyp bd, gyp, gypsum board, gypsum wallboard, drywall, sheetrock (USG trademark), 5/8 type x, type x, type c, mr / moisture resistant, green board, purple board, abuse resistant, impact resistant, dens glass / densglass (brand), cement board, durock, hardiebacker, shaftliner, tape and finish, level 4, level 5, joint compound, mud, corner bead, j-bead, l-bead, casing bead, control joint (drywall), metal stud, mtl stud, mtl stud, 3-5/8, 6", 20 ga, 25 ga, 18 ga, track, runner, furring, hat channel, resilient channel, rc-1, deflection track, plaster, lath, stucco [A], act, acoustical ceiling, ceiling tile, acp, 2x2, 2x4, grid, t-bar, main tee, cross tee, wall angle, suspension, hanger wire, armstrong (brand), usg, gyp ceiling, soffit (interior), paint, ptd, primer, latex, eggshell, semi-gloss, epoxy coating, stain, varnish, wallcovering, wc, vwc, vinyl wallcovering, fabric wall, flooring, floor, vct, lvt, lvp, luxury vinyl, sheet vinyl, rubber base, vinyl base, cove base, rubber tile, carpet, cpt, carpet tile, broadloom, ceramic tile, porcelain, ptl, cer tile, quarry tile, thinset, mastic, grout (tile), mortar bed, schluter, hardwood floor, wood flooring, laminate flooring, polished concrete, sealed concrete, epoxy floor, terrazzo, resinous, rubber flooring, athletic flooring, stair nosing, transition strip, reducer, baseboard (vinyl), wall base, acoustic panel, fabric wrapped panel, wood ceiling, linear ceiling, metal ceiling, baffle, cloud.

**10 Specialties**: toilet partition, tp, toilet accessories, grab bar, paper towel dispenser, soap dispenser, toilet paper holder, sanitary napkin, mirror (restroom), coat hook, signage, ada sign, room sign, letter, plaque, directory, lockers, locker, bench (locker), fire extinguisher, fe, fec, fire extinguisher cabinet, corner guard, wall protection, crash rail, bumper, flagpole, mailboxes, bulletin board, markerboard, whiteboard, tackboard, chalkboard, display case, awning, canopy [A], louver [A], wire mesh partition, operable partition, folding partition, movable wall, shelving [A], flag, cubicle curtain, access flooring [A], knox box, wall louver, visual display.

**21 Fire suppression**: sprinkler, sprinkler head, pendent, upright, sidewall, concealed head, k-factor, k5.6, k8.0, esfr, riser, standpipe, fdc, fire dept connection, fire department connection, fire pump, jockey pump, backflow (fire), osy valve, gate valve (fire), butterfly valve, flow switch, tamper switch, inspector's test, fm-200, novec, clean agent, dry pipe, preaction, deluge, wet system, black pipe sch 10, sch 40 black, grooved coupling, victaulic (brand), fire hose cabinet, hose valve, fire line, wet pipe, nfpa 13, sprinkler guard, escutcheon, hanger (sprinkler), seismic brace, fp.

**22 Plumbing**: plumbing, pvc dwv, dwv, abs, cast iron, no-hub, nh, hubless, soil pipe, sanitary, waste, vent, v, sewer, storm drain, copper, type l, type m, type k, cu, sweat, press fit, propress, cpvc, pex, pex-a, uponor (brand), manifold, domestic water, hot water, cold water, hwr, water heater, wh, tankless, circulator, expansion tank, prv, pressure reducing valve, backflow, rpz, ball valve, gate valve, check valve, balancing valve, water closet, wc [A -> wallcovering], toilet, lavatory, lav, sink, urinal, ur, floor drain, fd, roof drain, rd, cleanout, co, hose bibb, hb, wall hydrant, shower, tub, faucet, flush valve, carrier, trap, p-trap, grease interceptor, oil sep, sump pump, ejector, gas pipe, natural gas, black iron, sch 40, sch 80, hanger, clevis, riser clamp, pipe insulation [A], trap primer, mixing valve, eyewash, med gas, compressed air.

**23 HVAC**: hvac, rtu, rooftop unit, ahu, air handler, fcu, fan coil, vav, vav box, vvr, cav, diffuser, grille, register, return grille, linear diffuser, louver, damper, vd, fd [A], smoke damper, fire damper, fsd, duct, ductwork, galv duct, spiral duct, flex duct, flexible duct, rect duct, round duct, duct insulation, duct liner, duct wrap, ductboard, sheet metal, fitting, elbow [A], transition, plenum, exhaust fan, ef, supply fan, sf [A], return fan, rf, inline fan, cabinet fan, chiller, boiler, cooling tower, ct, pump, chws, chwr, hws, hwr, hydronic, black steel pipe, btu, mbh, tons, condensing unit, cu [A], mini split, ductless, vrf, vrv, heat pump, furnace, unit heater, uh, radiant, baseboard (fin tube), fin tube, controls, bms, ddc, thermostat, t-stat, tab, test and balance, refrigerant, line set, ref pipe, condensate, cond drain, erv, hrv, energy recovery, kitchen hood, hood, make-up air, mua, dedicated outdoor air, doas, coil, humidifier.

**26 Electrical**: electrical, emt, imc, rmc, rigid conduit, flex, flexible metal conduit, fmc, lfmc, liquidtight, whip, pvc conduit (sch 40/80 elec), conduit, c/o, ctr, mc cable, mc, ac cable, romex, nm-b, nm cable, thhn, thwn, xhhw, thhn/thwn, awg, #12, #10, #8, 12/2, 14/3, kcmil, mcm [A], copper conductor, cu wire, aluminum feeder, al, ground, grounding, bond, ground rod, gnd, junction box, j-box, jbox, pull box, handy box, 4" sq, 4-11/16, 1900 box, device box, outlet box, cover plate, plate, receptacle, recpt, duplex, gfci, gfi, tamper resistant, switch, sw, 3-way, dimmer, occupancy sensor, vacancy sensor, photocell, panel, panelboard, pnl, lighting panel, switchboard, swbd, mdp, mcc, xfmr, transformer, dry type, disconnect, safety switch, fused, breaker, cb, 20a, 1p, 3p, ats, generator, gen, ups, luminaire, fixture, light fixture, fxt, lighting, led, troffer, 2x4 led, 2x2 led, downlight, can light, high bay, exit sign, emergency light, em light, bug eye, wallpack, pole light, lighting control, relay, contactor, vfd [A -> 23], motor starter, cable tray, wireway, wiremold, surface raceway, strut, unistrut (brand), fitting, connector, coupling, ss (set screw), comp (compression), conduit body, lb, bushing, locknut, mounting hardware, fire alarm [-> 28].

**27/28 Comms & Safety/Security**: cat6, cat 6, cat6a, cat5e, utp, data, data cable, voice, patch panel, patch cord, jack, rj45, faceplate, data outlet, wap, wireless access point, idf, mdf, rack, cabinet [A], fiber, fiber optic, om3, om4, os2, smf, mmf, lc connector, ladder rack, j-hook, bix, 66 block, telecom, headend, cctv, camera, ip camera, nvr, vms, access control, card reader, door contact, request to exit, rex, electric strike, mag lock, maglock, intercom, paging, speaker, p.a., audio visual, av, projector, display, fire alarm, fa, facp, smoke detector, heat detector, pull station, horn strobe, h/s, strobe, notification appliance, duct detector, monitor module, control module, nac, sbs [A], sprinkler monitoring, mass notification, intrusion, burglar alarm, motion detector, glass break.

**31 Earthwork**: excavation, excav, backfill, bkfl, fill, borrow, import, structural fill, select fill, engineered fill, compacted, compaction, subgrade, subbase, base course, cab, crushed aggregate, aggregate, #57 stone, 57 stone, #4 stone, dense grade, gravel, sand bed, bedding, clearing, grubbing, strip topsoil, topsoil [A -> 32], cut, cut/fill, grading, rough grade, fine grade, haul, haul off, export, spoils, dewatering, shoring, trench, trenching, trench box, sheet piling, soldier pile, lagging, soil nail, erosion control, silt fence, inlet protection, construction entrance, rip rap, riprap, geotextile, fabric, geogrid, rock excavation, blasting, demolition [A], cy, bcy, ccy, lcy, proof roll, undercut, stabilization, lime, cement stabilization, piles, drilled shaft, caisson, auger cast.

**32 Exterior improvements**: asphalt, paving, hma, hot mix, bituminous, surface course, binder course, base asphalt, concrete paving, sidewalk, walk, curb, curb & gutter, c&g, ada ramp, detectable warning, truncated dome, striping, pavement marking, stall, parking, wheel stop, bollard (site) [A], fence, chain link, cl fence, ornamental fence, gate, slide gate, retaining wall, seg wall, modular block wall, landscape, landscaping, sod, seed, hydroseed, mulch, tree, shrub, plant, planting soil, topsoil, irrigation, sprinkler (irrigation) [A -> 21], drip, sleeve, pavers, paver, stamped concrete, play surface, site furnishing, bench (site), bike rack, trash receptacle, signage (site), crack seal, sealcoat, milling, overlay, tack coat, prime coat, aggregate base [A -> 31].

**33 Utilities**: water main, watermain, dip, ductile iron, c900, c-900, sdr 35, sdr 26, hdpe, fire line (underground), hydrant, fh, gate valve (underground), valve box, tapping sleeve, corporation stop, curb stop, meter, meter box, sanitary sewer, san, ss [A], manhole, mh, precast manhole, cleanout (site), lateral, wye, storm sewer, storm drain, rcp, reinforced concrete pipe, cmp, adS, n-12, hdpe storm, catch basin, cb [A], inlet, area drain, headwall, flared end section, fes, culvert, detention, retention, underground detention, stormtech, chamber, oil/water separator, lift station, force main, gas main, electrical duct bank, duct bank, handhole, hh, pull box (underground), transformer pad, manhole frame and cover, thrust block, bedding, pipe bedding, sleeve, tracer wire, warning tape, utility locate.

(Counts: each division above exceeds 25 entries.)

Implementation notes: store as JSON `{trade_id, phrases:[{re, w}], negative:[{re, penalty}], unit_hints}`; compile once; precompute per-division max possible; ~O(5k items x ~600 regexes) is a few hundred ms in Python, cache by normalized text; use a combined Aho-Corasick (pyahocorasick) or one alternation regex per division for speed.

---
## 2. Abbreviation and synonym dictionary (normalize BEFORE classify/match)

Format: variants -> canonical. Brand names (Sheetrock, Armstrong, Tyvek, Hardie, Victaulic, Unistrut, Romex, Durock, DensGlass, Von Duprin, LCN, Trex) are recognizable but are other companies' marks; map them to generic canonical terms for matching only, do not display as our own labels. Sources of general meaning: AIA/CSI drawing-abbreviation conventions and trade usage (KB); the brand-to-generic mapping is a product choice.

| # | Variants | Canonical |
|---|---|---|
| 1 | gwb, gyp bd, gyp board, gypsum wallboard, gypsum bd, drywall, dry wall, wallboard, sheetrock (USG), plasterboard | gypsum board |
| 2 | 5/8", 5/8 in, 5/8in, 5/8", 5/8-inch, .625, 0.625, 15.9mm | 5/8" |
| 3 | 1/2", 1/2 in, .5, 0.5, 12.7mm | 1/2" |
| 4 | 3/4", 3/4 in, .75, 19mm | 3/4" |
| 5 | 3/8", .375 | 3/8" |
| 6 | 1/4", .25 | 1/4" |
| 7 | 1-1/2, 1 1/2, 1.5, 1-1/2" | 1-1/2" (normalize mixed numbers to decimal for compare) |
| 8 | type x, typex, type-x, fire-rated board, fire code, fc, firecode | type x |
| 9 | type c, type-c | type c |
| 10 | mr, moisture resistant, mold resistant, green board, greenboard, purple board (brand style) | moisture resistant |
| 11 | ar, abuse resistant, impact resistant, ir | abuse resistant |
| 12 | dens glass, densglass, glass mat, gm, glass-mat | glass mat |
| 13 | cement bd, cement board, durock, hardiebacker, wonderboard, cbu | cement board |
| 14 | mtl, metl, mtl stud, metal stud, steel stud, ss stud, lgmf, cfmf, cold formed | metal stud |
| 15 | 3-5/8, 3 5/8, 362, 362s125 | 3-5/8" stud |
| 16 | 6", 600s, 600s162 | 6" stud |
| 17 | ga, gauge, g, 25ga, 25 g, 20ga, 18ga | gauge |
| 18 | oc, o.c., on center, on ctr, @ 16, 16" oc | on center |
| 19 | trk, track, runner, floor track, ceiling runner | track |
| 20 | act, acoustical ceiling tile, acoustic tile, ceiling tile, acp, lay-in, lay in | acoustical ceiling tile |
| 21 | grid, t-bar, tbar, suspension system, ceiling grid, main runner, cross tee, xt, mt | ceiling grid |
| 22 | hm, hollow metal, h.m., hmf, hm frame | hollow metal |
| 23 | sc, solid core, s.c. (with door) | solid core |
| 24 | hc, hollow core, h.c. (with door) | hollow core |
| 25 | wd, wood, w/d (with door) | wood |
| 26 | fd (with door/rating), fire door, fire rated door | fire-rated door |
| 27 | hdwr, hw, hardware, hdw | hardware |
| 28 | dr, door | door |
| 29 | frm, frame, fr | frame |
| 30 | pt, ptd, treated, pressure treated, p.t., acq, cca | pressure treated |
| 31 | kd, kiln dried, ht, heat treated | kiln dried |
| 32 | df, douglas fir, doug fir; syp, southern yellow pine; spf, spruce pine fir; hf, hem-fir | species codes |
| 33 | ply, plywd, plywood, cdx, sheathing | plywood |
| 34 | osb, oriented strand board | osb |
| 35 | lvl, laminated veneer lumber; psl; lsl; glulam, glu-lam | engineered lumber |
| 36 | cmu, c.m.u., conc block, concrete block, masonry block, block, cinder block (colloquial) | cmu |
| 37 | 8x8x16, 8" cmu, 8 in block | 8" cmu |
| 38 | conc, concrete, cip | concrete |
| 39 | rmx, ready mix, readymix | ready-mix concrete |
| 40 | psi, 3000 psi, 3 ksi, 4000 psi, 4 ksi, f'c | compressive strength |
| 41 | cy, c.y., cu yd, cubic yard, cuyd, yd3, yds | CY |
| 42 | sog, slab on grade, slab-on-grade, s.o.g. | slab on grade |
| 43 | rebar, reinf, reinforcing, rfmt, re-bar, deformed bar, grade 60, gr 60, a615 | rebar |
| 44 | #4, no. 4, no 4, 4 bar, #4 bar, 1/2" rebar (nominal) | #4 bar |
| 45 | wwf, wwm, welded wire fabric, welded wire mesh, 6x6 w1.4 | welded wire reinforcement |
| 46 | emt, electrical metallic tubing, thinwall | emt conduit |
| 47 | rmc, rgs, rigid, rigid steel conduit, galv rigid | rigid conduit |
| 48 | imc, intermediate metal conduit | imc conduit |
| 49 | fmc, flex, greenfield, flexible metal conduit; lfmc, liquid tight, sealtite | flexible conduit |
| 50 | mc, mc cable, metal clad, metal-clad cable, bx, ac cable | mc cable |
| 51 | nm, nm-b, romex (Southwire), non-metallic cable | nm cable |
| 52 | thhn, thwn, thhn/thwn, thwn-2, building wire, mtw | building wire (thhn) |
| 53 | awg, ga (wire context), #12, 12 awg, 12ga wire | awg |
| 54 | j-box, jbox, junction box, jct box, pull box, pb | junction box |
| 55 | recpt, rec, receptacle, outlet, duplex, plug | receptacle |
| 56 | gfci, gfi, gfi recpt | gfci receptacle |
| 57 | pnl, pnlbd, panelboard, panel, lp, rp | panelboard |
| 58 | xfmr, xformer, transformer | transformer |
| 59 | fxt, fixt, lf, luminaire, light fixture, lighting fixture | light fixture |
| 60 | led, led troffer, 2x4 led, 2x2 led | led luminaire |
| 61 | pvc, polyvinyl chloride; sch 40, sch40, schedule 40, s40; sch 80 | pvc / sch 40 / sch 80 |
| 62 | cpvc, chlorinated pvc | cpvc |
| 63 | pex, cross-linked polyethylene, pex-a, pex-b | pex |
| 64 | dwv, drain waste vent, d.w.v. | dwv |
| 65 | abs | abs |
| 66 | ci, cast iron, no hub, nh, hubless, mj | cast iron |
| 67 | cu, copper, type l, type m, type k, tp l | copper tube |
| 68 | dip, di, ductile iron, c151, c110 | ductile iron |
| 69 | hdpe, polyethylene pipe, pe pipe, dr 11 | hdpe |
| 70 | rcp, reinforced concrete pipe, class iii | rcp |
| 71 | cmp, corrugated metal pipe, cmpa | cmp |
| 72 | san, sanitary sewer, ss | sanitary sewer |
| 73 | wh, water heater, dwh | water heater |
| 74 | wc, water closet, toilet, commode (plumbing only; wc in finish context = wallcovering) | water closet |
| 75 | lav, lavatory, hand sink | lavatory |
| 76 | fd, floor drain; rd, roof drain; co, cleanout | drains |
| 77 | rtu, rooftop unit, package unit, packaged unit | rtu |
| 78 | ahu, air handling unit, air handler | ahu |
| 79 | vav, variable air volume box, vav box, vvt | vav box |
| 80 | fcu, fan coil unit, fan-coil | fan coil |
| 81 | fpc, fire pump controller (MEP) ; also "fire protection contractor" (division label) | fire protection (resolve by context) |
| 82 | fa, facp, fire alarm | fire alarm |
| 83 | ef, exhaust fan; sf, supply fan; rf, return fan | fans |
| 84 | sd, supply diffuser; rg, return grille; eg, exhaust grille | air devices |
| 85 | vct, vinyl composition tile | vct |
| 86 | lvt, lvp, luxury vinyl tile / plank | lvt |
| 87 | cpt, carpet tile, ct | carpet tile |
| 88 | ptd, pt (paint context), paint | paint |
| 89 | sw, sherwin, sherwin-williams, bm, benjamin moore (brands) | paint (brand tag) |
| 90 | eps, xps, iso, polyiso, polyisocyanurate | insulation type |
| 91 | r-19, r19, r 19 | R-19 |
| 92 | bur, built-up roof; mod bit, mb; tpo; epdm; pvc roof | roofing membrane |
| 93 | wrb, house wrap, tyvek (DuPont) | water-resistive barrier |
| 94 | caulk, caulking, sealant, silicone, urethane, polyurethane sealant | sealant |
| 95 | eifs, dryvit (brand), synthetic stucco | eifs |
| 96 | tp, toilet partition, toilet part. | toilet partition |
| 97 | fe, fec, fire ext, fire extinguisher | fire extinguisher |
| 98 | gc, general contractor ; mc (CM) ; sub | party (not item) |
| 99 | ea, each, ea., pc, pcs, piece | EA |
| 100 | lf, l.f., lin ft, linear ft, ln ft, lft | LF |
| 101 | sf, s.f., sq ft, sqft, square foot, sf. | SF |
| 102 | sy, s.y., sq yd, square yard | SY |
| 103 | sq, sqs, square(s) (roofing context) | SQ (100 SF) |
| 104 | msf, m sf, 1000 sf | MSF |
| 105 | mbf, mbm, mbd ft | MBF |
| 106 | ls, lump sum, l.s., lump | LS |
| 107 | hr, hrs, hour, mh, man-hour | HR |
| 108 | cwt, hundredweight | CWT |
| 109 | w/, w/o, incl, excl, nic, by others, nom, std, min, max, approx, typ, thk, dia, ø | stopwords / qualifiers |

Normalization rules that matter more than the list: strip `"` and `'` consistently; convert mixed numbers (`1-1/2`, `1 1/2`) and decimals to a single numeric form (store as number + unit); extract dimensions into attributes (thickness, width, gauge, pipe size, rating) and compare them as hard constraints (5/8 vs 1/2 board must NOT match); keep `x` in `2x4`/`4x8` tokens intact.

---
## 3. Unit conversion

Canonical units (store qty in canonical + original text): EA, LF, SF, SY, SQ, CY, CF, MSF, MBF/BF, LB, TON, CWT, GAL, HR, LS, plus M (=1000 of anything, priced "per M"), C (=100 of anything), MLF (=1000 LF, wire/conduit pricing), BOX/CTN/PKG/ROLL/BDL/PAL/SHT (package units, need parameters).

Pure (no parameter) conversions:

| From | To | Factor | Source |
|---|---|---|---|
| SY | SF | x9 | definition |
| SF | SY | /9 | definition |
| CY | CF | x27 | definition |
| SQ (roofing) | SF | x100 | https://www.certainteed.com/ or any roofing spec (KB) |
| MSF | SF | x1000 | definition |
| C | units | x100 | (KB) |
| M | units | x1000 | (KB) |
| MLF | LF | x1000 | (KB) |
| TON (short) | LB | x2000 | definition |
| CWT (US) | LB | x100 | definition |
| BF | cu in | x144 (1 ft x 1 ft x 1 in) | definition |
| MBF | BF | x1000 | definition |
| LB/TON for rebar | see below | | |
| gal | oz | x128 | definition |
| ft | in | x12 | definition |
| mm/m | in | /25.4 | definition |

Parameterized conversions (require extra attribute; if missing return `needs_param`, never guess silently):

| Conversion | Formula | Parameter | Notes / source |
|---|---|---|---|
| Sheets -> SF | n x (w x h in ft) | sheet size: 4x8=32, 4x10=40, 4x12=48, 4x9=36, 4x6=24 SF | drywall/plywood, definition |
| SF -> sheets | ceil(SF / sheet SF) | sheet size | add waste first |
| Studs/pieces -> LF | n x piece length | length from name (8', 10', 12', 20') | pipe/conduit/stud sticks: conduit 10', copper tube 10'/20', PVC 10'/20', steel stud 8-20' |
| Rebar LB <-> LF | LB = LF x weight/ft | bar size | table below |
| Rebar TON -> LF | 2000 / wt per ft | bar size | #4: 2000/0.668 = 2,994 LF/ton |
| SF -> CY (slabs) | CY = SF x thickness_in / 324 | thickness (in) | 324 = 27 x 12; 1,000 SF @ 4" = 12.35 CY |
| LF -> CY (footings/walls) | CY = LF x w_ft x h_ft / 27 | width, depth | |
| CY -> SF cover | SF = CY x 324 / thickness_in | thickness | |
| Gallons paint -> SF | SF = gal x coverage | 350-400 SF/gal typical (use label; many labels say 350-400); use 300 for rough, 250 for CMU/block | manufacturer product data (e.g. Sherwin-Williams/Benjamin Moore data sheets list "350-400 sq ft per gallon") (KB, verify against chosen spec sheet) |
| Boxes tile/flooring -> SF | SF = boxes x SF/box | pack coverage from item text ("15.5 SF/box") | pack coverage on product sheet |
| Carpet roll 12' wide: LF -> SY | SY = LF x 12 / 9 = LF x 1.3333 | roll width (12', 13'6", 15') | definition; carpet broadloom is 12' (also 13'6", 15') |
| SY -> LF of roll | LF = SY x 9 / width_ft | width | |
| Board feet | BF = T(in) x W(in) x L(ft) / 12 | actual or nominal dims | nominal 2x4x8 = 5.33 BF |
| Stud count from wall LF | studs = LF x 12 / spacing_in + 1 (+ corners/openings) | spacing (16, 24) | |
| Joint compound/screws/tape per SF of board | per 1000 SF: 1 box (4.5 gal) mud ~ ... | product ratios | defer; keep as assembly rules (KB) |
| Insulation batt bags -> SF | SF = bags x SF/bag | label | |
| Roofing bundles -> SQ | SQ = bundles / 3 | 3 bundles/square for architectural std (some 4) | |
| Wire reels -> LF | n x 500 or 1000 | reel length | THHN comes 500'/2,500' reels |
| Ton (HVAC cooling) | 12,000 BTU/h | n/a | different "ton" - flag by trade |
| LS | not convertible | | |
| EA | not convertible to area/length without parameters | | |

Rebar nominal weights, lb/ft (ASTM A615 / A615M standard bar table): #3 0.376, #4 0.668, #5 1.043, #6 1.502, #7 2.044, #8 2.670, #9 3.400, #10 4.303, #11 5.313, #14 7.65, #18 13.60.
Verified: #3 0.376, #4 0.668, #5 1.043 match Russel Metals' A615 listing https://www.russelmetals.com/en/company/russel-metals-atlantic/product/hot-rolled-steel-bars/reinforcing-bars-rebar/ ; #6 listed 1.50 at https://www.metalsdepot.com/steel-products/steel-rebar (consistent with 1.502). #7-#18 values are standard (KB) - confirm against Table 1 of ASTM A615 (not freely accessible; ASTM store https://store.astm.org/a0615_a0615m-16.html) or the CRSI manual before shipping. One calculator site shows #3 = 1.178 which is wrong - ignore.

Ambiguities to handle: `M` can mean 1000 (price per M) or meters (metric) - decide by context and presence of metric units; `SQ` is roofing square vs "sq" for square in "sq ft"; `C` = 100 only after a price or "per C"; `TON` HVAC vs weight; `CWT`; `BF` vs board feet; `CF` cubic feet vs "cf" for cost factor; `SF` also "supply fan". Always keep the original unit string and a confidence flag; show converted value with the formula in the UI.

---
## 4. Waste / overage factors

No single authoritative table exists; published ranges differ by definition (EPA discard rate vs. purchaser overage). Recommended defaults are order-overage values. Make every default user-editable and show it.

| Material | Typical overage | Notes | Source |
|---|---|---|---|
| Drywall (GWB) | 10% (range 10-15%); 12% measured on-site | complex rooms 15% | https://www.dep.pa.gov/Business/Land/Waste/SolidWaste/MunicipalWaste/Construction-Demolition-Waste/Pages/Construction-Waste.aspx (about 12% wasted), https://hammercalc.pages.dev/guides/waste-factor-guide/ (10%, complex 15-20%) ; EPA discard 10% https://archive.epa.gov/epawaste/inforesources/web/pdf/cd-meas.pdf |
| Hardwood/laminate flooring | 8-10% | 15-20% diagonal/herringbone | hammercalc guide |
| LVP/LVT | 10% | | hammercalc guide |
| VCT | 5-10% (KB) | | |
| Ceramic/porcelain tile | 10% (15% diagonal/small formats) | | hammercalc guide |
| Carpet (broadloom) | 10% (roll-width/seam layout driven; compute from roll cut) | carpet tile 5-10% (KB) | hammercalc guide |
| Paint | 5-10% (KB; spec coverage x coats governs) | | |
| Framing lumber | 5-10% (EPA discard 5% for wood products) | | EPA cd-meas |
| Plywood/OSB sheathing | 5-10% (KB) | | |
| Asphalt shingles | 10% simple gable; 15-20% hips/valleys | | hammercalc; EPA discard 10% |
| Roofing membrane (TPO/EPDM) | 5-10% (laps, overlaps) (KB) | | |
| Insulation batts | 5% (KB) | | |
| ACT | 5-10% (KB) | edge cuts | |
| Concrete (ready-mix) | 3-10%; typical order 5-10% over (KB) | EPA discard 3% for concrete in construction | EPA cd-meas; I found no published concrete order-overage table |
| Rebar | 3-5% lap/waste beyond detailed laps (KB) | steel discard 0% in EPA | EPA |
| Brick/CMU | 5% (EPA brick/clay discard 4%) | | EPA |
| Pipe/conduit | 5-10% (KB) | | |
| Wire | 5-10% (KB) | | |

---
## 5. Labor productivity for "labor in one sentence"

Honest status: web search did not surface an authoritative free production-rate table (RSMeans / Craftsman are paid). The rates below are rule-of-thumb starting defaults (KB) and MUST be shown as editable assumptions, not facts. Trade-press anecdote only: hanging 12-15 sheets/hr when the same people lift and fasten, ~30 sheets/hr in rhythm crews (https://buildermuse.com/residential/drywall-hanging-crew-productivity/ per search summary, unverified); piecework crews 30-50% faster than hourly. Peer-reviewed lead: Ehsas & Rybkowski (2025) on drywall/metal-stud productivity factors (https://iglc.net/Papers/Details/2362 is a related IGLC listing, not confirmed as the same paper). For real numbers, license RSMeans or let users enter their own crew rates.

Starter rates (per crew of 2 unless noted, 8 h day; verify):

| Activity | Rate | Unit |
|---|---|---|
| Hang 5/8" GWB walls | ~1,200-1,600 SF/day for a 2-person crew (~75-100 SF/MH) | SF |
| Hang GWB ceilings | ~800-1,000 SF/day per 2-person crew | SF |
| Tape/finish L4 (3-coat) | ~800-1,200 SF/day per finisher | SF |
| Metal stud framing (3-5/8, 8-10' walls) | ~150-250 LF/day per 2-person crew | LF |
| ACT grid + tile | ~600-1,000 SF/day per 2-person crew | SF |
| Paint walls, roll 2 coats | ~100-150 SF/hr per painter (~800-1,200 SF/day) | SF |
| VCT | ~400-700 SF/day per installer | SF |
| Carpet tile | ~600-900 SF/day per installer | SF |
| Ceramic tile floor | ~80-150 SF/day per setter | SF |
| EMT 3/4" | ~100-200 LF/day per electrician | LF |
| Pull 12 AWG THHN | ~1,500-3,000 LF/day per electrician | LF |
| Duplex receptacle | ~12-20 EA/day per electrician | EA |
| Rebar placing | ~1,000-1,500 LB/day per ironworker | LB |
| Place+finish slab on grade | ~1,000-2,000 SF/day per 4-5 person crew (varies hugely) | SF |

Math (deterministic):
```
units_per_day   = production_rate_per_unit_time  (convert hr->day by hours_per_day if needed)
crew_cost_day   = sum(person_count_i x hours_per_day x loaded_rate_i)   # foreman included as a person line
labor_cost/unit = crew_cost_day / units_per_day
labor_hours/unit= (crew_size x hours_per_day) / units_per_day
sentence: "~$X.XX/SF labor: crew of 2 at $Y/hr loaded, 1,200 SF/day (0.013 MH/SF)"
```
Edge cases to encode:
- "Per man" vs "per crew": store `rate_basis = per_person | per_crew`. If per_person, units_per_day = rate x crew_size. Never mix; surface the basis in the sentence.
- Rate stated per hour vs per day vs per shift: normalize with hours_per_day (default 8; allow 10).
- Overtime: if hours_per_day > 8 or OT premium selected, blended_rate = (8 x base + (h-8) x base x 1.5) / h; productivity falls on long OT (apply optional efficiency factor, default 1.0).
- Foreman: an explicit line (rate and count) in the crew; "working foreman" = produces at 100%, "non-working" = cost only (productivity unaffected).
- Loaded rate = base wage x (1 + burden%) ; burden typically 30-60% (taxes, insurance, benefits) (KB); show base vs loaded.
- Material-labor inclusion: unit price from a supplier is usually material only; labor sentence must be labeled "installed labor estimate".
- Waste does not apply to labor units (labor is on installed quantity).
- Difficulty factors (height, occupied space, small areas): optional multiplier on units_per_day (e.g. 0.8).

---
## 6. AI cost (extraction of tables from text)

Prices from official pages fetched 2026-12-10; per 1M tokens, standard (non-batch). Verify again before purchase; Google lite-tier prices change 2027-01-01.

| Provider / model | Input $/M | Output $/M | Source |
|---|---|---|---|
| Anthropic small tier (current) (prompts <=100k) | 0.10 | 0.50 | https://platform.claude.com/docs/en/about-claude/pricing |
| Anthropic small tier (current) (>100k) | 0.50 | 2.50 | same |
| Anthropic small tier (previous) | 1.00 | 5.00 | same |
| Anthropic mid tier (reference) | 2.00 | 10.00 | same |
| OpenAI OpenAI nano tier (a) | 0.05 | 0.40 | https://developers.openai.com/api/docs/pricing |
| OpenAI OpenAI nano tier (b) | 0.20 | 1.25 | same |
| OpenAI OpenAI mini tier (older) | 0.15 | 0.60 | same |
| OpenAI OpenAI mini tier (a) | 0.25 | 2.00 | same |
| OpenAI OpenAI mini tier (b) | 0.75 | 4.50 | same |
| Google Google lite tier (a) | 0.10 (text/image), 0.30 audio | 0.40 | https://aistudio.google.com/docs/pricing |
| Google Google lite tier (b) | 0.25 | 1.50 | same |
| Google Google lite tier (c) | 0.30 | 2.50 | same |

Discounts: Anthropic Batch API -50% (small tier batch $0.05/$0.25); prompt-cache reads 0.1x input (the small tier $0.01/M). OpenAI/Google also offer batch (listed on their pages).

Token assumptions (state as assumptions; measure with real files):
- A: 2-page supplier quote: 1,500 text tokens + ~500 prompt/schema = 2,000 in; ~40 line items x ~40 tokens JSON = 1,600 out.
- B: 10-page bid proposal: 8,000 text + 500 prompt = 8,500 in; ~75 items/sections = 3,000 out.
- C: 1-page scanned invoice (image input ~1,500 image tokens + 500 prompt = 2,000 in; ~20 items = 800 out). Image token counts vary by provider and resolution; OCR text route (local) would be ~600-1,000 tokens instead.
- newer Anthropic tokenizers yields ~30% more tokens for the same text than earlier models (Anthropic pricing page); add 30% to A/B input for the small tier if that applies to it.
- Reasoning ("thinking") tokens bill as output on OpenAI and Google newer families; set reasoning minimal/off for extraction or the output cost can multiply several times.

$ per call (input_tokens x in + output_tokens x out):

| Model | A: quote | B: 10-pg proposal | C: scanned invoice |
|---|---|---|---|
| Anthropic small tier (current) | $0.0010 | $0.0024 | $0.0006 |
| Anthropic small tier (previous) | $0.0100 | $0.0235 | $0.0060 |
| OpenAI nano tier (a) | $0.0007 | $0.0016 | $0.0004 |
| OpenAI nano tier (b) | $0.0024 | $0.0055 | $0.0014 |
| OpenAI mini tier (older) | $0.0013 | $0.0031 | $0.0008 |
| OpenAI mini tier (a) | $0.0037 | $0.0081 | $0.0021 |
| Google lite tier (a) | $0.0008 | $0.0021 | $0.0005 |
| Google lite tier (b) | $0.0029 | $0.0066 | $0.0017 |
| Google lite tier (c) | $0.0046 | $0.0101 | $0.0026 |
| Anthropic mid tier (ref) | $0.0200 | $0.0470 | $0.0120 |

Takeaway: on the cheap tiers an extraction call costs well under a cent ($0.0004-$0.01); 1,000 files is roughly $0.5-$10 on small models. The risk is not the price but accuracy on tables/scans, so budget a verify-and-flag UI rather than a bigger model. Retry/second pass can double these figures.

---
## 7. Open matching approach (5k items x ~200 conditions, CPU, <1 s)

Facts:
- potion-base-8M: MIT license, ~7.56M parameters, MTEB avg 51.32 vs 55.80 for all-MiniLM-L6-v2 (about 92%). Static token-lookup model, so token vectors never interact (no word order). https://huggingface.co/minishlab/potion-base-8M ; https://qdrant.tech/articles/embedding-at-the-speed-of-light/ (reports tens of thousands docs/s on CPU; ~14 microseconds single query).
- I did not find a published potion-vs-TF-IDF comparison on short item names, and could not run my own benchmark (scikit-learn/rapidfuzz not installed in this sandbox). Timing below for TF-IDF/rapidfuzz is an estimate from library characteristics, not measured here.

Assessment for item names like "5/8 Type X GWB" vs "Gypsum board 5/8″":
- The hard part is not semantics, it is (a) abbreviations (solved by the dictionary in section 2) and (b) numeric/attribute exactness (5/8 vs 1/2, 25 ga vs 20 ga, 3/4" vs 1"). Static and TF-IDF embeddings both blur numerics (tokens like "5/8" are rare/split), so attribute comparison must be done explicitly outside the embeddings.
- Static embeddings (potion) add generalization on unseen words and synonyms ("sheetrock" ~ "drywall") that the dictionary has not covered, but they are weak on codes, sizes and abbreviations (subword splitting), and add a ~30 MB model dependency and a Python package.
- TF-IDF char n-grams (sklearn, BSD) capture spelling variants, plural/abbrev prefixes and exact codes; sparse 5,000 x 200 cosine is a single sparse matmul, a few milliseconds after a ~0.1-0.3 s one-time fit (estimate). rapidfuzz (MIT) `process.cdist` with `token_set_ratio` over 1M pairs is on the order of 0.1-0.5 s multi-thread (estimate) - fine, or prefilter to top-20 by TF-IDF then rerank with rapidfuzz.

Recommendation:
1. Default (deterministic, no model download): normalize with the dictionary -> extract attributes (size, thickness, gauge, rating, material) -> TF-IDF char_wb n-grams (3-5) cosine for top-k candidates -> rerank with rapidfuzz `token_set_ratio` + `WRatio` -> apply attribute hard/soft constraints (mismatch on thickness/gauge/size = penalty or reject) -> thresholds: accept >= 0.85 auto-suggest, 0.6-0.85 ask user, < 0.6 none. Also use the trade classifier (section 1) as a filter (same trade bonus; different trade penalty) and learn from user confirmations (exact normalized-name memory first).
2. Optional third signal: potion-base-8M cosine, blended (e.g. 0.5 tfidf + 0.3 rapidfuzz + 0.2 potion) only if offline tests on a labeled set of ~300 real pairs show gain. Do not make it required. Verify its MIT license for the specific model version bundled and ship notice.
3. Evaluate on a labeled set (top-1 and top-3 accuracy) before shipping; keep latency budget: 5k items x 200 conditions is trivially under 1 s with sparse TF-IDF alone.

---
## Source list
- https://www.csiresources.org/mf-eula
- https://crosswalk.squarespace.com/licensing
- https://www.csiresources.org/standards/masterformat/terms-of-use
- https://www.csiresources.org/standards/overview
- https://www.csiresources.org/omniclass
- https://www.buildingenclosureonline.com/articles/94893-construction-industry-revolts-over-new-csi-licensing-plan
- https://platform.claude.com/docs/en/about-claude/pricing
- https://developers.openai.com/api/docs/pricing
- https://aistudio.google.com/docs/pricing
- https://huggingface.co/minishlab/potion-base-8M
- https://qdrant.tech/articles/embedding-at-the-speed-of-light/
- https://www.russelmetals.com/en/company/russel-metals-atlantic/product/hot-rolled-steel-bars/reinforcing-bars-rebar/
- https://www.metalsdepot.com/steel-products/steel-rebar
- https://archive.epa.gov/epawaste/inforesources/web/pdf/cd-meas.pdf
- https://www.dep.pa.gov/Business/Land/Waste/SolidWaste/MunicipalWaste/Construction-Demolition-Waste/Pages/Construction-Waste.aspx
- https://hammercalc.pages.dev/guides/waste-factor-guide/
- https://buildermuse.com/residential/drywall-hanging-crew-productivity/
