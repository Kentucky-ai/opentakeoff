"""Company-wide bid assumptions — set once, inherited by every bid.

Nothing in the pricing formula is hardcoded; these are the editable knobs behind
the bid sheet's Travel page. File-based +
atomic write, like the rest of the app. Money/addresses are workspace data, not
git — WORKSPACE_DIR is gitignored.
"""
from __future__ import annotations

import json
import math
import re
import threading
from pathlib import Path
from typing import Any

import config
import product


def _path() -> Path:
    # config.WORKSPACE_DIR read at CALL time (house convention, see tests/conftest.py)
    # so test isolation and runtime overrides actually reach this module.
    return Path(config.WORKSPACE_DIR) / "company_settings.json"

# Neutral defaults: nothing here prices or prints a customer's job until the company
# sets its own numbers and language in Settings. All editable in the UI.
DEFAULTS: dict[str, Any] = {
    "home_base_address": "",         # origin every job's mileage measures from
    "mileage_rate": 0.0,             # $/mi, applied to round-trip miles
    "lodging_threshold_mi": 0.0,     # one-way distance at/above which lodging kicks in (0 = never)
    "guys_per_room": 1,              # crew per hotel room
    "room_rate": 0.0,                # base nightly room rate (pre-tax)
    "room_tax_pct": 0.0,             # tax added on top of the room rate
    # Crew/days estimator — the company calibrates these from its own completed jobs;
    # kept editable (never hardcoded) so they're a one-box update. 0 = not set.
    "sqft_per_crew_day": 0.0,        # blended install productivity, sf per crew per day (legacy/fallback)
    "default_crew": 1,               # typical crew size, used to split crew-days into days
    # Per-install-type productivity — avg work per guy per day, keyed by normalized
    # labor-line label (e.g. "tile labor", "carpet tile labor"). Company-calibrated
    # from completed jobs; SCHEDULING ONLY (days → lodging nights), never touches
    # pricing. Empty by default — the company fills its own numbers in the UI.
    "productivity_by_type": {},      # {normalized install-type label → work per guy per day}
    # ── Proposal (Bid Submittal Form) identity + standards — proposal_export.py ──
    "company_name": product.TENANT_NAME,
    "company_contact": "",           # the company representative printed on the proposal
    "company_address": "",
    "company_phone": "",
    "company_email": "",
    "warranty_text": "",             # printed up front on every proposal; per-project override on the record
    "standard_inclusions": [],       # company-standard bid language; per-project lists win when set
    "standard_exclusions": [],
    "proposal_valid_days": 30.0,     # bid expiration when no explicit date is set on the project
    "company_license": "",           # contractor license number(s), printed under the company on the proposal
    "service_area": "",              # where the company works (free text); read by the assistant, never printed
    "terms_text": "",                # terms and conditions printed on every proposal
    # ── Company setup (CompanySetup.jsx): the first-run walk-through an admin finishes or skips ──
    "setup_done": "",                # "" = never run | ISO time it was finished | "skipped <ISO time>"
    # ── The Plan Indexer's cost, said once before the first paid read (plan_indexer_client.needs_cost_ok) ──
    "plan_indexer_cost_ok": "",      # "" = not yet asked | ISO time the person agreed to the per-page price
    "setup_steps": [],               # the setup sheets saved so far (sheet ids, SETUP_STEPS); it reopens at the first one not here
    # ── Setup sheets (pages/Setup/*, company_setup.py): what the first run and Settings › Company ask besides the above ──
    "setup_skipped": [],             # sheets the admin skipped ("later"); they stay open on the Setup checklist
    "setup_sheet": "",               # the sheet the admin was last on: the flow resumes there
    "setup_checklist": "",           # "" = the dashboard Setup checklist shows | "dismissed <ISO time>" (always in Company)
    "company_region": "",            # where the company works: sets currency, units and how tax is shown (us, ca, uk, ...)
    "trade_role": "",                # "sub" | "gc" | "both": whether the company self-performs, manages subs, or both
    "primary_trade": "",             # one of trades_in_scope: what new projects and the dashboard lead with
    "setup_team": "",                # Team sheet: "" | "solo" (just me for now) | "requested" (invites sent or seats asked for)
    "setup_team_people": [],         # Team sheet (seats this server's operator adds): the people listed to request, kept
    # The lowest margin on the bid (labor + material work, before tax and pass-throughs) an admin accepts, in percent.
    # 0 = no minimum. Readiness warns when an estimate falls below it (readiness.py "margin").
    "min_margin_pct": 0.0,
    # The company rung of the waste ladder (waste_rules.py), as a PERCENT: the finish waste a
    # new condition gets when its estimator has no default of their own. 0 until the company
    # sets one. Stamped at mint, never re-applied to an existing condition.
    "default_waste_pct": 0.0,
    "currency": "",                # blank inherits the price source on new projects
    "units_system": "imperial",   # measured display only; geometry stays in feet
    # The trades the company bids (trade_catalog.py ids, or typed trades). Empty = not picked yet: company setup asks, and
    # until then a new project gets General only. Never Flooring by default (owner 2026-10-31: "we shouldn't show them
    # anything they didn't select"); a company that saved ["flooring"] stays a flooring company.
    "trades_in_scope": [],
    # unpriced | flat placeholder prices. A line with no price is unpriced and adds $0 to the bid (it is flagged and holds
    # the bid) unless the company itself chose "Show a $1.00 placeholder price" in Settings: the $1 placeholder used to be
    # the default for a company that never visited setup, and an "unpriced" line then carried $1/unit into the Bid total
    # while the Library said nothing is filled with a placeholder (live test 2026-12-14).
    "stub_mode": "unpriced",
    "supporting_waste": "own",   # each row's own waste (the engine and the order report agree) | finish waste as well, once the company saves it
    # The automatic floor takeoff when plans are first read (floor_auto.py): auto = the floor model only on an
    # unmetered or test workspace (free steps everywhere) | on = the floor model on a metered workspace too | off.
    "auto_floor_takeoff": "auto",
    # How a transition profile at doorways is bought (the project's estimating rule transition_sticks starts from this):
    # pooled = every run's LF summed, then rounded up to whole sticks (offcuts reused) | per_doorway = each doorway
    # threshold its own whole stick(s), offcuts never carried to another doorway (some contractors' rule).
    "transition_sticks": "pooled",
    # Takeoff rules that differ between contractors, stated to the assistant as this company's rule (takeoff_methods.py):
    # base behind appliances: "" = follow the documents | run = base continues behind them | gap = base stops at them;
    # wall tile top trim: when_specified = only where the documents call for one | each_field = every wall-tile field.
    "base_behind_appliances": "",
    "wall_tile_top_trim": "when_specified",
    # The setup sheet's "Start from sample prices" (company_setup.py sample kits): off for every company by default; real
    # customers import their own prices. on = a demo workspace (Michael's demo version) offers and installs the kits.
    # OTP_DEMO_SAMPLE_PRICES=1 turns it on for a whole server.
    "demo_sample_prices": "off",
    # ── Mail (inbox_actions.py, engines/rfq.py) ──
    # Inbox actions: mail to the company inbox gets a proposed one-click action (start a project from a bid invite, add an
    # addendum, apply a vendor quote's prices). on = offered; nothing runs without a person's click either way.
    "inbox_actions": "on",
    # Auto-import (inbox_actions.auto_import): a bid invite with its plans or specs attached (or on a link that needs no
    # sign-in) becomes a project on its own, its drawings and spec books are read, and the team is told when they are
    # ready for takeoff. off = the Inbox offers "Start project" and a person clicks it.
    "inbox_auto_import": "on",
    # Sending vendor RFQs from OpenTakeoff (the company's mail service). off = drafts only, the estimator sends them from
    # their own mail; on = a Send button on each draft (still a person's click per email).
    "rfq_send": "off",
    # When OpenTakeoff email leaves through a person's connected mailbox (mailboxes/, mail_transport.py): "draft" = a
    # draft in their mailbox they send themselves (the default; the owner's own rule is drafts only), "send" = sent on the
    # click. Without a connected mailbox the company's mail service sends, as before.
    "mail_send_mode": "draft",
    # RFQ quantities: on = each line shows the net takeoff quantity, the waste and the attic stock separately beside the
    # order total; off = the order total only. Carpet quoted in square yards (SY) or square feet (SF).
    "rfq_quantity_breakdown": "on",
    "rfq_carpet_unit": "SY",
    # Purchase orders (purchase_orders.py): a PO number is po_prefix + a running number starting at po_start_number. A
    # number is never reused, not even after its PO is cancelled.
    "po_prefix": "PO-",
    "po_start_number": 1001,
    # The company's time zone (IANA name): when "bid due" and the daily summary emails go out (job_alerts.py).
    "time_zone": "America/New_York",
    # Company markups a NEW estimate starts with (modules/estimator_guide/model.py reads them as its field defaults); an
    # estimate keeps its own once saved, so changing these never re-prices an existing bid. Percents, as on the estimate.
    "default_labor_margin_pct": 30.0,
    "default_material_margin_pct": 30.0,
    "default_tax_rate_pct": 0.0,         # sales tax on the marked-up material bid; 0 until the company types its own rate
    "default_freight_rate_pct": 2.0,     # materials handling, a pass-through on material cost
    "default_overhead_pct": 0.0,
    "default_contingency_pct": 0.0,
    "default_bond_pct": 0.0,
    # Profit on the bid (the estimate's profit_pct, priced on the total like a template's): asked for in company setup
    # beside the margins (UX audit #77). 0 = none, so a company that never sets it prices exactly as before.
    "default_profit_pct": 0.0,
    # Round the base bid up to the next multiple of this amount (the estimate's round_to; 0 = off). Money, not a percent.
    "default_round_to": 0.0,
    # How the company prices a unit of work (owner 2026-10-20: "installed price should be left to how the company does
    # it in thier workspace setup preferences"): "separate" = material at cost + markup, labor at a rate + markup (the
    # bid sheet's method, and one company's); "installed" = one installed price per unit that already carries labor and material.
    # A project can override it (WorksheetModel.pricing_method). Installed prices are the sell price unless the company
    # sets a margin, and are taxed only at installed_tax_pct (0 = the price already includes it).
    "pricing_method": "separate",
    # How the estimate rounds money (pricing.rounding_method): "per_line" = each line's printed quantity x printed unit
    # cost and its sell rounded to the cent, sections are sums of lines; "sheet" = the company bid sheet's way (Spline):
    # quantities x unit costs carried unrounded through freight, tax, margins and the total, each reported figure
    # rounded once; "sheet_rows" = each line's extended cost to the cent, each row rounded once, bid = sum of the rows.
    "rounding_method": "per_line",
    # What sales tax is figured on (the markup stack's tax step): "sell" = the marked-up material price (tax after the
    # markup); "cost" = the material cost, passed through without markup; "cost_marked_up" = the material cost, then
    # marked up with it (tax before the markup). A project or a tax jurisdiction can state its own.
    "tax_basis": "sell",
    # A tile finish with a figured layout: "larger" = order the larger of the layout's whole tiles and net x (1 + the
    # row's waste %); "layout" = the layout alone (its cuts are the waste).
    "tile_waste_rule": "larger",
    # How labor / material markups were TYPED in setup: "margin" (share of the sell) or "markup" (on cost). They are
    # always stored as margins; the Markups sheet reopens in this basis, so a 20 % markup still reads 20 % markup.
    "markup_basis": "margin",
    "installed_margin_pct": 0.0,
    "installed_tax_pct": 0.0,
}
# Company estimating choices that are one of a few named methods (labelled in the setup Markups sheet).
CHOICES = {"rounding_method": ("per_line", "sheet", "sheet_rows"), "tax_basis": ("sell", "cost", "cost_marked_up"),
           "tile_waste_rule": ("larger", "layout"), "markup_basis": ("margin", "markup")}
