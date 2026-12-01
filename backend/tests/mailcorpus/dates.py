"""How people and bid platforms write a bid date: many styles, labelled as an aware datetime in the job's zone."""
from __future__ import annotations

import random
from datetime import datetime
from zoneinfo import ZoneInfo

FAMILY = {
    "America/New_York": ("E", "Eastern"), "America/Detroit": ("E", "Eastern"),
    "America/Kentucky/Louisville": ("E", "Eastern"), "America/Indiana/Indianapolis": ("E", "Eastern"),
    "America/Chicago": ("C", "Central"), "America/Denver": ("M", "Mountain"), "America/Boise": ("M", "Mountain"),
    "America/Phoenix": ("M", "Mountain"), "America/Los_Angeles": ("P", "Pacific"),
    "America/Anchorage": ("AK", "Alaska"), "Pacific/Honolulu": ("H", "Hawaii"),
}
WINDOWS = {"E": "Eastern Time (US & Canada)", "C": "Central Time (US & Canada)", "M": "Mountain Time (US & Canada)",
           "P": "Pacific Time (US & Canada)", "AK": "Alaska", "H": "Hawaii"}


def abbr(dt: datetime, zone: str, rng: random.Random, *, loose: bool = True) -> str:
    """The abbreviation a person writes. ``loose``: people often write the standard one (EST) in summer."""
    fam, _ = FAMILY[zone]
    real = dt.tzname() or ""
    if zone == "America/Phoenix":
        return rng.choice(["MST", "MST", "Arizona time"])
    if zone == "Pacific/Honolulu":
        return "HST"
    if loose and rng.random() < 0.25:
        return {"E": "EST", "C": "CST", "M": "MST", "P": "PST", "AK": "AKST"}[fam]
    if rng.random() < 0.3:
        return {"E": "ET", "C": "CT", "M": "MT", "P": "PT", "AK": "AKT"}[fam]
    return real


def _h12(dt: datetime, rng: random.Random, *, dots: bool = False, zero: bool = False, compact: bool = False) -> str:
    h = dt.hour % 12 or 12
    ap = "AM" if dt.hour < 12 else "PM"
    if dots:
        ap = "a.m." if dt.hour < 12 else "p.m."
    if compact and dt.minute == 0:
        return f"{h}{ap.lower().replace('.', '')}"
    if dt.hour == 12 and dt.minute == 0 and rng.random() < 0.3:
        return "12:00 Noon"
    hh = f"{h:02d}" if zero else str(h)
    return f"{hh}:{dt.minute:02d} {ap}"


ORD = {1: "st", 2: "nd", 3: "rd", 21: "st", 22: "nd", 23: "rd", 31: "st"}

# style -> writer(dt, zone, rng) -> text. Styles at the end of the list are held out of train/dev.
def s_long(dt, z, r):
    return f"{dt:%A}, {dt:%B} {dt.day}, {dt.year} {_h12(dt, r)} {abbr(dt, z, r)}"


def s_slash(dt, z, r):
    return f"{dt:%m/%d/%Y} {_h12(dt, r, zero=True)} {abbr(dt, z, r)}"


def s_short_month(dt, z, r):
    return f"{dt:%b} {dt.day}, {dt.year} at {_h12(dt, r)} {FAMILY[z][1]}"


def s_outlook(dt, z, r):
    # Windows names a zone by its standard offset all year: "(UTC-06:00) Central Time (US & Canada)" in July too
    from datetime import datetime as _d
    off = _d(dt.year, 1, 15, 12, tzinfo=dt.tzinfo).utcoffset().total_seconds() / 3600
    sign = "-" if off < 0 else "+"
    o = abs(off)
    return f"{dt.month}/{dt.day}/{dt.year} {_h12(dt, r)} (UTC{sign}{int(o):02d}:{int((o % 1) * 60):02d}) {WINDOWS[FAMILY[z][0]]}"


def s_local(dt, z, r):
    return f"{_h12(dt, r, dots=True)} local time on {dt:%A}, {dt:%B} {dt.day}, {dt.year}"


def s_casual(dt, z, r):
    day = r.choice([f"{dt:%a}", f"{dt:%A}", ""])
    return f"{day + ' ' if day else ''}{dt.month}/{dt.day} @ {_h12(dt, r, compact=True)}"


def s_iso(dt, z, r):
    return f"{dt:%Y-%m-%d} {dt:%H:%M} {abbr(dt, z, r)}"


def s_ordinal(dt, z, r):
    return f"{dt:%B} {dt.day}{ORD.get(dt.day, 'th')}, {dt.year} by {_h12(dt, r)} {abbr(dt, z, r)}"


def s_military(dt, z, r):           # held out
    return f"{dt.day:02d}-{dt:%b}-{dt.year} {dt:%H%M} hrs ({FAMILY[z][1]})"


def s_legal(dt, z, r):              # held out
    return f"{_h12(dt, r, dots=True)}, {FAMILY[z][1]} Time, on {dt:%A} the {dt.day}{ORD.get(dt.day, 'th')} day of {dt:%B}, {dt.year}"


STYLES = [s_long, s_slash, s_short_month, s_outlook, s_local, s_casual, s_iso, s_ordinal, s_military, s_legal]
HELD_OUT = {s_military, s_legal}
# styles that do not name a zone: the job's own zone applies (the label still carries it)
NO_ZONE = {s_local, s_casual}


def styles_for(split: str) -> list:
    base = [s for s in STYLES if s not in HELD_OUT]
    return base + sorted(HELD_OUT, key=lambda f: f.__name__) * 2 if split == "test" else base


def write(dt: datetime, zone: str, rng: random.Random, split: str, *, style=None) -> tuple[str, object]:
    style = style or rng.choice(styles_for(split))
    return style(dt, zone, rng), style


def aware(y: int, m: int, d: int, hh: int, mm: int, zone: str) -> datetime:
    return datetime(y, m, d, hh, mm, tzinfo=ZoneInfo(zone))
