// The app's one set of hash-tab views (lib/tabViews.js) on lib/track.js.
import { track } from "./track.js";
import { createTabViews } from "./tabViews.js";

export const tabViews = createTabViews(track);
