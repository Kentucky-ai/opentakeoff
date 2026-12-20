import { createContext, useContext, useEffect, useRef, useState } from "react";
import { tx } from "../../i18n/index.js";

function sameValue(a, b, numeric) {
  if (String(a ?? "") === String(b ?? "")) return true;
  return (
    numeric &&
    a !== "" &&
    b !== "" &&
    Number.isFinite(Number(a)) &&
    Number.isFinite(Number(b)) &&
    Number(a) === Number(b)
  );
}

export const LiveDraftContext = createContext({
  enabled: false,
  actors: {},
  revision: 0,
  reset: 0,
});
function Field({ as: Tag = "input", field, entityKind, entityId, legacyKey, ...props }) {
  const live = useContext(LiveDraftContext);
  if (!live.enabled) return <Legacy as={Tag} legacyKey={legacyKey} {...props} />;
  return <Draft as={Tag} field={field} entityKind={entityKind} entityId={entityId} {...props} />;
}
// An uncontrolled field starts over from the saved value when that value changes (its key), except while it has the
// focus: a field that saves as you type (BidTab, live test #49) would otherwise restart under the cursor on its own save.
function Legacy({ as: Tag, legacyKey, ...props }) {
  const ref = useRef(null), shown = useRef(legacyKey);
  const focused = !!ref.current && typeof document !== "undefined" && ref.current === document.activeElement;
  if (!focused) shown.current = legacyKey;
  return <Tag key={shown.current} ref={ref} {...props} />;
}
function Draft({ as: Tag, field, entityKind, entityId, ...props }) {
  const live = useContext(LiveDraftContext),
    incoming = props.value ?? props.defaultValue ?? "";
  const [draft, setDraft] = useState(incoming),
    [focused, setFocused] = useState(false),
    [dirty, setDirty] = useState(false),
    [identity, setIdentity] = useState(null);
  const baseline = useRef(incoming),
    reset = useRef(live.reset),
    focusSeq = useRef(live.seq);
  const numeric = props.type === "number" || props.inputMode === "decimal";
  useEffect(() => {
    if (reset.current !== live.reset) {
      reset.current = live.reset;
      setDirty(false);
      setDraft(incoming);
      baseline.current = incoming;
      return;
    }
    if (sameValue(incoming, draft, numeric)) setDirty(false);
    if ((!focused && !dirty) || (!focused && sameValue(incoming, draft, numeric))) {
      setDraft(incoming);
      if (sameValue(incoming, draft, numeric)) setDirty(false);
    }
  }, [incoming, focused, dirty, draft, live.reset, numeric]);
  const key = identity ? `${identity.kind}:${identity.id}:${field || props.name || ""}` : null;
  const actor = key && live.actors[key];
  const fieldReset = key && live.fieldResets?.[key];
  const lastFieldReset = useRef(null);
  useEffect(() => {
    if (fieldReset && fieldReset !== lastFieldReset.current) {
      lastFieldReset.current = fieldReset;
      if (sameValue(draft, fieldReset.expected, numeric)) {
        setDirty(false);
        setDraft(incoming);
        baseline.current = incoming;
      }
    }
  }, [fieldReset, draft, incoming, numeric]);
  const name = actor?.name?.startsWith("system:")
    ? "Background processing"
    : actor?.name === "agent:mcp"
      ? "Assistant"
      : actor?.name || "Another editor";
  const changed =
    focused &&
    (actor?.seq > focusSeq.current || (!actor && !sameValue(incoming, draft, numeric))) &&
    !sameValue(incoming, baseline.current, numeric);
  const { defaultValue, value, onFocus, onBlur, onChange, style, ...rest } = props;
  // The wrapper is the flex item in a row of fields, so it takes the field's flex sizing; left on the
  // control inside this column wrapper, `flex: 1 1 190px` became a 190px-TALL box.
  const { flex, flexGrow, flexShrink, flexBasis, ...controlStyle } = style || {};
  return (
    <span
      style={{
        display: "inline-flex",
        flexDirection: "column",
        minWidth: style?.minWidth ?? 0,
        maxWidth: "100%",
        width: style?.width,
        flex,
        flexGrow,
        flexShrink,
        flexBasis,
      }}
    >
      <Tag
        {...rest}
        style={controlStyle}
        value={draft}
        data-live-field={field || props.name || ""}
        onFocus={(event) => {
          baseline.current = incoming;
          focusSeq.current = live.seq;
          setFocused(true);
          const row = event.target.closest("[data-activity-kind][data-activity-id]");
          setIdentity({
            kind: entityKind || row?.dataset.activityKind || "model_setting",
            id: entityId || row?.dataset.activityId || "root",
          });
          onFocus?.(event);
        }}
        onChange={(event) => {
          setDraft(event.target.value);
          setDirty(true);
          onChange?.(event);
        }}
        onBlur={(event) => {
          const typed = event.target.value;
          onBlur?.(event);
          // the handler put the field back (lib/numericInput.blurNumber refused a blank entry):
          // this control is controlled, so the restored text must become the draft too
          if (event.target.value !== typed) { setDraft(event.target.value); setDirty(false); }
          setFocused(false);
        }}
      />
      {changed && (
        <small
          role="status"
          style={{
            fontSize: 11,
            color: "var(--c-warning)",
            whiteSpace: "normal",
            lineHeight: 1.35,
          }}
        >
          {name}{" "}{tx("changed this to")}{" "}{String(incoming)}.
        </small>
      )}
    </span>
  );
}
export function DraftInput(props) {
  return <Field {...props} />;
}
export function DraftTextarea(props) {
  return <Field as="textarea" {...props} />;
}
export function DraftSelect(props) {
  return <Field as="select" {...props} />;
}
