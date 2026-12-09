---
name: pr-evidence
description: Gather the evidence an OpenTakeoff pull request needs (before/after screenshots in light and dark, a screen recording of a flow, exact-output checks, before/after tables, test output that fails without the fix) and write it into the PR body with a note on how each piece was gathered, so a reviewer can check it without taking anyone's word for it. Use this whenever someone asks to add evidence, screenshots, a recording or a demo to a PR, to "prove", "verify" or "show" a change works, to fill in or fix up a PR description or the template's Evidence section, to get a PR ready for review, or hands over a PR number or link and asks for it to be reviewable. Also use it before opening a PR on this repository, even if evidence isn't mentioned.
---

# PR evidence

OpenTakeoff asks every pull request to show that it works (`CONTRIBUTING.md`, "The evidence bar"). This skill reads a
PR, works out what evidence its change needs, gathers it from the running app and the test suites, and writes it into
the PR body in the shape of `.github/pull_request_template.md`, with a short record of how each piece was made.

The point is not pictures for their own sake. A reviewer should be able to look at the PR and answer three questions
without running anything: *what was broken or missing, what does it do now, and how do I know the evidence is real?*
Everything below serves those three questions.

## The workflow

### 1. Read the PR and the change

```bash
gh api repos/{owner}/{repo}/pulls/{n} --jq '{title, body, head: .head.ref, head_repo: .head.repo.full_name, base: .base.ref, base_sha: .base.sha, sha: .head.sha, draft}'
gh api "repos/{owner}/{repo}/pulls/{n}/files?per_page=100" --jq '.[] | "\(.status)\t\(.additions)+/\(.deletions)-\t\(.filename)"'
```

Read the linked issue too (`Closes #N`). Check out the head branch locally and read the diff. Note what the PR body
already claims: every claim in it is something the evidence has to back or the body has to drop.

**Before is the PR's base, not today's `main`.** Compare the head (`head.sha`) with the commit the PR branched from
(`base.sha`), so the only difference is the PR's own code. If `main` has moved on since, say so in the note, and check
the PR still merges cleanly into current `main` (`git merge-tree`, or a trial merge in a worktree) and that the
related tests pass there.

If the user gives no PR (they are about to open one), use the current branch against `git merge-base HEAD origin/main`
and write the body to a file instead of a PR.

### 2. Decide what evidence the change needs

Sort the change by what it touches. Most PRs are more than one kind; collect evidence for each.

| The change touches | Evidence it needs |
|---|---|
| Something a person sees (panel, tool, dialog, export, canvas) | A screenshot of **each** surface changed, before (the base) and after (the branch), in light and dark |
| A flow (several steps, drag, a dialog sequence, a long read) | A short screen recording of the whole flow, plus a still of each surface |
| A bug fix | The failing output of the new test run against the code before the fix, then the passing run |
| An engine, reader, geometry or MCP tool | An exact-output check (same inputs, same answers, or the stated difference and why), the command that reproduces it, mutants or negative cases where cheap |
| A speed or accuracy claim | A before/after table with the conditions: which sheets, how many runs, median of N, machine |
| Backend-only, no visible change | Test output, an API before/after (request and the fields that changed), no screenshots needed |
| Docs only | A link to the rendered file on the branch; nothing else |

`references/evidence-patterns.md` has a worked example of each, taken from PRs that were merged. Read the section that
matches before you start capturing; it is faster than inventing a layout. The examples show the shape only: measure
every number yourself, and if the PR you are working on is one of the examples, don't copy its claims.

Write the plan down for the user in a few lines (what you will capture, on which plan, which states) before you spend
time capturing. If the user is there, let them correct it; if you are running unattended, go ahead and keep the plan
for the notes. If the change is visible but the PR is a refactor that should change nothing visible, the evidence is
that the before and after screenshots match.

### 3. Gather it

`references/capture.md` covers the mechanics: running the base and the branch side by side, signing the browser in,
screenshots at device scale 2 in light and dark, recording video with Playwright and turning it into an MP4 and a GIF,
and the checks CI runs. `scripts/start_app.sh` starts the app for any git ref in its own worktree and port, and
`scripts/capture_lib.mjs` opens it in Playwright, skips the first-run dialog, uploads a plan, takes named shots,
records facts and writes a log of what it did (commit, browser, viewport, each shot's caption, facts, API requests,
page errors). `scripts/video.sh` turns a recording into an MP4, a GIF and a contact sheet, and
`scripts/make_sheet_set.py` writes a fictional set with the sheet numbers and titles you choose.

Things that make the evidence trustworthy, and why:

- **Before and after from the same script.** Drive the base and the branch with one Playwright script and the same
  inputs. A reviewer can then trust that the only difference is the code.
- **Numbers from the run.** Read counts and fields from the page or the API in the script (`fact()`) and quote those,
  rather than reading them off a screenshot.