# The estimate field each company markup default seeds, and the highest value it takes (a margin of 100% divides by 0).
MARKUP_DEFAULTS = {"default_labor_margin_pct": ("labor_margin_pct", 95.0), "default_material_margin_pct": ("material_margin_pct", 95.0),
                   "default_tax_rate_pct": ("tax_rate_pct", 100.0), "default_freight_rate_pct": ("freight_rate_pct", 100.0),
                   "default_overhead_pct": ("overhead_pct", 100.0), "default_contingency_pct": ("contingency_pct", 100.0),
                   "default_bond_pct": ("bond_pct", 100.0), "default_profit_pct": ("profit_pct", 100.0),
                   "default_round_to": ("round_to", 1_000_000.0)}

PRICING_METHODS = ("separate", "installed")
# The company setup walk-through's steps (CompanySetup.jsx STEPS), the only values setup_steps keeps.
SETUP_STEPS = ("company", "trades", "cost_data", "import", "conditions", "labor", "markups", "proposal", "team", "first_bid")
# The walk-through's step ids before the setup sheets; a workspace that saved them keeps meaning the same sheet.
LEGACY_STEPS = {"pricing_method": "markups", "pricing": "cost_data", "proposals": "proposal", "team": "team"}
REGIONS = ("us", "ca", "uk", "ie", "eu", "au", "nz", "other")
TRADE_ROLES = ("sub", "gc", "both")
# The admin's minimum margin is a percent below 100 like a margin (it is not an estimate field: nothing seeds from it).
MARKUP_DEFAULTS["min_margin_pct"] = ("", 95.0)
# Installed-price markups: a gross margin below 100 (it divides), a tax rate up to 100.
MARKUP_DEFAULTS["installed_margin_pct"] = ("installed_margin_pct", 95.0)
MARKUP_DEFAULTS["installed_tax_pct"] = ("installed_tax_pct", 100.0)

