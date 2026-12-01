// Module resolution for the open-source readers in frontend/src/lib/os (os_read_cli.mjs).
//
// Those files are copied verbatim from the open-source OpenTakeoff web app, which imports its siblings without a file
// extension ("./sheetKey", the Vite/tsx convention). Node's ESM loader wants the extension, so this hook tries ".ts"
// then ".js" for an extensionless relative import, and leaves every other specifier to Node. The open-source OCR's
// splitRecognize.ts reaches a ppu-paddle-ocr file by path ("../../../node_modules/ppu-paddle-ocr/…", web/node_modules in
// the open-source tree); one folder deeper here, that path is looked up in frontend/node_modules.
const FRONTEND_MODULES = new URL("../../frontend/node_modules/", import.meta.url);

export async function resolve(specifier, context, next) {
  try {
    return await next(specifier, context);
  } catch (error) {
    const inModules = specifier.indexOf("/node_modules/");
    if (inModules >= 0 && specifier.startsWith("../") && error?.code === "ERR_MODULE_NOT_FOUND") {
      return next(new URL(specifier.slice(inModules + "/node_modules/".length), FRONTEND_MODULES).href, context);
    }
    const relative = specifier.startsWith("./") || specifier.startsWith("../");
    if (!relative || /\.[cm]?[jt]s$/.test(specifier) || error?.code !== "ERR_MODULE_NOT_FOUND") throw error;
    for (const ext of [".ts", ".js"]) {
      try {
        return await next(specifier + ext, context);
      } catch { /* try the next extension */ }
    }
    throw error;
  }
}
