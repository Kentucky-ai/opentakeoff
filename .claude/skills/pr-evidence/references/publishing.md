# Publishing evidence and updating the PR

## Where the files go

A PR body is Markdown; pictures and video need a URL. Publishing them is the agent's job, like capturing them: the
evidence branch below needs nothing but a push, so never hand the pictures back to the person to upload. The person
approves the push and the body; the agent does the rest. Three ways, in order of preference:

1. **An evidence branch (default).** `scripts/publish_evidence.sh <folder> evidence/pr-<n> [remote]` commits the
   folder to a branch with no code history and prints `https://github.com/<owner>/<repo>/raw/<commit>/<file>` for each
   file. Pinned to the commit, so a later push can't change what an old PR shows; on a branch of its own, so the PR's
   diff and the squash commit stay free of binaries. This is what #523 and #502 did.
   - Push to the repository the PR's head lives in (`head.repo.full_name`): a fork for an outside contributor, where
     they can push. A reviewer can see a public fork's files.
   - A repository's rules may limit branch names (a session may only push its own branch). Then use the allowed name
     and say so to the user.
   - Delete the branch only after the PR merges and only if the team wants that; the PR's pictures break when it goes.
2. **GitHub's own attachments.** Files attached to the PR are stored as `https://github.com/user-attachments/assets/…`
   and MP4 plays inline in the page. #346 used them. If the agent's tools can attach files to a PR (a GitHub CLI that
   supports it, or a browser session it may use), it can publish this way too. It is optional: the evidence branch
   already gives the reviewer every file, with the GIF playing inline and the MP4 one click away.
3. **Committed in the PR under `docs/`.** Only when the picture *is* documentation (a README capture in
   `docs/img/`, with the capture note `AGENTS.md` asks for). Not for review evidence.

Before publishing, look at every file once more for anything private: names in a workspace path, a real email in the
account menu, a customer file name in a tab. `publish_evidence.sh` refuses `.env` files, keys and files over 25 MB, but
it can't see a name in a screenshot.

## Embedding

```markdown
![After the fix, dark: Mechanical 3 sheets](https://github.com/<owner>/<repo>/raw/<commit>/after/01-documents-dark.png)
```

Side by side reads best as a table:

```markdown
| `main` | this branch |
|---|---|
| ![Before, light: Unnumbered 1](URL) | ![After, light: Mechanical 3](URL) |
| ![Before, dark: Unnumbered 1](URL) | ![After, dark: Mechanical 3](URL) |
```

A recording: the GIF inline and the MP4 as a link.

```markdown
[Recording, MP4, 0:48](MP4-URL): upload → rename M-102 → reload → the sheet stays under Mechanical.

![The flow as a GIF](GIF-URL)
```

Link the capture logs (`capture-*.json`) and the capture script from the "How this evidence was gathered" note, so a
reviewer can rerun it.

## Updating the PR body

1. Fetch the current body to a file: `gh api repos/{o}/{r}/pulls/{n} --jq .body > $E/body-before.md`.
2. Write the new body to `$E/body.md`. Keep the author's text; add the evidence and fix claims the evidence
   contradicts.
3. Show the user `diff -u $E/body-before.md $E/body.md` and wait for a yes.
4. `gh api -X PATCH repos/{o}/{r}/pulls/{n} -F body=@$E/body.md --jq .html_url`
5. Open the PR page (or fetch it) and check every image loads.

If the PR is someone else's, the update shows as yours: ask the user whether to edit the body or post the evidence as a
comment instead (`gh api repos/{o}/{r}/issues/{n}/comments -F body=@$E/evidence-comment.md`).

Pushing a branch, editing a PR body and posting a comment are all visible to others. Confirm each with the user the
first time, unless they already asked for it in so many words.
