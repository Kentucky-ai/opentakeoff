"""Kentucky AI's hosted price-list reader: a scanned price list, a photo or fax of a quote, read free for every account.

Importing a price list in any format is free and part of company setup (owner). The tables and text recognition that read
a scan are Kentucky AI's (the Plan Indexer's readers, which do not ship in this app), so a document whose text layer is
not enough is read on Kentucky AI: ``POST {platform}/api/ka/v1/documents/price-list`` (multipart ``file``) answers the
same structure ``price_documents.read`` gives (``tables``, ``lines``, page counts). It needs only a Kentucky AI sign-in,
not the Plan Indexer; the platform limits it per company (pages a day) so it is not a general OCR service. A long document
is answered as a job (202 ``{id, status_url}``), polled here until it is done.

Raises ``Unreachable`` when it cannot answer (signed out, offline, the limit reached, the service failing): the import then
reads the scan on this computer with the open-source OCR (os_ocr.py) and says so.
"""
from __future__ import annotations

import os
import time

import kentucky_ai

FEATURE = "price_list_reader"
PATH = "/v1/documents/price-list"
TIMEOUT_S = float(os.environ.get("OTP_PRICE_LIST_TIMEOUT_S", "300"))
POLL_S = 2.0
_PASSTHROUGH = (400, 404, 408, 409, 413, 415, 422, 429)


class Unreachable(RuntimeError):
    """The hosted reader did not answer: ``why`` is said to the estimator beside the offline read."""


_CONTENT_TYPES = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                  ".webp": "image/webp", ".tif": "image/tiff", ".tiff": "image/tiff", ".bmp": "image/bmp", ".gif": "image/gif"}


def _why(r) -> str:
    try:
        body = r.json() or {}
        return str((body.get("error") or {}).get("message") or body.get("detail") or "")[:300]
    except (ValueError, AttributeError, TypeError):
        return ""


def read(data: bytes, suffix: str, max_pages: int) -> dict:
    """The hosted read of one document (the shape of price_documents.read). Raises Unreachable."""
    name = "document" + suffix
    files = [("file", (name, data, _CONTENT_TYPES.get(suffix, "application/octet-stream")))]
    try:
        r = kentucky_ai.call(FEATURE, "POST", PATH, files=files, data={"max_pages": str(int(max_pages))}, gate=False,
                             timeout=TIMEOUT_S, passthrough=_PASSTHROUGH)
        deadline = time.monotonic() + TIMEOUT_S
        while r.status_code == 202:
            job = str((r.json() or {}).get("id") or "")
            if not job or time.monotonic() > deadline:
                raise Unreachable("Kentucky AI's price-list reader did not finish in time")
            time.sleep(POLL_S)
            r = kentucky_ai.call(FEATURE, "GET", f"{PATH}/{job}", gate=False, timeout=60, passthrough=_PASSTHROUGH)
    except kentucky_ai.PaidFeatureLocked as e:
        raise Unreachable("not signed in to Kentucky AI" if not getattr(e, "signed_in", True) else str(e)) from None
    except kentucky_ai.PaidServiceError as e:
        raise Unreachable(str(e) or "Kentucky AI could not be reached") from None
    if r.status_code == 429:
        raise Unreachable(_why(r) or "today's free price-list reading for your company is used up")
    if r.status_code != 200:
        raise Unreachable(_why(r) or f"Kentucky AI's price-list reader answered {r.status_code}")
    body = r.json()
    read = body.get("result") if isinstance(body, dict) and "result" in body and "state" in body else body
    if not isinstance(read, dict) or not isinstance(read.get("lines", []), list) or not isinstance(read.get("tables", []), list):
        raise Unreachable("Kentucky AI's price-list reader sent an answer this app could not read")
    return {**read, "reader": "kentucky_ai"}
