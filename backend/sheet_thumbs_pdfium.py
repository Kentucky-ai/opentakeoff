"""PDFium thumbnail worker for sheet_thumbs.py: one request per stdin line, {"path", "page", "width", "out"}; one reply per
stdout line, {"ok": true} once the WebP is written to "out", or {"ok": false, "error", "missing"}. Same protocol as
mcp/scripts/sheet_thumbs.mjs, which stays as the fallback.

PDFium decodes a scanned sheet's JPEG at the size asked for, where pdf.js decodes it whole in JavaScript: the 12 scanned
sheets of one public set took 34 s in pdf.js and 3.4 s here. A thumbnail is a preview, so the picture need not match
pdf.js's byte for byte; it keeps the size (page width scaled to ``width``) and the whole page.
Run as a script (python sheet_thumbs_pdfium.py): it imports nothing of the app."""
import json
import os
import sys


def main() -> None:
    import pdfium_guard  # noqa: F401  (PDFium is not thread-safe: the guard first, as everywhere)
    import pypdfium2 as pdfium
    from PIL import Image  # noqa: F401  (pypdfium2's to_pil needs it)
    docs = {}   # path -> open document, oldest first
    for line in sys.stdin:
        try:
            req = json.loads(line)
            path, page, width, out = req["path"], int(req["page"]), int(req["width"]), req["out"]
            doc = docs.pop(path, None) or pdfium.PdfDocument(path)
            docs[path] = doc
            while len(docs) > 2:
                docs.pop(next(iter(docs))).close()
            if not 1 <= page <= len(doc):
                reply = {"ok": False, "missing": True, "error": f"page {page} of {len(doc)}"}
            else:
                pg = doc[page - 1]
                try:
                    w, _ = pg.get_size()
                    image = pg.render(scale=width / w).to_pil().convert("RGB")
                    image.save(out + ".part", format="WEBP", quality=98)
                    os.replace(out + ".part", out)
                finally:
                    pg.close()
                reply = {"ok": True}
        except FileNotFoundError as error:
            reply = {"ok": False, "missing": True, "error": str(error)}
        except Exception as error:   # noqa: BLE001 - the caller falls back to the pdf.js renderer
            reply = {"ok": False, "missing": False, "error": str(error)}
        try:
            import resource
            reply["rss"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)
        except Exception:   # noqa: BLE001 - Windows: no resource module
            pass
        sys.stdout.write(json.dumps(reply) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
