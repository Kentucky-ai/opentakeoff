# Whole-workspace export ("Download everything")

Every hosted company can download its whole workspace as one zip, so nothing is lost when hosting ends.
Code: `backend/workspace_export.py` (snapshot, zip stream, import), `backend/workspace_export_api.py` (route),
`frontend/src/lib/workspaceExport.js` and the **Download everything** card in Settings → AI & data.

## Who and where

- `GET /api/workspace/export` — a company admin's own session, the service token, or the owner seat.
  Never an agent token, estimator or lead (403); signed out is 401. It is a GET, so it also works on a
  read-only (lapsed) workspace. One export at a time per server process (409 while another runs).
- Settings → AI & data → **Download everything** (admin and owner seats): asks where to save first where
  the browser supports it and streams straight to that file; otherwise collects the zip and saves it.
  Shows progress against the `X-OTP-Export-Bytes` estimate.

## Scheduled folder backups

In **Settings → AI & data → Back up to my own folder**, a company manager chooses an existing private directory
outside the workspace and the public web files. After upgrading a hosted installation, a manager must save the
destination again before nightly backups resume. If an older installation wrote backups under a web root, move
those archives to private storage and check any copies served directly by the web server or its cache.

## The zip

```
workspace/<path>   every kept workspace file at its workspace-relative path
manifest.json      schema opentakeoff.workspace_export.v1
README.txt
```

`manifest.json`: `schema`, `app_commit`, `created`, `project_count`, `file_count`, `byte_count`, `storage_mode`,
`multi_replica`, `source`, `files` (`path`, `bytes`, `sha256` for each), `excluded` (path and reason; a folder
also has its file count), `redacted` (files with fields removed), and in a database mode `database_tables`
(rows per collaboration table written to `workspace/database_export/<table>.jsonl`; replica mode adds `r2_files`).

Never exported (each listed in `excluded`): `secrets/`, any `*.enc`, `.env*`, `*.pem`/`*.key`, `agent_tokens.json`,
`revoked_sessions.json`, `billing.sqlite3`, `sandbox.sqlite3`, `clerk_names.json`, `ai_calls.jsonl`, `.r2-cache/`,
`.git/` (the workspace history commits every file, secrets included), caches and runtime queues, lock/temp/partial
files, SQLite `-wal`/`-shm`/`-journal` (their databases are exported whole), backup bookkeeping and
`.postgres-backup.dump`. Database tables holding sessions, tokens, sign-in failures, rate limits, request receipts,
edit locks or the job queue are skipped, as is any future table whose name suggests credentials.
`otp_users.json` is kept with the `pw` password hashes removed.

## Consistency and size

Under every project write lock (then `main._ANN_LOCK`, then `store._LOCK`, the documented order), Postgres
documents are projected back to files with `collab.store.export_project`; in replica mode shared documents, event
streams and R2 files (materialised and sha256-checked) are written from one repeatable-read transaction, which also
reads the collaboration tables. Still under the locks, every file is hard-linked into
`<workspace>/.export-staging/<id>/` with its size recorded (SQLite through the online backup API). Locks are then
released and the zip streams from the staging folder in 1 MiB pieces with ZIP64 and data descriptors; the staging
folder is removed when the stream ends or the client disconnects. The upload quota skips
`.export-staging`.

## Operators

```
python scripts/workspace_export.py --out FILE                       # live, on the tenant (its env vars)
python scripts/workspace_export.py --out FILE --workspace DIR        # a stopped volume or restored copy, as is
python scripts/workspace_export.py --verify FILE                     # every file against the manifest
python scripts/workspace_import.py FILE DEST                         # open as a fresh files-mode workspace
```

The import refuses a non-empty destination, unsafe or unlisted paths, and any size/sha256 mismatch (removing what
it wrote). Seats arrive with an unusable password: set a new one for each with `scripts/otp_user.py`. Mailbox
connections are made again in Settings, and the Kentucky AI sign-in on the next start (the app keeps no AI key).

During restore, older archives can supply project data even if they include `folder_backup.json`, `.gitattributes`
or `.gitmodules`. The importer verifies and discards these files. It rejects archives containing Git repository
metadata such as a `.git` directory with files. Choose a backup folder on the destination machine after restoring.

