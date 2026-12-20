// No question markers on the plan (user, 2026-12-16: "Dont put markers on the screen for questions" — ~17 orange pins
// covered A3-101 right after the read, before any takeoff). Questions live in the Questions panel and the Questions
// page only. Run: node scripts/test_no_question_pins.mjs
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL(`../${p}`, import.meta.url), "utf8");
const canvas = read("frontend/src/pages/TakeoffCanvas.jsx");
const panel = read("frontend/src/components/CanvasQuestionsPanel.jsx");

assert.doesNotMatch(canvas, /<QuestionPins\b/, "the canvas draws no question pins");
assert.doesNotMatch(canvas, /\bQuestionPins\b/, "nor imports them");
assert.doesNotMatch(panel, /export function QuestionPins\b/, "the pin layer is gone");
assert.doesNotMatch(panel, /data-question-pin/, "no pin elements anywhere in the panel");
assert.equal(existsSync(new URL("../frontend/src/lib/questionPins.js", import.meta.url)), false, "its placement helper is gone");

// the questions themselves stay: the panel and its toggle are still on the canvas
assert.match(canvas, /<CanvasQuestionsPanel\b/, "the Questions panel is still there");
assert.match(canvas, /setSidePanel\(\(p\) => \(p === "questions" \? "" : "questions"\)\)/, "and its toggle");
console.log("no question pins ok");
