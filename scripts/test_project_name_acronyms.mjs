// Retest G19: the project auto-name "Porterville Adu Prototypes" should keep the abbreviation upper-case ("ADU").
// lib/projectName.js keepAcronyms is applied wherever a project is named from a file (nameFromFile, the Assistant's
// intake, the sample project's upload).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { keepAcronyms, nameFromFile } from "../frontend/src/lib/projectName.js";
import { nameFromFile as intakeName } from "../frontend/src/lib/assistantIntake.js";

assert.equal(keepAcronyms("Porterville Adu Prototypes"), "Porterville ADU Prototypes");
assert.equal(nameFromFile({ name: "porterville-adu-prototypes.pdf" }), "Porterville ADU prototypes");
assert.equal(nameFromFile({ name: "Porterville Adu Prototypes.pdf" }), "Porterville ADU Prototypes");
assert.equal(nameFromFile({ name: "Clinic TI - Mep Set.zip" }), "Clinic TI - MEP Set");
assert.equal(nameFromFile({ name: "Hvac_Rfi_Cds.pdf" }), "HVAC RFI CDs");
assert.equal(intakeName("porterville_adu_prototypes.pdf"), "porterville ADU prototypes");
// ordinary words are left alone
assert.equal(keepAcronyms("Adult day center, Us and dot"), "Adult day center, Us and dot");
assert.equal(nameFromFile({ name: "A-101 Finish Plan.pdf" }), "A-101 Finish Plan");
const api = readFileSync(new URL("../frontend/src/api.js", import.meta.url), "utf8");
assert.match(api, /const name = keepAcronyms\(String\(first\?\.name/);
console.log("project name acronyms: ok");
