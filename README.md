<div align="center">

<img src="docs/img/brand/hero.svg" alt="OpenTakeoff: the scan star beside the wordmark, tracing the rooms of a floor plan on their wall faces" width="100%">

<h3>Measure plans, build estimates, send bids.<br>Let AI from the marketplace read the drawings when you want it.</h3>

<p>
<a href="https://kentucky-ai.com/download/"><img src="https://img.shields.io/badge/Download_for_Windows-0078D4?style=for-the-badge&logo=windows&logoColor=white" alt="Download for Windows"></a>
&nbsp;
<a href="https://app.kentucky-ai.com"><img src="https://img.shields.io/badge/Free_Kentucky_AI_account-1f7f86?style=for-the-badge" alt="Create a free Kentucky AI account"></a>
&nbsp;
<a href="#your-ai-agent"><img src="https://img.shields.io/badge/npx_opentakeoff--mcp-0e1a2e?style=for-the-badge&logo=npm&logoColor=62d4dc" alt="Run the MCP server"></a>
</p>

<p>
<a href="https://github.com/Kentucky-ai/opentakeoff/stargazers"><img src="https://img.shields.io/github/stars/Kentucky-ai/opentakeoff?style=flat&logo=github&label=stars&color=62d4dc" alt="GitHub stars"></a>
<a href="https://github.com/Kentucky-ai/opentakeoff/releases/latest"><img src="https://img.shields.io/github/v/release/Kentucky-ai/opentakeoff?filter=v*&label=release&color=62d4dc" alt="Latest release"></a>
<a href="https://www.npmjs.com/package/opentakeoff-mcp"><img src="https://img.shields.io/npm/dm/opentakeoff-mcp?label=npm%20downloads&color=62d4dc" alt="npm downloads"></a>
<a href="https://github.com/Kentucky-ai/opentakeoff/graphs/contributors"><img src="https://img.shields.io/github/contributors/Kentucky-ai/opentakeoff?color=62d4dc" alt="Contributors"></a>
<a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0-0e1a2e.svg" alt="License: AGPL-3.0"></a>
<img src="https://img.shields.io/badge/languages-EN_·_ES_·_FR-0e1a2e.svg" alt="Languages: English, Spanish, French">
</p>

<p>
<a href="#models-that-read-the-drawings"><b>Models</b></a> ·
<a href="#estimating-and-bidding"><b>Estimating &amp; bidding</b></a> ·
<a href="#the-marketplace"><b>Marketplace</b></a> ·
<a href="#your-ai-agent"><b>Your AI agent</b></a> ·
<a href="#everything-in-the-box"><b>Features</b></a> ·
<a href="#free-and-what-runs-on-kentucky-ai"><b>Pricing</b></a> ·
<a href="#install"><b>Install</b></a> ·
<a href="#contributing"><b>Contributing</b></a>
</p>

</div>

<br>

<p align="center"><img src="docs/img/app/doors.webp" alt="OpenTakeoff on a real floor plan: every door's swing drawn on the plan in its hardware set's colour, the door schedule open below, the Doors panel with the doors found and matched to the schedule" width="100%"></p>
<p align="center"><sub>A real plan in the desktop app: every door found, coloured by hardware set, matched to the schedule below.</sub></p>

## What it does

A **takeoff** is the measuring every construction bid starts with: how much wall, how much floor, how many doors and
fixtures, on which sheet, at what scale. OpenTakeoff does that job, and the estimate that follows it, on your own
computer.

<p align="center"><img src="docs/img/brand/how-it-works.svg" alt="How a takeoff runs: open the plan, set the scale, trace rooms on the wall faces, derive base and transitions, deliver a marked-up planset PDF" width="100%"></p>

## Models that read the drawings

