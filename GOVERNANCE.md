# Project rules

How OpenTakeoff is run: who decides, how changes land, how releases ship, and what's expected of everyone who takes
part. [CONTRIBUTING.md](CONTRIBUTING.md) is the how-to; this page is the rules behind it.

## Who decides

- **Kentucky AI owns the project** and has the final say on its direction, licence and releases.
- **Maintainers** review and merge pull requests, triage issues and cut releases. They're listed in
  [CODEOWNERS](.github/CODEOWNERS).
- **Contributors** are everyone who files an issue, answers a question or sends a PR. Contributors who send steady,
  high-quality work can be invited to become maintainers.
- Decisions are made in the open, on the issue, PR or Discussion, with the reason written down. A decision someone
  disagrees with can be reopened with new information, once.

## How changes land on `main`

1. **Every change reaches `main` through a pull request, maintainers included.** No direct pushes.
2. **Every PR has a reviewer other than its author,** and meets the [evidence bar](CONTRIBUTING.md#the-evidence-bar).
3. **CI is green** before merge. A red check is fixed, not bypassed.
4. **Large changes are agreed first.** Anything that removes features or docs, moves a free feature behind the
   account, changes the licence or touches more than a few hundred files gets an issue or Discussion and an owner's
   yes before the PR is merged.
5. **PRs are squash-merged** with a title that says what changed. The contributor keeps the credit.
6. **History is never rewritten on `main`.** No force-pushes and no deleted history. Mistakes are fixed forward with a
   new commit. If a secret is ever committed, it is revoked at once, and any history clean-up is an owner's decision.

## Releases

- Versions follow [semantic versioning](https://semver.org): a major for breaking changes, a minor for new features,
  a patch for fixes. The desktop app and the MCP server (`opentakeoff-mcp`) are versioned separately.
- Every release has notes saying what changed, what broke and how to move to it (see
  [`mcp/CHANGELOG.md`](mcp/CHANGELOG.md) and [`mcp/MIGRATION.md`](mcp/MIGRATION.md)).
- Release builds come from CI on tagged commits, never from someone's computer.
- A broken release is fixed with a new patch release, not by replacing files on an existing one.

## Free and paid

The app in this repository is free and runs on your own computer. Paid features run on Kentucky AI's servers and are
reached only through a signed-in Kentucky AI account. A feature that is free today is not moved behind the account
later. A paid feature without access says so; it never quietly gives a smaller answer. See
[AGENTS.md](AGENTS.md#free-and-paid).

## What's never allowed in the repository

- Customer drawings, real client or company names from private jobs, vendor price books, or prices from real bids.
- Credentials, API keys, tokens, private hostnames or internal infrastructure scripts.
- Code or assets you don't have the right to license under AGPL-3.0.
- Pictures that misrepresent the app: docs show real captures and say how they were made.

If you find any of these, report it privately to a maintainer (see [SECURITY.md](SECURITY.md)) rather than in a public
issue.

## Conduct and enforcement

Everyone follows the [Code of Conduct](CODE_OF_CONDUCT.md). Maintainers may hide comments, lock threads, close spam,
and warn, suspend or ban a contributor who breaks it. Reports go to the contact address in the Code of Conduct and
are handled privately.

## Changing these rules

These rules change by pull request like everything else, with an owner's approval.