# String / list keys — everything else coerces to float in update_settings, and a key
# missing from this set is SILENTLY DROPPED there (float("Acme…") fails → skip), so
# every new non-numeric DEFAULTS key must be listed or its saves vanish.
_NON_NUMERIC = ("home_base_address", "productivity_by_type",
                "company_name", "company_contact", "company_address", "company_phone",
                "company_email", "warranty_text", "standard_inclusions", "standard_exclusions",
                "stub_mode", "supporting_waste", "trades_in_scope", "currency", "units_system", "auto_floor_takeoff", "transition_sticks", "base_behind_appliances", "wall_tile_top_trim",
                "demo_sample_prices", "inbox_actions", "inbox_auto_import", "rfq_send", "rfq_quantity_breakdown", "rfq_carpet_unit", "mail_send_mode",
                "company_license", "service_area", "terms_text", "setup_done", "setup_steps", "pricing_method", "rounding_method", "tax_basis", "tile_waste_rule", "markup_basis", "po_prefix", "time_zone",
                "setup_skipped", "setup_sheet", "setup_checklist", "company_region", "trade_role", "primary_trade", "setup_team",
                "setup_team_people", "plan_indexer_cost_ok")
_CHOICES = {"base_behind_appliances": ("", "run", "gap"), "wall_tile_top_trim": ("when_specified", "each_field"),
            "demo_sample_prices": ("off", "on")}
