# OpenTakeoff documentation

| You want to | Read |
| --- | --- |
| Install and use the app | The [README](../README.md); the app's own **Help → User guide** and **Take the tour** |
| See a real session, with what was measured and how it was recorded | [`demo/mt-orab-1129.md`](demo/mt-orab-1129.md) |
| Connect your own AI agent (Claude Code, Codex, Cursor, ...) | [`../mcp/README.md`](../mcp/README.md), then [`../mcp/MIGRATION.md`](../mcp/MIGRATION.md) if you used the 0.9 server |
| Know what an agent reads before it measures | [`AGENT_WIKI.md`](AGENT_WIKI.md) (the `takeoff://wiki` pages) |
| Understand the agent runtime | [`AGENT_ARCHITECTURE.md`](AGENT_ARCHITECTURE.md) |
| Know what's free and what runs on Kentucky AI | [`KENTUCKY_AI_ACCOUNT.md`](KENTUCKY_AI_ACCOUNT.md), [`PLAN_MODELS.md`](PLAN_MODELS.md) |
| Inspect the vector-graph linework classifier model card (#628) | [`models/VECTOR_GNN_MODEL_CARD.md`](models/VECTOR_GNN_MODEL_CARD.md) |
| Check the 1.0 app against the 0.9 open-source app | [`MCP_PARITY.md`](MCP_PARITY.md), [`UI_PARITY.md`](UI_PARITY.md) |
| Read the revisions/addenda research and build plan (Dec 2026) | [`research/REVISIONS_ADDENDA_RESEARCH.md`](research/REVISIONS_ADDENDA_RESEARCH.md), bugs in [`research/REVISIONS_ADDENDA_BUGS.md`](research/REVISIONS_ADDENDA_BUGS.md) |
| Get a company's own prices into the Library (the drop box: research, design, test corpus and results, Dec 2026) | [`library-import/research.md`](library-import/research.md), [`library-import/design.md`](library-import/design.md), [`library-import/testing.md`](library-import/testing.md) |
| Move projects in or out | [`WORKSPACE_EXPORT.md`](WORKSPACE_EXPORT.md) |
| Get help | [`../SUPPORT.md`](../SUPPORT.md) |
| Open an issue or a pull request | [`../CONTRIBUTING.md`](../CONTRIBUTING.md), the [PR template](../.github/pull_request_template.md) |
| Know the project's rules | [`../GOVERNANCE.md`](../GOVERNANCE.md), [`../CODE_OF_CONDUCT.md`](../CODE_OF_CONDUCT.md), [`../SECURITY.md`](../SECURITY.md), [`../CLA.md`](../CLA.md) |
| Work on the code (people and agents) | [`../AGENTS.md`](../AGENTS.md) |

**Before 1.0.** Until Dec 1, 2026 this repository held the browser app (`web/`), its server (`server/`) and the
takeoff protocol (`protocol/`), with their own guides and wiki. 1.0 replaced them with the desktop app. The old docs
are in the history at commit [`bcabadca`](https://github.com/Kentucky-ai/opentakeoff/tree/bcabadca); old projects
import into 1.0.
