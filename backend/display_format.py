"""Currency and measurement display only; stored costs and geometry stay unchanged."""
from __future__ import annotations

import math
from decimal import Decimal

# A negative amount prints in the accounting/standard form "−$41.50": a real minus sign (U+2212) ahead of the symbol,
# never "$-41.50" (2026-10-31). Spreadsheet number formats keep their own ASCII form.
MINUS = "\u2212"

SYMBOLS = {"USD": "$", "CAD": "CA$", "AUD": "A$", "NZD": "NZ$", "EUR": "€", "GBP": "£", "JPY": "¥"}


def reconcile_displayed_totals(totals):
    """Compare displayed legacy components, without repricing raw inputs."""
    parts = ("labor_bid", "material_bid", "tax", "overhead", "contingency", "bond", "rounding_adj")
    if not isinstance(totals, dict) or totals.get("markup_steps"):
        return {"status": "unavailable", "reason": "Inspect custom markup steps separately."}
    values = [totals.get(key) for key in (*parts, "bid_total")]
    if any(isinstance(v, bool) or not isinstance(v, (int, float, Decimal)) or not math.isfinite(v) for v in values):
        return {"status": "unavailable", "reason": "Complete finite displayed component values are required."}
    amounts = [Decimal(str(v)) for v in values]
    component_sum = sum(amounts[:-1])
    delta = component_sum - amounts[-1]
    return {"status": "matches" if not delta else "displayed_amounts_differ",
            "component_keys": list(parts), "component_sum": format(component_sum, ".2f"),
            "engine_bid_total": format(amounts[-1], ".2f"),
            "component_sum_minus_engine_total": format(delta, ".2f"),
            "comparison_only": True,
            "note": "Display comparison only: this does not reconstruct raw pricing intermediates or authorize an adjustment."}


def currency_code(value, *, blank=False):
    if blank and value == "":
        return ""
    if not isinstance(value, str) or len(value.strip()) != 3 or not value.strip().isascii() or not value.strip().isalpha():
        raise ValueError("currency must be a three-letter code")
    return value.strip().upper()


def _display_code(value):
    try:
        return currency_code(value or "USD")
    except ValueError:
        return "USD"  # old price feeds with a free-text currency still render


def currency_symbol(code="USD"):
    code = _display_code(code)
    return SYMBOLS.get(code, code + " ")


def money(value, code="USD", *, babel=True):
    if not isinstance(value, (int, float, Decimal)) or not math.isfinite(value):
        return "—"
    code = _display_code(code)
    sign = MINUS if value < 0 else ""
    if code == "USD":
        return f"{sign}${abs(value):,.2f}"
    if babel:
        try:
            from babel.numbers import format_currency
            return sign + format_currency(abs(value), code, locale="en_US", currency_digits=False)
        except (ImportError, ValueError):
            pass
    return f"{sign}{currency_symbol(code)}{abs(value):,.2f}"


def excel_money(code="USD"):
    symbol = currency_symbol(code)
    return f'"{symbol}"#,##0.00;[Red]-"{symbol}"#,##0.00'


def quantity(value, unit, system="imperial"):
    """Convert measured quantities at the reporting edge, never quoted prices."""
    base, _, suffix = str(unit).partition(" ")
    factor, label = {"sf": (0.09290304, "m²"), "lf": (0.3048, "m"), "cy": (0.764554857984, "m³")}.get(base.lower(), (1, base))
    if suffix:
        label += " " + suffix
    return (value * factor, label) if system == "metric" else (value, unit)


def content_disposition(name: str, inline: bool = False, *, plain_ok: bool = False) -> str:
    """A download's Content-Disposition for any file name a person typed (a project called "東京 ✓" or "Smith "Bldg" A").
    HTTP headers are Latin-1: a raw non-Latin-1 name makes the response a 500, so the real name travels percent-encoded
    in ``filename*`` and the plain ``filename`` is an ASCII fallback with quotes, slashes and control characters
    replaced (sweep-10: the takeoff CSV/XLSX, bid summary, marked set and DXF 500'd on a CJK project name)."""
    from urllib.parse import quote
    kind = "inline" if inline else "attachment"
    if plain_ok and name and all(32 <= ord(c) < 127 and c not in '"\\/' for c in str(name)):
        return f'{kind}; filename="{name}"'   # an ordinary name: the plain header every client reads, unchanged
    name = "".join(" " if ord(c) < 32 or ord(c) == 127 else c for c in str(name or "")).strip()
    folded = name.encode("ascii", "ignore").decode()
    ascii_name = " ".join(folded.replace('"', "'").replace("\\", "_").replace("/", "_").split())
    stem, dot, ext = ascii_name.rpartition(".")
    if not ascii_name or not (stem.strip(" -_'") if dot else ascii_name.strip(" -_'")):
        ext_part = "." + name.rsplit(".", 1)[1].encode("ascii", "ignore").decode() if "." in name else ""
        ascii_name = "download" + (ext_part if len(ext_part) > 1 else "")
    return f'{"inline" if inline else "attachment"}; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(name, safe="")}'
