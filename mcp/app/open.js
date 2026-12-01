// Best effort: open a link in the person's browser (the Kentucky AI sign-in). Never throws; the link is also returned.
import { spawn } from "node:child_process";

export function openBrowser(url) {
  if (!/^https:\/\//.test(url) || process.env.OPENTAKEOFF_NO_BROWSER === "1") return;
  const [cmd, args] = process.platform === "darwin" ? ["open", [url]]
    : process.platform === "win32" ? ["cmd", ["/c", "start", "", url]] : ["xdg-open", [url]];
  try {
    spawn(cmd, args, { stdio: "ignore", detached: true }).on("error", () => {}).unref();
  } catch { /* the person opens the link from the tool result */ }
}
