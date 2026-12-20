// Retain the created project and completed files across a form retry. File objects
// stay in this session only; the recovery link leads to the durable project.
//
// cancel() stops the upload in flight (the run rejects with reason "cancelled", which is not a failure); the files that
// finished stay done, and running again resumes where it stopped. uploadLabel()/uploadOutcome() turn progress and the
// end state into the words the New project page shows (UX audit #8: a normal upload never reads like a failure, and
// "Retry" appears only after something actually failed).
export function createProjectUpload(client) {
  let project = null, running = null, controller = null;
  const stored = { added: 0, pages_added: 0 };   // across every run (a retry continues the same batch)
  let batchSent = false;
  const completed = new Set();
  const refused = [];   // what the server named and did not store (a damaged PDF, a duplicate): the person is told
  return {
    get project() { return project; },
    refusedFiles: () => refused.slice(),
    completedCount: (files) => files.filter((f) => completed.has(f)).length,
    cancel() { controller?.abort(); },
    // `roleOf(file)`: the reader a file is for — "drawing" (the plan indexer) or "specification" (the spec indexer);
    // null lets the server sort it by its pages. The New project page has one box for each.
    // `onBatch(sums)`: the whole run ended with every file through, once: {added, pages_added} summed over the files (the page
    // sends ONE plans_uploaded for the set; each file's own upload sends none: batchEvent false).
    run(details, files, progress, onCreated, { roleOf = null, onBatch = null } = {}) {
      if (running) return running;
      controller = typeof AbortController === "function" ? new AbortController() : null;
      const signal = controller?.signal || null;
      running = (async () => {
        if (!project) project = await client.createProject(details);
        onCreated?.(project);
        // One bar for the whole set: each file uploads on its own, so its bytes are offset by the
        // files before it (otherwise the bar ran 0–100% once per file and started over).
        const grand = files.reduce((sum, f) => sum + (f.size || 0), 0) || 1;
        let before = 0;
        for (let i = 0; i < files.length; i++) {
          const file = files[i];
          if (!completed.has(file)) {
            if (signal?.aborted) throw cancelledError();
            const base = before;
            const result = await client.uploadDocuments(project.id, [file], (p) => {
              const loaded = Math.min(grand, base + (p.loaded || 0));
              progress?.({ ...p, fileIndex: i, fileCount: files.length, loaded, total: grand,
                pct: Math.min(100, Math.round((100 * loaded) / grand)) });
            }, roleOf?.(file) ?? null, { signal, batchEvent: false });
            for (const row of result?.skipped || []) refused.push({ name: row.name || file.name, reason: row.reason || "it was not stored", ...(row.code ? { code: row.code } : {}) });
            completed.add(file);
            stored.added += Number(result?.added) || 0;
            stored.pages_added += Number(result?.pages_added) || 0;
          }
          before += file.size || 0;
        }
        if (files.length && !batchSent) { batchSent = true; try { onBatch?.({ ...stored }); } catch { /* analytics only */ } }
        return project;
      })().finally(() => { running = null; controller = null; });
      return running;
    },
  };
}

function cancelledError() {
  const e = new Error("Upload cancelled.");
  e.reason = "cancelled";
  e.name = "AbortError";
  return e;
}

export const isCancelled = (e) => e?.reason === "cancelled" || e?.name === "AbortError";

// The progress line: "Uploading plan set — part 5 of 7", naming the file only when there are several.
export function uploadLabel(prog, fileCount = 1) {
  if (!prog) return "Preparing upload…";
  const what = fileCount > 1 ? `file ${prog.fileIndex + 1} of ${prog.fileCount} (${prog.file})` : "plan set";
  const part = prog.chunks > 1 ? ` — part ${prog.chunk} of ${prog.chunks}` : "";
  return `Uploading ${what}${part}`;
}

// What the page says once a run ends without opening the project: "stopped" after Cancel, "failed" after an error.
// `done` = files that finished. The project exists either way, so the person can open it or continue.
// What the page says when the project is made and every file went through, but the server did not store some of them
// ("a.pdf — the file is damaged…"): the project is not opened over the top of it, so the person reads which file and why.
export function refusedWords(rows) {
  // a refusal with a code reads plainly (live test 80): a text file renamed .pdf or an empty file, the same PDF again
  const plain = (r) => (r.code === "unreadable_pdf" ? "This file isn't a readable PDF" : r.code === "duplicate" ? "Already in this project" : r.reason);
  const list = (rows || []).map((r) => `${r.name} — ${String(plain(r) || "not stored").replace(/[.!?…]+$/, "")}`);
  return list.length ? `Not stored: ${list.join("; ")}.` : "";
}

export function uploadOutcome({ kind, name, done = 0, total = 0, error = "", pct = null }) {
  // how far it got: the share of the bytes for one file, the files done for several
  const got = total > 1 ? ` · ${done} of ${total} files uploaded` : Number.isFinite(pct) ? ` · ${pct} % of the plans uploaded` : "";
  if (kind === "cancelled") {
    return { tone: "info", title: "Upload stopped",
      text: `“${name}” was created${got}. Continue the upload to pick up where it stopped, or open the project and add files later.`,
      action: "Continue upload" };
  }
  return { tone: "danger", title: "Upload failed",
    // the server's reason is one sentence of its own: end it, so it never runs into the next (e2e ui-upload-recovery)
    text: `${error ? (/[.!?…]$/.test(error.trim()) ? error.trim() : `${error.trim()}.`) : "The upload did not finish."} “${name}” was created${got}; retrying continues from the last part that landed.`,
    action: "Retry upload" };
}