_LISTS = {"standard_inclusions", "standard_exclusions", "setup_steps", "setup_skipped"}

# The company logo for the app chrome (Settings → Company): a small raster/SVG image kept
# inline as a data: URL so it travels with the workspace backup like every other setting.
# Shown only through <img> (an SVG there cannot run script); anything that is not a small
# image data URL is refused in update_settings rather than stored.
DEFAULTS["company_logo"] = ""
_NON_NUMERIC = _NON_NUMERIC + ("company_logo",)
# Change orders: overhead and profit on credits. "net_increase" (A201 §7.3.8): a net decrease is credited at net cost,
# without the markups; "full": credits carry the bid's markups like additions.
DEFAULTS["co_markup_on_credits"] = "net_increase"
_NON_NUMERIC = _NON_NUMERIC + ("co_markup_on_credits",)
_CHOICES["co_markup_on_credits"] = ("net_increase", "full")
# The CLIENT proposal's overhead, contingency, profit and bond (live test #64): "rolled" carries them inside the labor,
# materials and other rows and their lines, so the GC reads one price per line and one total; "itemized" prints each as
# its own row. An Internal draft always itemizes them (proposal_export.roll_markups).
DEFAULTS["proposal_client_markups"] = "rolled"
_NON_NUMERIC = _NON_NUMERIC + ("proposal_client_markups",)
_CHOICES["proposal_client_markups"] = ("rolled", "itemized")
# A Library price older than this many days (by the date on its quote, invoice or bid) is marked "Old price"; it still
# prices the estimate (library_drop.price_age, frontend lib/priceAge.js).
DEFAULTS["price_stale_days"] = 180.0
TEXT_LIMITS = {"company_name": 120, "company_address": 300}   # characters; company_email is held to 254 (RFC 5321)
_EMAIL = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]{2,}$")
LOGO_MAX_CHARS = 400_000   # ≈ 290 KB of image once base64-decoded
_LOGO_PREFIXES = ("data:image/png;base64,", "data:image/jpeg;base64,", "data:image/webp;base64,", "data:image/svg+xml;base64,")


