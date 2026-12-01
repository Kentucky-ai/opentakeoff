// Storage reads in decimal units (1 GB = 10^9 bytes), as the platform states its quotas: the Cloud Backup card said
// "of 46.6 GB" next to the platform's "50 GB included" (app e2e 2026-11-25). formatBytes is what Settings prints usage with.
import assert from "node:assert/strict";

const { formatBytes } = await import("../frontend/src/lib/workspaceExport.js");
assert.equal(formatBytes(50 * 10 ** 9), "50 GB", "the platform's 50 GB quota");
assert.equal(formatBytes(12.5 * 10 ** 9), "12.5 GB");
assert.equal(formatBytes(25 * 10 ** 9), "25 GB", "the $1 over-quota block");
assert.equal(formatBytes(1500), "1.5 KB");
assert.equal(formatBytes(999), "999 bytes");
assert.equal(formatBytes(2 * 10 ** 12), "2 TB");
console.log("ok storage is formatted in decimal units: 50 * 10^9 bytes reads 50 GB");
