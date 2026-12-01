#!/usr/bin/env node
// opentakeoff-mcp — the OpenTakeoff MCP server. stdout is the MCP wire: nothing else may print there.
console.log = console.error.bind(console);

const { StdioServerTransport } = await import("@modelcontextprotocol/sdk/server/stdio.js");
const { buildServer } = await import("./app/server.js");
const { openBrowser } = await import("./app/open.js");
await buildServer({ openUrl: openBrowser }).connect(new StdioServerTransport());
