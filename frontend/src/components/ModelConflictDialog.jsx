import { useEffect, useRef, useState } from "react";
import { fieldWord, flagValue } from "../lib/editFlags.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

// numbers read like the estimate ("4,520", "$12.50"), never a raw object
const value = (v, field = "") => (v === null || v === undefined || v === "" ? "empty" : flagValue(v, field));

export default function ModelConflictDialog({ conflicts, onResolve, cas = false }) {
  const dialog = useRef(null);
  const [choices, setChoices] = useState({});
  useEffect(() => { dialog.current.showModal(); }, []);
  return (
    <dialog ref={dialog} className="model-conflict-dialog" aria-labelledby="model-conflict-title"
      onCancel={(event) => { event.preventDefault(); onResolve(null); }}>
      <h2 id="model-conflict-title">{cas ? tx("This quantity is accepted — check before you change it") : tx("Review estimate changes")}</h2>
      {cas && <p className="model-conflict-cas">{tx("An accepted quantity only saves against the value you were looking at. Someone changed it while you were editing, so nothing was saved yet. Keep theirs, or apply yours on top of theirs.")}</p>}
      {conflicts.map((conflict, i) => (
        <fieldset key={i}>
          <legend>{conflict.changed_by || tx("Another editor")} {" "}<Tx k={"changed <0/> <1/>to <2/> while you were editing."} c={[fieldWord(conflict.field), conflict.base !== null && conflict.base !== undefined ? `from ${value(conflict.base, conflict.field)} ` : "", value(conflict.theirs, conflict.field)]} /></legend>
          <p>{tx("Your value:")}{" "}{value(conflict.yours, conflict.field)}</p>
          <label><input type="radio" name={`conflict-${i}`} checked={choices[i] === "theirs"}
            onChange={() => setChoices({ ...choices, [i]: "theirs" })} />{" "}{tx("Keep theirs")}</label>
          <label><input type="radio" name={`conflict-${i}`} checked={choices[i] === "mine"}
            onChange={() => setChoices({ ...choices, [i]: "mine" })} />{" "}{tx("Use mine")}</label>
        </fieldset>
      ))}
      <div className="model-conflict-actions">
        <button className="ot-btn" onClick={() => onResolve(null)}>{tx("Cancel")}</button>
        <button className="ot-btn ot-btn-primary" disabled={Object.keys(choices).length !== conflicts.length}
          onClick={() => onResolve(conflicts.map((_, i) => choices[i]))}>{tx("Apply choices")}</button>
      </div>
    </dialog>
  );
}
