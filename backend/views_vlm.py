"""Views fallback (backbone 1, pilot): a sheet where the text reader (plan_views) finds no plan view is shown to an open-weights
vision model (Qwen3-VL-8B on Kentucky AI's hosted models). Behind OTP_VIEWS_VLM (default off).

Measured on the CAD-mine views key (val, held-out jobs): main floor plan found 74.5% (text) -> 89.7% (text + fallback), false
alarms 4.6% with the filter chosen on train. A wrong plan view means wrong counts (tester 2026-11-05), so a low-confidence answer
is a QUESTION, never a view: below CONFIDENCE (chosen on train, eval/indexers/views/README.md) the person is asked.

Settings: OTP_VIEWS_VLM=1 and hosted models on the signed-in Kentucky AI account. Latency is logged and returned per call.
Shadow mode (OTP_VIEWS_VLM_SHADOW, default ON): every plan view the model finds is logged and returned as a question, never set as
a view: it sets nothing itself until the shadow numbers on real uploads have been reviewed. Only OTP_VIEWS_VLM_SHADOW=0 lets
it set views."""
from __future__ import annotations

import json
import logging
import os
import re
import time
import urllib.request
from urllib.parse import urlparse

log = logging.getLogger("otp.views_vlm")

CONFIDENCE = 0.6          # p_true below this asks a question: the highest threshold on train (200 trigger + 200 non-plan sheets)
                          # keeping recall within 1 point and questions <= 5%. It does NOT lower false alarms (3/200 at every
                          # threshold: the model is confident when it is wrong there); val: 89.7% found, 4.6% false alarms, 0 questions
MIN_BOX = 0.10            # the plan's box covers at least this share of the sheet (filter chosen on train)
NOT_PLAN = re.compile(r"ELEVATION|SECTION|DETAIL|CEILING|RCP|REFLECTED", re.I)
LONG_SIDE = 1536          # the image's long side in px, as the model was measured
TIMEOUT = 90.0


def settings() -> tuple[str, str, bool]:
    """(base, token, on): the views model on Kentucky AI's hosted models (``{platform}/api/ka/v1/models/<views slug>/predict``) with the
    signed-in account's token, when OTP_VIEWS_VLM is on and the account has hosted models. No key is held here."""
    on = os.getenv("OTP_VIEWS_VLM", "0").strip().lower() in ("1", "true", "yes", "on")
    try:
        import kentucky_ai
        on = on and kentucky_ai.has("hosted_models")
    except Exception:   # noqa: BLE001 - an unreadable account reads as off
        on = False
    if not on:
        return "", "", False
    import claude
    base, key = f"{claude.hosted_url()}/{claude.model_slug('views', 'views-vlm')}/predict", claude.hosted_token()
    u = urlparse(base)
    ok = bool(base and key) and u.scheme == "https" and bool(u.hostname) and not u.username
    return base, key, ok


def shadow() -> bool:
    return os.getenv("OTP_VIEWS_VLM_SHADOW", "1").strip().lower() not in ("0", "false", "no", "off")


def _post(url: str, key: str, png: bytes) -> dict:
    """POST the sheet image. A token refused as expired (401, or 403 "unauthorized") is refreshed once and sent again."""
    for attempt in (1, 2):
        req = urllib.request.Request(url, data=png, method="POST",
                                     headers={"Authorization": "Bearer " + key, "Content-Type": "image/png"})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:      # noqa: S310 - https enforced in settings()
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if attempt == 2 or e.code not in (401, 403):
                raise
            import ka_account
            try:
                body = json.loads(e.read() or b"{}")
            except ValueError:
                body = {}
            fresh = ka_account.refreshed_token() if ka_account.expired_token(e.code, body) else ""
            if not fresh:
                raise
            key = fresh
    raise RuntimeError("unreachable")


def judge(ans: dict, confidence: float = None) -> dict:
    """{'status': 'view' | 'question' | 'none', 'view'?: {kind, bbox_norm, title, confidence}, 'why'}"""
    confidence = CONFIDENCE if confidence is None else confidence
    p = ans.get("p_true")
    b = ans.get("bbox_2d")
    box = [v / 1000.0 for v in b] if isinstance(b, list) and len(b) == 4 and all(isinstance(v, (int, float)) for v in b) else None
    title = ans.get("title") or ""
    if not ans.get("floor_plan"):
        return {"status": "none", "why": "the model sees no floor plan on the sheet"}
    if not box or (box[2] - box[0]) * (box[3] - box[1]) < MIN_BOX or NOT_PLAN.search(title):
        return {"status": "none", "why": "the model's plan is too small or titled as another kind of view"}
    if p is None or p < confidence:
        return {"status": "question", "why": f"the model thinks this is a floor plan but is not sure (confidence {p if p is not None else 'unknown'})",
                "view": {"kind": "plan", "bbox_norm": box, "title": title, "confidence": p}}
    return {"status": "view", "why": "vision fallback", "view": {"kind": "plan", "bbox_norm": box, "title": title, "confidence": p,
                                                                   "source": "views_vlm"}}


def fallback_view(pdf_path, page_number: int) -> dict:
    """The fallback for one page (0-based). {'status': 'off' | 'unavailable' | 'view' | 'question' | 'none', ..., 'latency_s'}.
    Call only when plan_views found no plan view on the page."""
    base, key, ok = settings()
    if not ok:
        return {"status": "off"}
    import pdfdoc
    t0 = time.time()
    try:
        w, h = pdfdoc.page_size(pdf_path, page_number + 1)
        png = pdfdoc.render_png(pdf_path, page_number + 1, scale=LONG_SIDE / max(w, h))
        ans = _post(base, key, png)
    except Exception as e:  # noqa: BLE001 - a fallback: never fails the read
        log.warning("views_vlm unavailable for %s p%s: %s", pdf_path, page_number, e)
        return {"status": "unavailable", "latency_s": round(time.time() - t0, 3)}
    out = judge(ans)
    if shadow() and out["status"] == "view":
        out = {**out, "status": "question", "shadow": True,
               "why": "vision fallback in shadow mode: the model's plan view is offered for review, not set"}
    out["latency_s"] = round(time.time() - t0, 3)
    out["model_secs"] = ans.get("secs")
    log.info("views_vlm %s p%s -> %s%s (p_true %s) in %.2f s", pdf_path, page_number, out["status"], " [shadow]" if out.get("shadow") else "",
             ans.get("p_true"), out["latency_s"])
    return out