- **A real, shareable plan.** The bar asks for a real plan, not a synthetic drawing, because synthetic drawings hide the
  cases real title blocks and scans produce. Use the public sets that ship in the repo (the Porterville ADU sample in
  `backend/data/sample_project/`, `backend/tests/fixtures/os/`; `e2e/*-plan.py` generate known-size sheets) or a public
  bid set. When no shared plan has the shape the change needs (given sheet numbers, a discipline mix),
  generate one with `make_sheet_set.py` and say it is generated. Never a customer drawing, price or name.
- **Run the test against the old code.** A new test that was never seen to fail proves nothing. Copy the PR's test
  files into the base worktree, run them there, keep the failing output. A Node suite stops at its first failed
  assertion, so later new tests in it never run on the base: say so rather than claiming they all fail.
- **Pre-existing failures are run on the base too.** If a suite fails on the branch, run the same test on the base on
  the same machine. Report it as "fails the same way on the base" only if it does.
- **Say what you could not reach.** Paid paths (Plan Indexer, hosted models) can't run in the free local app. Say so,
  and name the test that covers them instead.

Keep everything in one evidence folder, `pr-evidence/pr-<n>/` under the scratchpad or `/tmp`, never in the working
tree, so evidence files can't land in the PR's own commits. Inside it, what gets published and what doesn't are kept
apart by name: hidden folders (`.run/` for worktrees, workspaces, tokens and logs, which `start_app.sh` uses; `.raw/`
for WebM and contact sheets) are never published, and everything else is. Look at the folder before publishing.

### 4. Look at what you captured

Open each screenshot, and look at each recording's contact sheet (`video.sh` makes one) or watch it, before
publishing. Check that it shows the claim (the right panel, the
changed number visible, not a loading spinner), and that nothing private is in frame: workspace paths with a person's
name, a real email in the account menu, a customer file name. Crop or re-shoot rather than publish and hope.

### 5. Publish the files

Images and video need a URL the PR body can point at. `references/publishing.md` explains the choices; the default is
`scripts/publish_evidence.sh`, which commits the folder to an orphan branch `evidence/pr-<n>` on the PR's head
repository and prints a raw URL for every file, pinned to the commit so later pushes can't change what the PR shows.
Pushing is visible to others: confirm with the user before the first push to a branch they did not already name.

### 6. Write the PR body

Follow `.github/pull_request_template.md`'s headings: **What and why**, **How I verified it**, **Evidence**, **Notes for
the reviewer**, **Checklist**. Keep what the author wrote; add to it and correct it, don't replace their voice.

The Evidence section ends with a **How this evidence was gathered** block. It is what lets a reviewer trust the rest:

```markdown
### How this evidence was gathered
- **Code:** the base, `main` at `abc1234`, and this branch at `def5678`, run side by side in local mode (`.claude/skills/pr-evidence/scripts/start_app.sh`).
- **Plan:** Porterville ADU Plan 3 (public set, `backend/data/sample_project/`), sheets A1-101 and A2-101.
- **Browser:** Chromium 158 (Playwright), headless, 1440×900 at device scale 2, light and dark color scheme.
- **Script:** the steps, in one line each, or a link to the script on the evidence branch.
- **Recording:** a separate run at 1440×900, real time, not sped up; idle frames cut at 0:12–0:31. Or: "sped up 2×".
- **Files:** `evidence/pr-736` at `9f8e7d6` (pinned).
- **Not verified:** the Plan Indexer path, which the free app can't reach; covered by `backend/tests/test_untitled_sheets.py`.
```

Then the checklist: tick a box only when the evidence above backs it, and write `n/a` with the reason for boxes that
don't apply (`n/a, mcp/ untouched`). Never tick the CLA box for the author.

Write the body to a file, show the user the diff from the current body, and update the PR only once they agree:

```bash
gh api -X PATCH repos/{owner}/{repo}/pulls/{n} -F body=@/path/to/body.md --jq .html_url
```

## Writing style

Write the way `CONTRIBUTING.md` asks docs to be written, because reviewers read many PRs and plain sentences are faster:
present tense, active voice, the real action ("click **Rename**"), interface text quoted exactly, numbers with their
conditions ("15 of 15 kept, `main` 0 of 15"). State limits and what you did not verify plainly, and write "unverified"
when you mean it. No "should work", "seems to", "e.g.", "just", "simply".

A correction is evidence too. If gathering the evidence shows the PR claims something false, say so in the body
("I first said X; it didn't hold in the real pipeline because Y; the second commit fixes it") and tell the user.
Don't quietly drop the claim.

## When to stop and ask

- The app won't start, or the flow can't be reached in the free app: say what blocked it, gather what you can (tests,
  API output), and mark the rest unverified. Don't fake a screenshot with a mocked page.
- The evidence contradicts the PR (the fix doesn't fix it): stop and report before writing the body.
- The PR is someone else's and you would push or edit its body: ask first.
