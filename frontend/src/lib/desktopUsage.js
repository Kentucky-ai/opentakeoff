// "Help improve OpenTakeoff": send an anonymous install ID with the desktop app's daily update check (backend
// desktop_usage_api.py), and the same choice covers the app's anonymous product events (backend app_events.py). Only the desktop app has this setting; a browser or hosted install reports it as not
// available and nothing is sent. The page never sees the ID, only the choice.
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { tx } from "../i18n/index.js";

export const USAGE_LABEL = tx("Help improve OpenTakeoff: send an anonymous install ID with the update check");
export const USAGE_DETAIL = tx("A random ID (not tied to you, your company or any project), the app version, your system and the update channel, once a day; and which steps of the app were used (first launch, sign-in, project created, plans indexed, first takeoff, estimate exported, assistant used), by name and day only. Nothing from your plans or projects is ever sent. Updates work the same either way.");

const NOT_HERE = { loaded: false, available: false, send_install_id: false, notice_seen: false };

export function useDesktopUsage() {
  const [state, setState] = useState(NOT_HERE);
  useEffect(() => {
    let alive = true;
    api.desktopUsage().then((v) => { if (alive) setState({ ...NOT_HERE, ...v, loaded: true }); },
      () => { if (alive) setState({ ...NOT_HERE, loaded: true }); });
    return () => { alive = false; };
  }, []);
  const change = useCallback(async (body) => {
    const v = await api.setDesktopUsage(body);
    setState({ ...NOT_HERE, ...v, loaded: true });
    return v;
  }, []);
  return [state, change];
}
