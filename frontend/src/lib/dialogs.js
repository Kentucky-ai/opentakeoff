// In-app replacements for window.confirm / window.prompt (UI rewrite 2026-10-30, audit #38, #48, #56):
// styled, keyboard-complete, focus-trapped and announced; rendered by <DialogHost/> at the app root.
//
//   if (await confirmDialog({ title: "Keep 76 suggestions on 2 sheets?", body: <Summary/>, confirmLabel: "Keep 76" })) …
//   const name = await promptDialog({ title: "Level for A101", label: "Level", defaultValue: "Level 1" });  // null = cancelled
//
// `body` may be a string or a React node. tone "danger" styles the confirm button as destructive.

const listeners = new Set();
let current = null;

function open(spec) {
  return new Promise((resolve) => {
    if (current) current.resolve(spec.kind === "prompt" ? null : false);   // one dialog at a time: the older one cancels
    current = { ...spec, resolve: (value) => { current = null; emit(); resolve(value); } };
    emit();
  });
}

function emit() {
  for (const fn of listeners) fn(current);
}

export function confirmDialog({ title, body = null, confirmLabel = "Continue", cancelLabel = "Cancel", tone = "default" } = {}) {
  return open({ kind: "confirm", title, body, confirmLabel, cancelLabel, tone });
}

/** validate(value) → "" when the value is fine, else the sentence shown under the field (the dialog stays open). */
export function promptDialog({ title, body = null, label = "", defaultValue = "", placeholder = "", confirmLabel = "Save", cancelLabel = "Cancel", validate = null, inputMode } = {}) {
  return open({ kind: "prompt", title, body, label, defaultValue, placeholder, confirmLabel, cancelLabel, tone: "default", validate, inputMode });
}

export function subscribeDialog(fn) {
  listeners.add(fn);
  fn(current);
  return () => listeners.delete(fn);
}
