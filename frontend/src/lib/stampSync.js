// Serialize our full-library saves. A conflict blocks queued writes until a
// fresh read; it must never become a blind retry over someone else's library.
export function createStampLibraryWriter({ save, onSaved = () => {}, onError = () => {} }) {
  let rev = 0, generation = 0, active = 0, ready = false, tail = Promise.resolve();
  return {
    get busy() { return active > 0; },
    hydrate(lib) {
      ready = true;
      generation += 1;
      rev = Number.isInteger(lib?.rev) && lib.rev >= 0 ? lib.rev : 0;
      tail = Promise.resolve();
    },
    write(source) {
      if (!ready) {
        const error = new Error("Reload the stamp library before saving changes.");
        onError(error);
        return Promise.reject(error);
      }
      const snapshot = JSON.parse(JSON.stringify(source));
      const current = generation;
      active += 1;
      const pending = tail.then(async () => {
        if (current !== generation) return null;
        const saved = await save({ ...snapshot, rev });
        if (current === generation) {
          rev = saved.rev;
          onSaved(source, saved);
        }
        return saved;
      });
      tail = pending;
      pending.then(() => { active -= 1; }, () => { active -= 1; });
      pending.catch((error) => { if (current === generation) onError(error); });
      return pending;
    },
  };
}
