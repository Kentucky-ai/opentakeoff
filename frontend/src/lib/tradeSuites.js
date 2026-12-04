// Which model suites a work package opens (components/CvSuite.jsx suitesFor, components/DoorsPanel.jsx). Doors and Windows
// are separate trades (review 2026-12-03: "they should be different in app, especially if they have a model dedicated to
// each"); a package of the combined (legacy) Doors & windows trade opens both. A package's trade decides, else its
// label; the suite id both share ("doors_windows") says nothing about which, unless the package has nothing else.
const tradeText = (pkg) => `${pkg.trade || ""} ${pkg.label || ""}`.toLowerCase();
const combinedTrade = (pkg) => /doors_windows|doors (&|and) windows/.test(tradeText(pkg)) || (!pkg.trade && !pkg.label && pkg.suite_id === "doors_windows");
export const isDoorsTrade = (pkg) => !!pkg && (combinedTrade(pkg) || /\bdoors?\b/.test(tradeText(pkg)));
export const isWindowsTrade = (pkg) => !!pkg && (combinedTrade(pkg) || /\bwindows?\b/.test(tradeText(pkg)));
export const isWallsTrade = (pkg) => !!pkg && /drywall|framing|partition|\bwalls?\b/i.test(`${pkg.suite_id || ""} ${pkg.trade || ""} ${pkg.label || ""}`);
