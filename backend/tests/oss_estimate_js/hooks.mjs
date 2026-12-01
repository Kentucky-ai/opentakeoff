// Test-only: lets Node import the open-source web/src/lib files as the browser bundler does (extensionless
// specifiers; a display-only module the copy may not carry reads as empty). Used by test_oss_import.py.
import { existsSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";
export async function resolve(spec, ctx, next) {
  if ((spec.startsWith("./") || spec.startsWith("../")) && ctx.parentURL) {
    const base = new URL(spec, ctx.parentURL);
    const p = fileURLToPath(base);
    for (const c of [p, p + ".js", p + ".ts"]) if (existsSync(c) && !c.endsWith("/")) return next(pathToFileURL(c).href, ctx);
    // a module the reference copy does not carry: only display helpers import it
    return { url: "data:text/javascript,export default {}; export const coverageText=()=>'';", shortCircuit: true };
  }
  return next(spec, ctx);
}