def _valid_logo(v: Any) -> bool:
    s = str(v or "")
    return s == "" or (len(s) <= LOGO_MAX_CHARS and s.startswith(_LOGO_PREFIXES))
# Scalar numerics (the productivity table is a nested dict, handled separately).
_NUMERIC = {k for k in DEFAULTS if k not in _NON_NUMERIC}
# Whole-number counts (floored at 1).
_INT_MIN1 = {"guys_per_room", "default_crew", "po_start_number"}


def get_settings() -> dict[str, Any]:
    """Company settings, defaults filled in for any missing/unknown key."""
    data = dict(DEFAULTS)
    from collab import workspace
    if workspace.enabled():
        saved = workspace.read_json(_path(), {})
        data.update({k:v for k,v in saved.items() if k in DEFAULTS})
        return data
    if _path().exists():
        try:
            import store
            saved = store.read_record(_path(), "settings", label="company settings", scope="workspace")
            data.update({k: v for k, v in saved.items() if k in DEFAULTS})
        except Exception:
            pass  # a file with no usable earlier save falls back to defaults rather than 500ing the bid; the person is told (store.read_record)
    return data


def estimate_default(field: str, fallback: float) -> float:
    """The company's starting value for a new estimate's markup ``field`` (labor_margin_pct, tax_rate_pct, ...), else
    ``fallback``: the default factory of that WorksheetModel field. Never raises; a settings read that fails is the fallback."""
    key = "default_" + field
    try:
        v = float(get_settings().get(key, fallback))
    except Exception:  # noqa: BLE001 - a model must always construct
        return fallback
    return v if math.isfinite(v) and 0 <= v <= MARKUP_DEFAULTS.get(key, ("", 100.0))[1] else fallback


def saved_value(key: str) -> Any:
    """A setting only if the company explicitly saved it (None = still the default).
    Lets a new default (e.g. supporting_waste "finish", which the browser order report
    has always used) leave behaviour that never read it unchanged until someone opts in."""
    from collab import workspace
    if workspace.enabled():   # the same store get_settings reads on a shared workspace
        saved = workspace.read_json(_path(), {})
        return saved.get(key) if isinstance(saved, dict) else None
    if _path().exists():
        try:
            return json.loads(_path().read_text()).get(key)
        except Exception:
            return None
    return None

from collab.workspace import Lock


# How long a proposal is valid, in days: a whole number from 1 to 365 (W10 g: 0, 45.5 and 1,000,000 were saved, -5 was
# dropped with no word). The Proposal sheet (frontend lib/setupModel.js validDays) and the assistant's tool hold the same.
VALID_DAYS = (1, 365)
VALID_DAYS_MESSAGE = "Enter a whole number of days from 1 to 365."


def valid_days(value) -> int | None:
    """`value` as a number of days a proposal is valid, or None when it is not a whole number from 1 to 365."""
    if isinstance(value, bool):
        return None
    try:
        f = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f) or not f.is_integer() or not VALID_DAYS[0] <= f <= VALID_DAYS[1]:
        return None
    return int(f)


def field_errors(fields: dict) -> dict[str, str]:
    """{field: sentence} for values the settings form must not answer "Saved." to (QA 2026-11-30: an invalid company
    email was dropped while the page said Saved). The API refuses the whole save with these (422 invalid_fields), so the
    person sees the field and fixes it; the module's own update_settings still skips a bad value for its other callers."""
    out: dict[str, str] = {}
    if not isinstance(fields, dict):
        return out
    if "company_email" in fields:
        text = " ".join(str(fields.get("company_email") or "").split())
        if text and not _EMAIL.match(text):
            out["company_email"] = "Enter an email address like estimating@example.com, or leave it blank."
        elif len(text) > TEXT_LIMITS.get("company_email", 254):
            out["company_email"] = "That email address is too long."
    if "proposal_valid_days" in fields and valid_days(fields.get("proposal_valid_days")) is None:
        out["proposal_valid_days"] = VALID_DAYS_MESSAGE
    for k, limit in TEXT_LIMITS.items():
        if k in fields and k != "company_email":
            text = " ".join(str(fields.get(k) or "").split()) if k == "company_name" else str(fields.get(k) or "").strip()
            if len(text) > limit:
                out[k] = f"Keep it under {limit:,} characters."
    return out


