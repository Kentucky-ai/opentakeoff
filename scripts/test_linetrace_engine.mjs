// The line-trace walker's own unit suites (lib/linetrace/index.ts, graph.ts,
// walk.ts — ported with the engine from OpenTakeoff, where they are the same
// files). They are node:test suites written in TypeScript; Node strips the
// types on import, and node:test sets a failing exit code on any failure.
// Run: node scripts/test_linetrace_engine.mjs
import "./linetrace/index.test.ts";
import "./linetrace/graph.test.ts";
import "./linetrace/walk.test.ts";