OpenTakeoff has a **model marketplace**, and we ship new models to it constantly. Add a model once, and the whole
team and your AI agent can call it. Each model finds things on your plans for you, reads the schedules and legends
that go with them, and hands you a screen built for what it found. Finds land as suggestions: nothing is counted
until you keep it, and anything in a plan's existing (E) area is left out of the new work.

Here are three of them:

### Walls

<p align="center"><img src="docs/img/readme/walls.svg" alt="Wall detector: every wall traced and coloured by its wall type from the legend, running lengths per type, then switched from centreline to both faces" width="100%"></p>

Every wall run on the sheet, typed from the set's own wall-type legend. Take off the **centreline** or **both faces**,
set the wall height for wall area, and anything the legend can't type waits for your answer instead of guessing.

### Doors

<p align="center"><img src="docs/img/readme/doors.svg" alt="Door detector: each swing drawn in its hardware set's colour and matched to the door schedule, then one door's card with its elevation and hardware" width="100%"></p>

Every swing on the plan in its **hardware set's colour**, matched row by row to the door schedule. Openings, frames
and leaves count separately, and each door's card shows its schedule row, its elevation and its hardware.

### Windows

<p align="center"><img src="docs/img/readme/windows.svg" alt="Window detector: windows boxed in their mark's colour on an elevation, matched to the window schedule with size, operation, count and confidence" width="100%"></p>

Each window boxed in its **mark's colour** and matched to the window schedule: size, sill and head, how it opens, and
how sure the model is. A low-confidence find is asked about, never quietly counted.

