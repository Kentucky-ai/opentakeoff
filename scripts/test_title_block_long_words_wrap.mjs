// A page's title block in Portuguese (live check on 87dbe7050): on Bids at 1366 "AGUARDANDO UM RESULTADO" ran on into
// "TAXA DE SUCESSO" (and "PRÓXIMO VENCIMENTO" past its cell's rule), and at 1000 the note "nenhuma proposta em aberto
// tem data futura" ran into the next cell. A cell's caption and note were kept on one line whatever its width, so a long
// translation crossed the cell's own border. On a page (.pf) they wrap inside the cell, a word too long for it broken
// rather than crossing the rule. Checked in a browser in Portuguese and German at 1366 and 1000.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const css = readFileSync(new URL("../frontend/src/styles/platform.css", import.meta.url), "utf8");
assert.match(css, /\.pf \.set-tb-cell :is\(\.set-tb-label, \.set-tb-note\) \{ white-space: normal; overflow-wrap: anywhere; \}/,
  "a page's title-block caption and note wrap inside their cell");
const set = readFileSync(new URL("../frontend/src/styles/set.css", import.meta.url), "utf8");
assert.match(set, /\.set-tb-label \{ margin: 0; white-space: nowrap; \}/, "elsewhere (a sheet's preview) the caption is as before");
console.log("title block long words wrap: ok");
