# Contributing to OpenTakeoff

OpenTakeoff gets better every time someone who measures plans for a living, or builds the agents that do, sends a
change back. Bug reports, ideas, trade knowledge, docs fixes and code are all welcome, from people and from agents.

**The one rule that matters: a pull request shows that it works.** Estimators bid real jobs with this software, so
every PR carries evidence a reviewer can check without taking your word for it. [The evidence bar](#the-evidence-bar)
says what that means.

- [Ways to help](#ways-to-help)
- [Opening an issue](#opening-an-issue)
- [Your first pull request](#your-first-pull-request)
- [Set up the app from source](#set-up-the-app-from-source)
- [The checks](#the-checks)
- [The evidence bar](#the-evidence-bar)
- [How pull requests are reviewed and merged](#how-pull-requests-are-reviewed-and-merged)
- [Contributor License Agreement](#contributor-license-agreement)
- [Rules for code, data and docs](#rules-for-code-data-and-docs)
- [Agents as contributors](#agents-as-contributors)

The project's rules (who decides, how releases work, what gets a contributor removed) are in
[GOVERNANCE.md](GOVERNANCE.md). Everyone follows the [Code of Conduct](CODE_OF_CONDUCT.md).

## Ways to help

| You have | Do this |
| --- | --- |
| A bug | [Open a bug report](https://github.com/Kentucky-ai/opentakeoff/issues/new?template=bug_report.yml) |
| An idea for the app | [Open a feature request](https://github.com/Kentucky-ai/opentakeoff/issues/new?template=feature_request.yml), or start a [Discussion](https://github.com/Kentucky-ai/opentakeoff/discussions) if it's still loose |
| Knowledge of a trade the app doesn't serve well | [Fill in the trade suite form](https://github.com/Kentucky-ai/opentakeoff/issues/new?template=trade_suite.yml). No code needed |
| An agent that got stuck or misled | [Open an agent / MCP report](https://github.com/Kentucky-ai/opentakeoff/issues/new?template=agent_report.yml) with the transcript |
| A question | Ask in [Discussions](https://github.com/Kentucky-ai/opentakeoff/discussions) (see [SUPPORT.md](SUPPORT.md)) |
| A security problem | **Don't open an issue.** Follow [SECURITY.md](SECURITY.md) |
| Time to write code | Pick a [`good first issue`](https://github.com/Kentucky-ai/opentakeoff/labels/good%20first%20issue) or [`help wanted`](https://github.com/Kentucky-ai/opentakeoff/labels/help%20wanted) issue |

## Languages

The app's copy is translated (es, fr, pt-BR, de, it, pl, ru, hi, vi, zh-Hans, ja, ko). New copy goes through `tx("…")`
or `<Tx k="…" />`; run `node scripts/i18n_catalog.mjs --write` to add it to `en.json`. You do not translate it: on `main`
the i18n sync workflow machine-translates new strings (no secret to set), and the English shows until then. How languages
work, how to add one and how to run the sync locally: [docs/I18N.md](docs/I18N.md).

## Opening an issue

1. **Search first.** Check [open and closed issues](https://github.com/Kentucky-ai/opentakeoff/issues?q=is%3Aissue)
   so you don't file a duplicate. If you find yours, add a 👍 and any new detail to it.
2. **Use the form.** Choosing **New issue** shows the forms. Each one asks for what a maintainer needs to act on it.
3. **One problem per issue.** Two bugs are two issues.
4. **Make it reproducible.** Say the app version (**Help → About**), your operating system, the steps, what you
   expected and what happened. For a wrong quantity, give the measured and expected numbers and the sheet's scale.
5. **Keep private things out.** Issues are public. Crop client names, addresses and prices out of screenshots, and
   never attach a plan set you don't have the right to share.

**What happens next.** A maintainer labels the issue (`bug`, `enhancement`, `question`, `trade-suite` and so on),
usually within a few working days. `good first issue` and `help wanted` mean anyone may take it. An issue missing
what's needed to reproduce it gets a question; if there's no answer in 14 days it is closed and can be reopened any
time. Duplicates are closed with a link to the original. `wontfix` means the maintainers decided against it and said
why in the thread.

**Claiming an issue.** Comment that you'd like to work on it and link your CLA agreement (see
[below](#contributor-license-agreement)). A maintainer assigns it to you. If nothing happens on an assigned issue for
14 days, it may be reassigned.

## Your first pull request

1. **Agree on the shape first for anything big.** Typos, docs fixes and small bugs can go straight to a PR. A new
   tool, panel, model or anything that changes how the canvas feels starts as an issue or Discussion, so nobody builds
   the wrong thing.
2. **Agree to the CLA once** (see [below](#contributor-license-agreement)).
3. **Fork, then branch** from `main`. Name the branch for the change: `fix/door-count-on-rotated-sheets`,
   `feat/ceiling-grid-export`, `docs/contributing`.
4. **Make one change.** A feature, a fix or a refactor, not all three. Small PRs get reviewed quickly; mixed ones stall.
5. **Run [the checks](#the-checks)** that cover what you touched.
6. **Open the PR** against `main` and fill in every section of the
   [template](.github/pull_request_template.md): what and why, how you verified it, the evidence, and notes for the
   reviewer. Link the issue with `Closes #123`.
7. **Mark it a draft** if it's not ready, and say what's left.

**Commit messages** say what changed in plain words, the way the history does: `fix(mcp): reset the derived ceiling
wall-angle multiplier`, `feat(detect_rooms): letter-prefixed room numbers on request`, `docs: …`. The PR title becomes
the squash-merge commit, so make it read well.

## Set up the app from source

You need **Python 3.12** (not 3.13, the image-text reader has no build for it yet), **Node** at the version in
[`.nvmrc`](.nvmrc), and for the desktop shell, Rust (see [`desktop/README.md`](desktop/README.md)).

**Linux / macOS:**

```bash
python3.12 -m venv backend/.venv && backend/.venv/bin/pip install -r backend/requirements.txt -r backend/requirements-dev.txt pytest
(cd frontend && npm ci && npm run build) && (cd mcp && npm ci)
export OTP_LOCAL=1 SPLINE_WORKSPACE=$HOME/OpenTakeoff \
       SPLINE_SESSION_SECRET=$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))') \
       OTP_SECRET_KEY=$(python3 -c 'import secrets;print(secrets.token_urlsafe(24))')
cd backend && .venv/bin/python local_server.py
```

**Windows (PowerShell):**

On Windows, Python's `venv` puts executables in `Scripts\` rather than `bin/`. If your default `python` is 3.13+,
you can install Python 3.12 or create the venv with [`uv`](https://docs.astral.sh/uv/) (`uv venv backend\.venv --python 3.12 --seed`).

```powershell
python -m venv backend\.venv
backend\.venv\Scripts\pip install -r backend\requirements.txt -r backend\requirements-dev.txt pytest
cd frontend; npm ci; npm run build; cd ..
cd mcp; npm ci; cd ..

$env:OTP_LOCAL = "1"
$env:SPLINE_WORKSPACE = "$HOME\OpenTakeoff"
$env:SPLINE_SESSION_SECRET = (backend\.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(48))")
$env:OTP_SECRET_KEY = (backend\.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(24))")
cd backend; .venv\Scripts\python local_server.py
```

*(In **Git Bash** on Windows, use the `bash` commands above with `backend/.venv/Scripts/pip` and `.venv/Scripts/python`.)*

The server prints a one-use address (`http://127.0.0.1:<port>/api/local/session?code=…`). Open it within five minutes and that
browser is signed in. For frontend work, `cd frontend && npm run dev` serves the UI with hot reload.

A fresh clone or `git worktree add` has no JavaScript packages. Run `npm ci` in `frontend/` and `mcp/` first, or the
Node suites stop on `ERR_MODULE_NOT_FOUND` and saving measured geometry fails.

## The checks

These are what CI runs. Run the ones that cover your change before you open the PR:

```bash
node scripts/check_node_packages.mjs            # names any `npm ci` still missing
cd backend && python -m pytest -q -n auto       # backend tests
(cd frontend && npm run build)                  # frontend build
for f in scripts/test_*.mjs; do node "$f"; done # Node suites
(cd mcp && npm test)                            # MCP server, if you touched mcp/
```

Never weaken, skip or delete a test to make it pass. If a test is wrong, fix it in its own commit and say why in the
PR.

## The evidence bar

**A visible change** (a panel, a tool, a dialog, an export) needs:

- a screenshot of **each** surface you changed, and a short recording when the change is a flow;
- the flow exercised on a real, shareable plan (the public sheets in the repository's demo set are fine), not a
  synthetic drawing;
- the docs updated in the same PR when the steps a user follows change.

Example: [#346, image captures](https://github.com/Kentucky-ai/opentakeoff/pull/346): one recording of the whole flow
and a still of every surface, including the exported PDF.

**An engine, reader or MCP change** (geometry, quantities, a reader, a tool) needs:

- an **exact-output check**: the same inputs give the same answers before and after, or a stated difference and the
  reason;
- a **before and after table** for anything you say got faster or more accurate, with the conditions (which sheets,
  how many runs, median of N);
- **the command that reproduces it**, and a test for any change to the geometry code;
- negative cases or mutants where they're cheap, to show the test would catch a regression.

Example: [#547, room-engine scan pruning](https://github.com/Kentucky-ai/opentakeoff/pull/547): 24/24 sheets with
zero difference on the exact-output check, mutants that fail as expected, and a timing table per stage.

**Every PR ends with notes for the reviewer**: the coordinate spaces involved, limits you chose on purpose, and
anything you did not verify. Write "unverified" when you mean it. A passing test is not a person's approval, and a
synthetic fixture is not a real plan.

## How pull requests are reviewed and merged

- **Every PR is reviewed** by a maintainer ([CODEOWNERS](.github/CODEOWNERS) requests one automatically). Expect a
  first look within a few working days. Ping the thread politely after a week of silence.
- **CI must be green.** Fork PRs run the full CI with no secrets and a read-only token.
- **Every review conversation is resolved** before merge, by a fix or an answer.
- **Maintainers may push small fixups** to your branch to land it faster. Say so in the PR if you'd rather do them.
- **PRs are squash-merged**, so your branch history doesn't need to be tidy.
- **Your PR stays yours.** It merges under your name, credited to you.
- **A PR with no reply to review for 30 days** may be closed. It can be reopened when you're back.
- **Changes reach `main` by pull request, maintainers included.** See [GOVERNANCE.md](GOVERNANCE.md).

## Contributor License Agreement

Before your first PR can merge, read [CLA.md](CLA.md) and post this comment yourself, on the issue you're working on or
on your PR:

> I have read CLA.md and agree to it for this and my future contributions to OpenTakeoff.

You do this once; it covers your later contributions. Link that comment in later PRs. The CLA bot asks for it on your
first PR. A checked box, or a comment someone else posts for you, doesn't count. Reporting bugs, suggesting features
and joining discussions don't need it.

**If the agreement is missing**, a maintainer asks for it on the thread. After 7 days they post one reminder; after 14
days an unsigned PR is closed with a note that it can reopen once the CLA is signed, and any issue assignment is
released. Silence never counts as agreement.

## Rules for code, data and docs

**Data.** Use fictional fixtures. No customer drawings, vendor price books, real client, company or person names,
credentials, keys, private hostnames or `.env` files in code, tests, fixtures, screenshots or docs. Public bid sets
that anyone can download are fine for evidence. If you commit something private by mistake, tell a maintainer
privately at once; deleting it in a later commit does not remove it from the history.

**Free and paid.** This repository is the free, locally run app. Paid features run on Kentucky AI's servers and are
reached only through the signed-in account. Don't add code that calls private services directly, and don't move a
free feature behind the account. [AGENTS.md](AGENTS.md) has the exact lines.

**Vendor-neutral.** Generic, industry-typical rates and terms only. No manufacturer or product brand names in code,
docs or sample data (brand names printed on a public plan sheet in a screenshot are fine).

**Licences.** New dependencies must use a licence compatible with AGPL-3.0, and get a line in
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md). Don't copy code you don't have the right to relicense.

**Docs style.**

- Write to the reader, in the present tense and the active voice.
- Sentence-case headings. A heading is a public link target; if you rename one, fix the links to it.
- Name the real action: *click* a button, *choose* a menu item, *select* a shape, *press* a key, *enter* text.
- Quote the interface exactly, so a reader can search for it.
- No "e.g.", "etc.", "via", "just", "simply" or "easy".
- Pictures in docs are captures of the real app, not drawn or generated illustrations.
- Say what a thing does before how it's built. State limits and refusals plainly.

## Agents as contributors

Coding agents can open PRs under the same rules. Point yours at [AGENTS.md](AGENTS.md) before it edits anything. An
agent's PR still needs the evidence above, and the person who runs the agent posts the CLA agreement and answers
review.

---

OpenTakeoff is licensed under AGPL-3.0-only ([LICENSE](LICENSE)). Contributions made before the relicensing stay under
Apache-2.0.
