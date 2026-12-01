"""Driving distance via Google Maps Distance Matrix.

Reads GOOGLE_MAPS_API_KEY from the environment (backend/.env, gitignored + kept
out of the deploy rsync). Returns a plain dict; when the key is missing or the
lookup fails, `ok` is False and the UI falls back to manual mile entry rather
than blocking the bid. Distance Matrix geocodes free-text addresses itself, so
no separate Geocoding call is needed.
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request

_ENDPOINT = "https://maps.googleapis.com/maps/api/distancematrix/json"


def _key() -> str:
    return os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()


def driving_miles(origin: str, dest: str) -> dict:
    """One-way driving distance in miles.

    -> {"ok": True, "miles": float} on success
    -> {"ok": False, "reason": str} otherwise (no_key | missing_address | <status>)
    """
    key = _key()
    if not key:
        return {"ok": False, "reason": "no_key"}
    origin, dest = (origin or "").strip(), (dest or "").strip()
    if not origin or not dest:
        return {"ok": False, "reason": "missing_address"}

    url = _ENDPOINT + "?" + urllib.parse.urlencode(
        {"origins": origin, "destinations": dest, "units": "imperial", "key": key}
    )
    try:
        with urllib.request.urlopen(url, timeout=15) as r:
            data = json.loads(r.read())
    except Exception as e:  # network / timeout / bad JSON
        return {"ok": False, "reason": f"request_failed: {e}"}

    if data.get("status") != "OK":
        return {"ok": False, "reason": data.get("error_message") or data.get("status") or "request_error"}
    try:
        el = data["rows"][0]["elements"][0]
    except (KeyError, IndexError):
        return {"ok": False, "reason": "no_result"}
    if el.get("status") != "OK":
        return {"ok": False, "reason": el.get("status", "no_route")}  # e.g. ZERO_RESULTS, NOT_FOUND
    meters = float(el["distance"]["value"])
    return {"ok": True, "miles": round(meters / 1609.344, 1)}
