// The Library prints a unit price with every decimal the estimate prices it at (W9: $0.01 for 0.005, $12.35 for 12.345).
import assert from "node:assert/strict";
import { formatPrice } from "../frontend/src/lib/displayFormat.js";

assert.equal(formatPrice(0.005), "$0.005");
assert.equal(formatPrice(12.345), "$12.345");
assert.equal(formatPrice(3.85), "$3.85");
assert.equal(formatPrice(4), "$4.00");
assert.equal(formatPrice(0.00125), "$0.00125", "a sub-cent price keeps all its decimals");
assert.equal(formatPrice(1.234567), "$1.234567");
console.log("library: a unit price prints as the estimate prices it");
