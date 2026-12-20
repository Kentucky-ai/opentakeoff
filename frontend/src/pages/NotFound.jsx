// Any path the app has no page for — inside the shell, so navigation is still one click away. One next action:
// back to the projects; the guide is the quiet alternative.
import { useLocation } from "react-router";
import { EmptyState } from "../components/set-states/index.jsx";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

export default function NotFound({ what = "" }) {
  const loc = useLocation();
  // a project's address with no project behind it (deleted, here or on another computer) says so, never "Not in this set"
  // (retest G13), which reads like a missing sheet of a plan set
  if (what === "project") {
    return (
      <EmptyState size="page" icon="folder" sheet={tx("404 · Project not found")} title={tx("This project isn't here")}
        body={tx("It may have been deleted, or the link may be out of date.")}
        action={{ label: tx("Go to projects"), to: "/", icon: "folder" }} />
    );
  }
  return (
    <EmptyState size="page" icon="search" sheet={tx("404 · Not in this set")} title={tx("We couldn't find that page")}
      body={<><Tx k={"Nothing lives at <0/>. It may have moved, or the link may be out of date."} c={[<code style={{ font: "13px var(--f-mono)" }}>{loc.pathname}</code>]} /></>}
      action={{ label: tx("Go to projects"), to: "/", icon: "folder" }} secondary={{ label: tx("User guide"), to: "/guide" }} />
  );
}
