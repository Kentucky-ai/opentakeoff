# Collaboration migrations

Files use `NNNN_name.sql` and run in filename order during startup when `DATABASE_URL` is set. Applied filenames and checksums are recorded in `schema_migrations`. Never edit an applied migration; add a new numbered file. The runner serializes concurrent startups and rolls back the migration batch if any statement fails.

0001_collab.sql adds projects, versioned entities, an attributed change log, project membership and checkpoints. Schema creation alone does not move project data out of JSON; import and store switching arrive in later tasks.

0016_agent_chat_runs.sql adds owner-private assistant UI execution evidence. Its rows are separate from the project change log and never enable automatic tool execution on replay; see [run evidence](../../docs/AGENT_CHAT_RUNS.md).

The journal migration was renumbered while still unmerged to avoid upstream's numbered migrations. Earlier local draft stores may retain the old journal checksum; migration 0008 adopts their existing table/index without overwriting rows or that checksum. Production applied migrations remain immutable.
