// `npm publish` from mcp/ would ship the backend's engine dependencies too. Publish the staged package instead.
console.error("Publish the staged package: npm run build && npm publish dist  (mcp/ itself is the repository's engine workspace).");
process.exit(1);