**…and more every week.** Browse every model, with pictures of what each one gives you, in the
[Kentucky AI marketplace](https://app.kentucky-ai.com).

<details>
<summary><b>See them in the real app</b></summary>
<br>
<table>
<tr>
<td width="50%"><img src="docs/img/app/walls.webp" alt="The Walls panel on a real floor plan: walls coloured by type, 27 found, 16 typed from the legend, every wall listed with its confidence"></td>
<td width="50%"><img src="docs/img/app/windows.webp" alt="The Windows panel on a real plan: each window boxed in its mark's colour, matched to the window schedule"></td>
</tr>
<tr>
<td><img src="docs/img/app/door-card.webp" alt="A door's card: its swing on the plan, the door drawn from its schedule row, size, material, frame, rooms and hardware set"></td>
<td><img src="docs/img/app/wall-card.webp" alt="A wall's card: its run on the plan, its length and faces, and its wall type cut through from the legend"></td>
</tr>
</table>
</details>

## Estimating and bidding

The takeoff flows straight into the estimate, and the estimate into the bid, in the same app with no re-typing.

| | |
| --- | --- |
| **Estimate** | Company assemblies, price lists, labour rates and crews, waste rules and markups turn every measured quantity into cost. Import price lists, labour rates, vendor quotes and material lists, PDFs included |
| **Alternates** | Add-ons, deducts and alternates priced apart from the base bid, down to a single shape on the plan |
| **Bid** | Bid sheets (XLSX and PDF), bid summaries and proposals, ready to send. Every bid is kept as submitted, so you can see exactly what changed before the next one |
| **Bid board** | Bid dates, what's been sent, and what was won and lost. Bid invites from your mailbox land here with a one-click *Start a new job* |
| **Addenda & RFIs** | Record an addendum and see which sheet replaced which, matched by sheet number. Send RFIs and file the replies to the job |

## The marketplace

OpenTakeoff plugs into the **[Kentucky AI marketplace](https://kentucky-ai.com)**: models, LLMs and extensions for
construction, from Kentucky AI and from partners.

- **Add what you need.** Drawing models, the Plan Indexer, language models for the Assistant, mail and team
  extensions. The company owner adds them once, and every teammate and your AI agent can use them.
- **Pay per use, never a surprise.** There's no subscription. Every run tells you its price first, and you set a
  monthly limit.
- **New models all the time.** We and our partners ship new ones constantly. Each one has a page with pictures of
  exactly what it gives you.
- **Sell your own.** Built a model or an extension? [List it](https://kentucky-ai.com/#contact) and get paid each time
  it runs.

## Your AI agent

<p align="center"><img src="docs/img/readme/agent.svg" alt="A terminal starts the OpenTakeoff MCP server; an agent asks for a wall and drywall takeoff, calls the takeoff tools one by one, and leaves the priced result waiting for review" width="100%"></p>

OpenTakeoff's MCP server connects **Claude Code, Codex, Cursor, Claude Desktop, ChatGPT** or any MCP client to the
OpenTakeoff app on your computer: all 188 of the Assistant's tools, under the same guards. Your agent runs on your own AI
subscription and we charge nothing for it. What it draws lands as pencil for your review, and estimate changes wait for
your approval in the app.

```bash
npx -y opentakeoff-mcp
```

In the app, open **Settings → Account & AI → Connect your own AI agent**, then add the server to your client as a stdio
server. Setup for each client and the full tool list: [`mcp/`](mcp/README.md).

## Everything in the box

<table>
<tr>
<td width="33%" valign="top">

**📐 Measure anything**<br>
Areas, lengths, counts and deductions with calibrated scales. Conditions with their own colours and hatches, and
running totals as you draw.

</td>
<td width="33%" valign="top">

**💲 Turn it into a bid**<br>
Company assemblies, price lists, labour rates, vendor quotes and waste rules, then estimates, bid sheets, proposals
and RFIs you can export.

</td>
<td width="33%" valign="top">

**📑 Read the documents**<br>
Schedules, legends, room tags, callouts, revisions and spec books, searchable and linked back to the sheet they came
from.

</td>
</tr>
<tr>
<td valign="top">

**💬 Ask about the job**<br>
An Assistant that cites the sheet and the line for every answer, and runs takeoffs you review before anything is
kept.

</td>
<td valign="top">

**👥 Work as a team**<br>
Share projects in real time, with every edit attributed and reviewable.

</td>
<td valign="top">

**🔒 Yours, on your machine**<br>
Plans, projects and prices stay on your computer. Nothing leaves it unless you switch it on.

</td>
</tr>
<tr>
<td colspan="3" align="center">

**🌐 In your language: English · Español · Français.** The whole app is translated, and you switch language in
Settings.

</td>
</tr>
</table>

## Free, and what runs on Kentucky AI

**Free on your computer, no account needed:**

- opening plans and images, and every manual tool (measure, count, conditions, markups, scale);
- estimates, bids, proposals, RFIs, exports, projects and libraries, including importing price lists, labour rates,
  vendor quotes and material lists (PDF too);
- connecting Gmail or Outlook, and reading and sending mail;
- the door finder, which reads doors from the drawing's own linework, free and open source;
- the MCP server for your own AI agent.

**Pay as you go on a [Kentucky AI](https://app.kentucky-ai.com) account.** The account is free to create. You keep a
card on file and set a monthly limit.

| Feature | What it adds |
| --- | --- |
| **Plan Indexer** | Reads what the plans say and draw: sheet numbers and titles, search, printed scales, schedules, legends, room tags, callouts, revisions and spec books |
| **Model marketplace** | A growing library of models that read drawings, with new ones shipping all the time. Add one and your whole team and your AI agent can use it. Billed per use, and every run tells you the price first |
| **AI models** | The Assistant and automatic takeoffs, on the language model you choose (Claude, GPT, Gemini, DeepSeek, Kimi and more) |
| **Job mail** | Reads job mail from your connected mailbox: triage and auto-import of bid invites |
| **Teams** | Real-time project sharing through the Kentucky AI relay |

The company owner turns features on, and every team member can then use them. Where a feature is off, the app shows
an "Add" card in its place; it never quietly gives you a smaller answer.

## Install

**Windows:** [download it from kentucky-ai.com](https://kentucky-ai.com/download/) (or take `OpenTakeoff_*-setup.exe`
from the [releases](https://github.com/Kentucky-ai/opentakeoff/releases)) and run it. It installs for your user
only, is signed by Kentucky AI, and updates itself.

**Your AI agent:** `npx -y opentakeoff-mcp` (see [above](#your-ai-agent)).

<details>
<summary><b>From source</b> (Python 3.12 and Node 20+)</summary>

```bash
python3.12 -m venv backend/.venv && backend/.venv/bin/pip install -r backend/requirements.txt -r backend/requirements-dev.txt pytest
(cd frontend && npm ci && npm run build) && (cd mcp && npm ci)
export OTP_LOCAL=1 SPLINE_WORKSPACE=$HOME/OpenTakeoff \
       SPLINE_SESSION_SECRET=$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))') \
       OTP_SECRET_KEY=$(python3 -c 'import secrets;print(secrets.token_urlsafe(24))')
cd backend && .venv/bin/python local_server.py
```

Local mode serves one person, on loopback only. At start the server prints a one-time address
(`http://127.0.0.1:<port>/api/local/session?token=…`). Open it once, and that browser is signed in through an
HttpOnly, SameSite=Strict cookie, so no other program or web page on your computer can use the app. Python 3.12 is
required because the image-text reader has no build for 3.13 or later yet.

</details>

## Privacy: what OpenTakeoff sends

The desktop app checks for updates about once a day. It asks the Kentucky AI platform first and falls back to GitHub.
It sends:

- an **anonymous install ID**: a random UUID made on first launch, not tied to anything you made;
- the **app version**;
- your **operating system and CPU**;
- the **update channel**.

It sends nothing from your plans, projects, estimates or prices.

To turn it off, go to *Settings → Account & AI → What OpenTakeoff sends*. Updates work the same either way.

## How it's built

| Part | What it is |
| --- | --- |
| `backend/` | FastAPI on Python 3.12: projects as JSON files in a local workspace folder, the takeoff engines, the readers |
| `frontend/` | React 19 + Vite: the takeoff canvas, estimates, the Assistant |
| `desktop/` | The Tauri app that bundles both |
| `mcp/` | The MCP server for AI agents, and the shared JavaScript engines |

```bash
cd backend && python -m pytest -q -n auto           # backend tests
(cd frontend && npm run build)                      # frontend build
for f in scripts/test_*.mjs; do node "$f"; done     # node suites
```

The animated pictures in this README are drawn by [`scripts/readme_art.py`](scripts/readme_art.py).

## Contributing

Pull requests are welcome. Work on a branch and open a PR; the PR template lists the checks. Keep customer data,
vendor price books, real company or person names, and credentials out of the repository. See
[CONTRIBUTING.md](CONTRIBUTING.md) and the [Code of Conduct](CODE_OF_CONDUCT.md). If you find a security issue, please
report it privately ([SECURITY.md](SECURITY.md)).

<a href="https://github.com/Kentucky-ai/opentakeoff/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=Kentucky-ai/opentakeoff" alt="The people who have contributed to OpenTakeoff">
</a>

## Star history

<a href="https://star-history.com/#Kentucky-ai/opentakeoff&Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=Kentucky-ai/opentakeoff&type=Date&theme=dark">
    <img src="https://api.star-history.com/svg?repos=Kentucky-ai/opentakeoff&type=Date" alt="OpenTakeoff's GitHub stars over time" width="100%">
  </picture>
</a>

## License

OpenTakeoff is free software under the [GNU Affero General Public License v3](LICENSE). Copyright © 2026 Kentucky AI.
Third-party components keep their own licenses: see [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

<div align="center">
<br>
<img src="docs/img/brand/scan-star.svg" alt="" width="48"><br>
<sub>Made by <a href="https://kentucky-ai.com">Kentucky AI</a>. If OpenTakeoff saves you a takeoff, a ⭐ helps others find it.</sub>
</div>