_LOCK = Lock("settings")

def update_settings(**fields: Any) -> dict[str, Any]:
    """Patch known keys (unknowns ignored). Numbers coerced + floored at 0;
    guys_per_room floored at 1. Bad values are skipped, not fatal. A change to the company's trades re-seeds the cost
    library's standard cost codes for them (costbook.sync_trade_cost_codes: added for a new trade, an untouched,
    unused one of a trade no longer picked removed; never a code the company made or a line uses)."""
    before = saved_value("trades_in_scope") if "trades_in_scope" in fields else None
    data = _update_settings(**fields)
    if "trades_in_scope" in fields and saved_value("trades_in_scope") != before:
        try:
            import costbook
            costbook.sync_trade_cost_codes()
        except Exception:  # noqa: BLE001 - the trades are saved; the codes follow on the next Library read
            import logging
            logging.getLogger(__name__).warning("cost codes were not re-seeded for the new trades", exc_info=True)
    return data


def _update_settings(**fields: Any) -> dict[str, Any]:
    with _LOCK:
        data = get_settings()
        try:
            from collab import workspace as _shared
            saved_keys = set(_shared.read_json(_path(), {})) if _shared.enabled() else (
                set(json.loads(_path().read_text())) if _path().exists() else set())
        except (ValueError, TypeError, OSError):
            saved_keys = set()
        changed = set()
        # Productivity table — a nested {label → units/guy/day} dict, merged per-key.
        # rate>0 sets a type; 0/blank clears it. Labels normalized (lower + collapsed ws).
        prod = fields.pop("productivity_by_type", None)
        if isinstance(prod, dict):
            cur = dict(data.get("productivity_by_type") or {})
            for label, v in prod.items():
                key = " ".join(str(label).lower().split())
                if not key:
                    continue
                try:
                    fv = float(v)
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(fv):
                    continue
                if fv > 0:
                    cur[key] = fv
                else:
                    cur.pop(key, None)
            data["productivity_by_type"] = cur
            changed.add("productivity_by_type")
        for k, v in fields.items():
            if k not in DEFAULTS:
                continue
            if k in ("stub_mode", "supporting_waste"):
                choices = ("flat", "unpriced") if k == "stub_mode" else ("own", "finish")
                if v in choices:
                    data[k] = v
                    changed.add(k)
                continue
            if k == "company_logo":
                if _valid_logo(v):
                    data[k] = str(v or "")
                    changed.add(k)
                continue
            if k in TEXT_LIMITS or k == "company_email":
                # A name or address past its limit, or an email that is not one, is skipped like any bad value (the
                # saved one stays): a 5,000-character name printed on every proposal is not a name.
                text = " ".join(str(v or "").split()) if k in ("company_name", "company_email") else str(v or "").strip()
                if len(text) <= TEXT_LIMITS.get(k, 254) and (k != "company_email" or text == "" or _EMAIL.match(text)):
                    data[k] = text
                    changed.add(k)
                continue
            if k == "currency":
                from display_format import currency_code
                try:
                    data[k] = currency_code(v, blank=True)
                    changed.add(k)
                except ValueError:
                    pass
                continue
            if k == "auto_floor_takeoff":
                if v in ("auto", "on", "off"):
                    data[k] = v
                    changed.add(k)
                continue
            if k == "transition_sticks":
                if v in ("pooled", "per_doorway"):
                    data[k] = v
                    changed.add(k)
                continue
            if k in _CHOICES:
                if v in _CHOICES[k]:
                    data[k] = v
                    changed.add(k)
                continue
            if k == "mail_send_mode":
                if v in ("draft", "send"):
                    data[k] = v
                    changed.add(k)
                continue
            if k == "po_prefix":
                text = str(v or "").strip()
                if re.fullmatch(r"[A-Za-z0-9 ._/-]{0,12}", text):
                    data[k] = text
                    changed.add(k)
                continue
            if k == "time_zone":
                from zoneinfo import ZoneInfo, available_timezones
                text = str(v or "").strip()
                if text in available_timezones():
                    ZoneInfo(text)
                    data[k] = text
                    changed.add(k)
                continue
            if k == "rfq_carpet_unit":
                if v in ("SY", "SF"):
                    data[k] = v
                    changed.add(k)
                continue
            if k in ("inbox_actions", "inbox_auto_import", "rfq_send", "rfq_quantity_breakdown"):
                if v in ("on", "off"):
                    data[k] = v
                    changed.add(k)
                continue
            if k in CHOICES:
                if v in CHOICES[k]:
                    data[k] = v
                    changed.add(k)
                continue
            if k == "pricing_method":
                if v in PRICING_METHODS:
                    data[k] = v
                    changed.add(k)
                continue
            if k == "units_system":
                if v in ("imperial", "metric"):
                    data[k] = v
                    changed.add(k)
                continue
            if k == "trades_in_scope":
                if isinstance(v, list) and len(v) <= 64 and all(isinstance(x, str) and len(x.strip()) <= 80 for x in v):
                    data[k] = list(dict.fromkeys(x.strip().lower() for x in v if x.strip()))
                    changed.add(k)
                continue
            if k in ("setup_steps", "setup_skipped"):
                if isinstance(v, (list, tuple)):
                    data[k] = list(dict.fromkeys(str(x) for x in v if str(x) in SETUP_STEPS))
                    changed.add(k)
                continue
            if k in ("setup_sheet", "company_region", "trade_role", "setup_team"):
                allowed = {"setup_sheet": SETUP_STEPS, "company_region": REGIONS, "trade_role": TRADE_ROLES,
                           "setup_team": ("solo", "requested")}[k]
                if v == "" or v in allowed:
                    data[k] = v
                    changed.add(k)
                continue
            if k == "setup_team_people":
                # [{name, email, role}] — at most 50 people, short plain fields, a known role (Team sheet, e2e4)
                if isinstance(v, list) and len(v) <= 50 and all(isinstance(x, dict) for x in v):
                    people = []
                    for x in v:
                        name, email = str(x.get("name") or "").strip()[:120], str(x.get("email") or "").strip()[:200]
                        role = x.get("role") if x.get("role") in ("admin", "estimator", "reviewer") else "estimator"
                        if name or email:
                            people.append({"name": name, "email": email, "role": role})
                    data[k] = people
                    changed.add(k)
                continue
            if k == "setup_checklist":
                text = str(v or "").strip()
                if text == "" or re.fullmatch(r"dismissed [0-9TZ:.+-]{1,40}", text):
                    data[k] = text
                    changed.add(k)
                continue
            if k in _LISTS:
                # a list stays a list — the generic branch below would stringify it
                if isinstance(v, (list, tuple)):
                    data[k] = [str(x).strip() for x in v if str(x).strip()]
                    changed.add(k)
                continue
            if k == "proposal_valid_days":
                days = valid_days(v)
                if days is not None:   # anything else keeps the saved value (field_errors names it to the form)
                    data[k] = days
                    changed.add(k)
                continue
            if k in _NUMERIC:
                try:
                    v = float(v)
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(v) or v < 0:
                    continue
                if k == "default_waste_pct" and v > 100:
                    continue    # a percent (8 == 8%); anything over 100 is a typo, not a waste factor
                if k in MARKUP_DEFAULTS and v > MARKUP_DEFAULTS[k][1]:
                    continue
                if k in _INT_MIN1:
                    v = max(1, int(round(v)))
            else:
                v = str(v).strip()
            data[k] = v
            changed.add(k)
        from collab import workspace
        if workspace.enabled():
            workspace.write_json(_path(), {k: v for k, v in data.items() if k in saved_keys or k in changed})
            return data
        p = _path()
        p.parent.mkdir(parents=True, exist_ok=True)
        import store
        workspace.atomic_write(p, json.dumps({k: v for k, v in data.items() if k in saved_keys or k in changed}, indent=2).encode(),
                               before_replace=store.keep_previous_save)
        return data
