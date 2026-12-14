// Writes docs/AGENT_WIKI.md from mcp/app/wiki.js, the pages agents read at takeoff://wiki, so people can read them on
// GitHub too. Run: node scripts/export_wiki.mjs   (CI-free; rerun after editing wiki.js)
import { writeFileSync } from "node:fs";
import { WIKI } from "../mcp/app/wiki.js";
const head = `# Agent wiki\n\nThese are the pages an AI agent reads over MCP at \`takeoff://wiki\` before it measures, generated from\n[\`mcp/app/wiki.js\`](../mcp/app/wiki.js) by \`node scripts/export_wiki.mjs\`. Edit \`wiki.js\`, not this file. The tool index\n(\`takeoff://wiki/tool-index\`) is built from the live tool catalog and is not copied here.\n\n`;
const body = WIKI.map((p) => `<a id="${p.key}"></a>\n\n` + p.text.replace(/^# /m, "## ")).join("\n\n---\n\n");
writeFileSync(new URL("../docs/AGENT_WIKI.md", import.meta.url), head + body + "\n");
console.log(`docs/AGENT_WIKI.md: ${WIKI.length} pages`);
