"""Import checks in a bounded child; diagnostic output contains no secrets."""
import importlib
import importlib.metadata
import json
import os
import sys

LIBRARIES = {
    "pypdfium2": "pypdfium2", "pdfplumber": "pdfplumber",
    "rapidocr_onnxruntime": "rapidocr_onnxruntime", "ezdxf": "ezdxf", "fonttools": "fontTools",
    "shapely": "shapely", "numpy": "numpy",
}


def main():
    libraries = {}
    for distribution, module in LIBRARIES.items():
        try:
            importlib.import_module(module)
            libraries[distribution] = {"imports_ok": True, "version": importlib.metadata.version(distribution)}
        except Exception as error:
            libraries[distribution] = {"imports_ok": False, "error": type(error).__name__}
    readers = {}
    for name, module in {
        "visible": "backend.reading.sidecar.visible_pdf",   # public-build: optional
        "ink": "backend.reading.sidecar.ink_text",   # public-build: optional
    }.items():
        try:
            importlib.import_module(module)
            if name == "ink":
                # read_words imports these lazily. Importing the RPC handler
                # alone does not prove that its document reader can start.
                importlib.import_module("backend.pdfdoc")
                from backend.reading.inktext import Reader
                Reader()
            readers[name] = True
        except Exception:
            readers[name] = False
    # the app runs no OCR engine of its own: a scanned price list is read by Kentucky AI's price-list reader, or offline
    # by the open-source app's OCR (backend/os_ocr.py, in Node)
    models = {"status": "not_installed"}
    print(json.dumps({"python": sys.executable, "libraries": libraries, "readers": readers, "ocr_models": models}))


if __name__ == "__main__":
    main()
