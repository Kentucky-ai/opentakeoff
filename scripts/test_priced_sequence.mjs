// lib/pricedSequence.js: an older priced-estimate response never replaces a newer one, and a reset
// (null after an edit) makes every request already in flight stale.
import assert from "node:assert/strict";
import { pricedSequencer } from "../frontend/src/lib/pricedSequence.js";

const answers = [];
const seq = pricedSequencer();
const client = seq.wrapApi({ other: () => "kept", pricedEstimate: () => new Promise((resolve) => answers.push(resolve)) });
assert.equal(client.other(), "kept");

let shown = "initial";
const show = (value) => { if (seq.accept(value)) shown = value; };

// edit A prices, edit B prices; B's answer lands first, then A's late one
const a = client.pricedEstimate("p1"), b = client.pricedEstimate("p1");
answers[1]({ total: 200 }); show(await b);
answers[0]({ total: 100 }); show(await a);
assert.deepEqual(shown, { total: 200 });

// a reset after an edit: the request started before it is stale, one started after is not
const before = client.pricedEstimate("p1");
show(null);
const after = client.pricedEstimate("p1");
answers[2]({ total: 300 }); show(await before);
assert.equal(shown, null);
answers[3]({ total: 400 }); show(await after);
assert.deepEqual(shown, { total: 400 });

// a value from elsewhere (an unstamped response) always applies
show({ total: 1 });
assert.deepEqual(shown, { total: 1 });
assert.equal(pricedSequencer().wrapApi({ x: 1 }).x, 1);
console.log("priced sequence: stale priced estimates never replace newer ones");
