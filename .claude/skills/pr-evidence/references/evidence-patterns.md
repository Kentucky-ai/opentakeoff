# Evidence patterns from merged PRs

Each section is one kind of change, the layout that worked, and the PR it comes from. Copy the shape, not the words
or the numbers: every figure in these examples belongs to its own PR. If you are gathering evidence for one of the PRs
quoted here, measure everything again and leave out any claim you could not rerun.

## Contents
- A visible bug fix: before/after table and paired screenshots (#736)
- A feature with many surfaces: the step table (#486)
- A flow: one recording plus a still per surface (#346)
- An engine or reader change: exact-output check, mutants, timing (#547)
- A measured claim: the conditions table (#486, #547)
- A test that fails without the fix (#736)
- Real plan sets at scale, main vs branch (#736)
- Running CI's jobs locally for a draft PR (#736)
- What was not verified (#486, #523)

## A visible bug fix: before/after table and paired screenshots

From [#736](https://github.com/Kentucky-ai/opentakeoff/pull/736). Say the setup in one sentence, give a table of what
differs, then the pictures in light and dark with a caption that says what to look at.

```markdown
**In the app.** I ran `main` and this branch side by side in local mode with a fictional 4-sheet set (M-101, M-102,
M-103, A-101). Then I renamed M-102 to "Boiler room" on the Documents tab and reloaded.

| | `main` | this branch |
|---|---|---|
| Groups after the rename | Architectural 1, Mechanical 2, **Unnumbered 1** | Architectural 1, **Mechanical 3** |
| Renamed row `sheet_no_before_name` | missing | `"M-102"` |

**Before the fix** (`main`): "Boiler room" sits alone under Unnumbered.

![Before the fix, light: Mechanical 2 sheets, Unnumbered 1 sheet](URL)
![Before the fix, dark: Mechanical 2 sheets, Unnumbered 1 sheet](URL)

**After the fix**: "Boiler room" stays under Mechanical, between M-101 and M-103.
```

Alt text says what the picture shows, so it still reads when an image fails to load.

## A feature with many surfaces: the step table

From [#486](https://github.com/Kentucky-ai/opentakeoff/pull/486). One row per state, including the unhappy ones (refused
clipboard, unreachable reader, feature flag off, cancel). The *Expected* column is written before capturing, so a
reviewer can see the screenshot was checked against something.

```markdown
| Step | Expected | Observed | Screenshot |
|---|---|---|---|
| Scanned page opened | Read offered | **Read page text** on the canvas | ![](URL) |
| First read | notice before any model bytes | notice; the only OCR request so far is `manifest.json` | ![](URL) |
| Clipboard refused | text kept, Copy works | "Couldn't copy automatically — use Copy below" | ![](URL) |
| `VITE_OCR=off` | no read UI, no OCR requests | none; text-layer search unchanged | ![](URL) |
```

Quote the interface text exactly in *Observed*. Network facts ("the only request so far is …") come from Playwright's
`page.on("request")` log, not from memory.

## A flow: one recording plus a still per surface

From [#346](https://github.com/Kentucky-ai/opentakeoff/pull/346), the example `CONTRIBUTING.md` points to. One recording of
the whole flow, end to end, then a still of each surface with a one-line caption.

```markdown
- [Recording (MP4, 0:48)](URL) — capture → caption → cross-sheet Place → source trace → name filter
  ![The whole flow, as a GIF preview](GIF-URL)
- ![Captures section empty](URL) — the Captures section empty, and the per-sheet list pointing to it
- ![A capture and its caption](URL) — a capture, its row, and the on-image source caption
```

Keep a recording under a minute where possible; cut idle time and say you did. A GPU or compositor effect that headless
Chromium hides (#329) needs a headed capture; say which.

## An engine or reader change: exact-output check, mutants, timing

From [#547](https://github.com/Kentucky-ai/opentakeoff/pull/547), the engine example `CONTRIBUTING.md` points to.

```markdown
## Evidence
- Exact-output gate, 24 sheets: **heal 24/24, endpairs 24/24, closures 24/24, 0-diff**.
- Room probe replay, 24 sheets / 548 probes: **548/548 identical** (SF, vertices, holes); 0 different.
- Tests: 37/37 (26 stage + 11 existing).
- Mutants fail as expected: no inflation, each inflation term, no 3×3, global-j endPairs, …

Reproduce: `node scripts/<check>.mjs --sheets evals/<set> --compare main`
```

An exact-output check runs the same inputs through `main` and the branch and diffs the full output (not a summary
number). Mutants: break the new code on purpose in each way a regression could, run the tests, and list which test
caught each. Revert the mutant afterwards; never commit one.

## A measured claim: the conditions table

Any "faster", "more accurate" or "uses less memory" needs its conditions next to the numbers.

```markdown
## Retime (median of 5, dump hooks off, Apple M4 16 GB)
| sheet | stage | before | after |
|---|---|---|---|
| A1-101 | endPairs | 412 ms | 38 ms |
```

Recall or accuracy numbers say the sample size and the answer key ("n = 2, one plan, with the vector text layer as the
answer key: 81.2% of searchable terms").

## A test that fails without the fix

From #736. Paste the failing assertion from the run against the old code. It is the shortest proof the test is real.

````markdown
`node scripts/test_project_workspace.mjs` against the code before the fix:
```
actual:   [ [ 'Mechanical', 2 ], [ 'Unnumbered', 2 ] ]
expected: [ [ 'Mechanical', 3 ], [ 'Unnumbered', 1 ] ]
```
````

## Real plan sets at scale, main vs branch

From #736. When the fix depends on what real drawings contain, script it over several sets and report counts for both
sides. Name public sets; describe private ones only by size ("a 10-page and a 99-page private set"), never by name.

```markdown
- 17 sets (the public Porterville ADU sample plus 16 private sets): `main` kept 0 of 44 renamed sheets in their group;
  this branch kept 44 of 44, in the same position. No other sheet moved.
```

## Running CI's jobs locally for a draft PR

From #736. Draft PRs skip the heavy CI jobs, so run their steps and report per job, with the commit.

```markdown
| Job | Result |
|---|---|
| backend (`OTP_STANDIN_MODE=replay`) | 9038 passed, 282 skipped, 3 failed; the same 3 fail on `main` here (listed above) |
| mcp (`npm run check && npm test`) | pass, 109 of 109 |
```

The job list and steps are in `.github/workflows/`; read them rather than guessing.

## What was not verified

From #486 and #523. Its own heading or a bold lead-in, naming each path and what covers it instead.

```markdown
**Unverified in the app:** the cases where the drawing index supplied the number need the Plan Indexer, so the free
reader can't reach them. The backend tests above cover them through `_resolved_identities`.

The race the generation guards against didn't reproduce in headless Chrome, with or without the guard. Its unit test is
the evidence.
```
