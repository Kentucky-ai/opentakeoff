"""Dates, times and time zones as bid mail writes them, read deterministically.

``parse(text, zone_hint=..., ref=...)`` finds one date (and the time beside it) in a short span of text and answers a
:class:`When`: the wall-clock date and time, the IANA zone when the text names one (EST, Central, "(UTC-06:00) Central
Time", Arizona time...) or the hint applies ("local time", or no zone at all), and whether the zone was stated or
inferred. A year left out ("Tues 12/8 @ 2pm") is the one that puts the date nearest after the message was sent.

Zones: a US zone family (Eastern, Central, Mountain, Pacific, Alaska, Hawaii) is turned into the IANA zone the job's
state uses (Mountain in Arizona is America/Phoenix, which keeps no daylight time). People write "EST" in July and mean
the Eastern clock, so a stated abbreviation picks the family, never a fixed offset.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MONTHS = {m: i for i, ms in enumerate(
    [("jan", "january", "ene", "enero", "janv", "janvier"), ("feb", "february", "febrero", "fev", "fevr", "fevrier", "février"),
     ("mar", "march", "marzo", "mars"), ("apr", "april", "abr", "abril", "avr", "avril"), ("may", "mayo", "mai"),
     ("jun", "june", "junio", "juin"), ("jul", "july", "julio", "juil", "juillet"), ("aug", "august", "ago", "agosto", "aout", "août"),
     ("sep", "sept", "september", "septiembre", "septembre"), ("oct", "october", "octubre", "octobre"),
     ("nov", "november", "noviembre", "novembre"), ("dec", "december", "dic", "diciembre", "déc", "decembre", "décembre")], 1)
    for m in ms}
MONTH_RE = "|".join(sorted((re.escape(k) for k in MONTHS), key=len, reverse=True))
WEEKDAY = r"(?:mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)(?:day|nesday|sday|urday|rsday)?\.?"

# family -> IANA zone by state (the default when the state is unknown is the family's main zone)
FAMILY_ZONE = {"E": "America/New_York", "C": "America/Chicago", "M": "America/Denver", "P": "America/Los_Angeles",
               "AK": "America/Anchorage", "H": "Pacific/Honolulu"}
STATE_FAMILY = {
    **{s: "E" for s in ("CT", "DE", "DC", "FL", "GA", "IN", "KY", "ME", "MD", "MA", "MI", "NH", "NJ", "NY", "NC", "OH",
                        "PA", "RI", "SC", "VT", "VA", "WV")},
    **{s: "C" for s in ("AL", "AR", "IL", "IA", "KS", "LA", "MN", "MS", "MO", "NE", "ND", "OK", "SD", "TN", "TX", "WI")},
    **{s: "M" for s in ("AZ", "CO", "ID", "MT", "NM", "UT", "WY")},
    **{s: "P" for s in ("CA", "NV", "OR", "WA")}, "AK": "AK", "HI": "H",
}
STATE_ZONE = {"AZ": "America/Phoenix", "MI": "America/Detroit", "IN": "America/Indiana/Indianapolis",
              "KY": "America/Kentucky/Louisville", "ID": "America/Boise", "HI": "Pacific/Honolulu",
              "AK": "America/Anchorage"}
# the cities of split states that keep the other clock
CITY_FAMILY = {("el paso", "TX"): "M", ("pensacola", "FL"): "C", ("panama city", "FL"): "C", ("knoxville", "TN"): "E",
               ("chattanooga", "TN"): "E", ("johnson city", "TN"): "E", ("bowling green", "KY"): "C",
               ("paducah", "KY"): "C", ("owensboro", "KY"): "C", ("evansville", "IN"): "C", ("gary", "IN"): "C",
               ("coeur d'alene", "ID"): "P", ("lewiston", "ID"): "P", ("tallahassee", "FL"): "E",
               ("louisville", "KY"): "E", ("lexington", "KY"): "E", ("nashville", "TN"): "C", ("memphis", "TN"): "C",
               ("boise", "ID"): "M", ("pierre", "SD"): "C", ("rapid city", "SD"): "M", ("bismarck", "ND"): "C",
               ("garden city", "KS"): "C", ("ontario", "OR"): "M"}
ABBR = {"EST": "E", "EDT": "E", "ET": "E", "CST": "C", "CDT": "C", "CT": "C", "MST": "M", "MDT": "M", "MT": "M",
        "PST": "P", "PDT": "P", "PT": "P", "AKST": "AK", "AKDT": "AK", "AKT": "AK", "HST": "H", "HDT": "H", "HAST": "H"}
SHORT = {"ET", "CT", "MT", "PT"}          # also a state (CT, MT) or a word: only right after a time
_ABBR = re.compile(r"(?<![A-Za-z])(" + "|".join(sorted(ABBR, key=len, reverse=True)) + r")(?![A-Za-z])")
_WORD = re.compile(r"\b(eastern|central|mountain|pacific|alaska(?:n)?|hawaii(?:an)?(?:[- ]aleutian)?|arizona)"
                   r"(?:\s+(?:standard|daylight|prevailing))?(?:\s+time)?\b", re.I)
WORD_FAMILY = {"eastern": "E", "central": "C", "mountain": "M", "pacific": "P", "alaska": "AK", "alaskan": "AK",
               "hawaii": "H", "hawaiian": "H", "arizona": "M"}
OFFSET_FAMILY = {-5: "E", -4: "E", -6: "C", -7: "M", -8: "P", -9: "AK", -10: "H"}


# Standard offsets (hours) and whether the zone keeps US daylight time: the fallback when the operating system has no
# time-zone database (Windows without the tzdata package), so a bid date never loses its zone there.
US_ZONES = {"America/New_York": (-5, True), "America/Detroit": (-5, True), "America/Kentucky/Louisville": (-5, True),
            "America/Indiana/Indianapolis": (-5, True), "America/Chicago": (-6, True), "America/Denver": (-7, True),
            "America/Boise": (-7, True), "America/Phoenix": (-7, False), "America/Los_Angeles": (-8, True),
            "America/Anchorage": (-9, True), "Pacific/Honolulu": (-10, False), "UTC": (0, False)}


class USZone(tzinfo):
    """A US zone by the rules in force since 2007: daylight time from 2:00 on the second Sunday of March to 2:00 on
    the first Sunday of November."""

    def __init__(self, key: str):
        self.key = key
        self._std, self._dst = US_ZONES[key]

    @staticmethod
    def _sunday(year: int, month: int, nth: int) -> datetime:
        d = datetime(year, month, 1)
        d += timedelta(days=(6 - d.weekday()) % 7)
        return d + timedelta(weeks=nth - 1)

    def _is_dst(self, dt: datetime) -> bool:
        if not self._dst or dt is None:
            return False
        naive = dt.replace(tzinfo=None)
        start = self._sunday(naive.year, 3, 2).replace(hour=2)
        end = self._sunday(naive.year, 11, 1).replace(hour=2)
        return start <= naive < end

    def utcoffset(self, dt):
        return timedelta(hours=self._std + (1 if self._is_dst(dt) else 0))

    def dst(self, dt):
        return timedelta(hours=1 if self._is_dst(dt) else 0)

    def tzname(self, dt):
        return self.key

    def __repr__(self):
        return f"USZone({self.key!r})"


def tz(name: str):
    """The zone ``name``: the system's database, else the built-in US rules (None for an unknown name)."""
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return USZone(name) if name in US_ZONES else None


def zone_for(family: str, state: str = "", city: str = "") -> str:
    st = (state or "").upper()
    if city and (city.lower(), st) in CITY_FAMILY:
        fam_city = CITY_FAMILY[(city.lower(), st)]
        if fam_city == family:
            return STATE_ZONE.get(st, FAMILY_ZONE[family]) if STATE_FAMILY.get(st) == family else FAMILY_ZONE[family]
    if family == "M" and st == "AZ":
        return "America/Phoenix"
    if STATE_FAMILY.get(st) == family and st in STATE_ZONE:
        return STATE_ZONE[st]
    return FAMILY_ZONE[family]


def local_zone(state: str = "", city: str = "") -> str | None:
    """The zone a place keeps (its city when the state is split), or None for an unknown place."""
    st = (state or "").upper()
    fam = CITY_FAMILY.get(((city or "").lower(), st)) or STATE_FAMILY.get(st)
    return zone_for(fam, st, city) if fam else None


@dataclass
class When:
    day: date
    at: time | None
    zone: str | None            # IANA
    zone_stated: bool           # the text named the zone (else it came from the hint)
    span: tuple[int, int]

    def aware(self) -> datetime | None:
        if self.at is None or not self.zone:
            return None
        z = tz(self.zone)
        return datetime.combine(self.day, self.at).replace(tzinfo=z) if z is not None else None

    def iso(self) -> str:
        """Aware ISO when the zone is known, else the naive wall time ('' time = midnight-less date only)."""
        a = self.aware()
        if a is not None:
            return a.isoformat()
        if self.at is None:
            return self.day.isoformat()
        return datetime.combine(self.day, self.at).isoformat()


_TIME = re.compile(
    r"(?<![\d:/.-])(?:(?P<noon>12:00\s*noon|noon)|(?P<mid>midnight)|"
    r"(?P<h>\d{1,2})(?::(?P<m>\d{2}))?(?::\d{2})?\s*(?P<ap>a\.?\s?m\.?|p\.?\s?m\.?|am|pm|a|p)(?![a-z])|"
    r"(?P<h24>[01]?\d|2[0-3]):(?P<m24>[0-5]\d)(?::\d{2})?(?!\s*(?:a\.?m|p\.?m))|"
    r"(?P<mil>[01]\d|2[0-3])(?P<milm>[0-5]\d)\s*(?:hrs|hours|h)\b|"
    r"(?P<oc>\d{1,2})\s*o'?clock\s*(?P<ocap>a\.?m\.?|p\.?m\.?)?)", re.I)

_DATES = [
    # 2026-12-08
    re.compile(r"(?<!\d)(?P<y>20\d{2})-(?P<mo>\d{1,2})-(?P<d>\d{1,2})(?!\d)"),
    # 12/08/2026, 12-8-26, 12.08.2026
    re.compile(r"(?<![\d/])(?P<mo>\d{1,2})[/.-](?P<d>\d{1,2})[/.-](?P<y>(?:20)?\d{2})(?![\d/])"),
    # 08-Dec-2026, 8 December 2026, 8 de diciembre de 2026
    re.compile(rf"(?<!\d)(?P<d>\d{{1,2}})(?:st|nd|rd|th)?[\s-]+(?:de\s+)?(?P<mon>{MONTH_RE})\.?[\s,-]+(?:de\s+)?(?P<y>20\d{{2}})(?!\d)", re.I),
    # December 8, 2026 / Dec. 8th 2026 / December 8
    re.compile(rf"\b(?P<mon>{MONTH_RE})\.?\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s*(?P<y>20\d{{2}}))?(?!\d)", re.I),
    # the 8th day of December, 2026
    re.compile(rf"(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s+day\s+of\s+(?P<mon>{MONTH_RE}),?\s*(?P<y>20\d{{2}})?", re.I),
    # 12/8 (no year)
    re.compile(r"(?<![\d/])(?P<mo>1[0-2]|0?[1-9])/(?P<d>3[01]|[12]\d|0?[1-9])(?![\d/])"),
]


def _year(y: str | None, mo: int, d: int, ref: datetime | None) -> int | None:
    if y:
        yy = int(y)
        return yy + 2000 if yy < 100 else yy
    if ref is None:
        return None
    base = ref.date() if isinstance(ref, datetime) else ref
    for cand in (base.year, base.year + 1, base.year - 1):
        try:
            dd = date(cand, mo, d)
        except ValueError:
            continue
        if base - timedelta(days=45) <= dd <= base + timedelta(days=320):
            return cand
    return base.year


def find_dates(text: str, ref: datetime | None = None) -> list[tuple[date, tuple[int, int]]]:
    out = []
    taken: list[tuple[int, int]] = []
    for rx in _DATES:
        for m in rx.finditer(text):
            if any(a <= m.start() < b or a < m.end() <= b for a, b in taken):
                continue
            g = m.groupdict()
            try:
                mo = MONTHS[g["mon"].lower().rstrip(".")] if g.get("mon") else int(g["mo"])
                d = int(g["d"])
                y = _year(g.get("y"), mo, d, ref)
                if y is None:
                    continue
                out.append((date(y, mo, d), m.span()))
                taken.append(m.span())
            except (ValueError, KeyError):
                continue
    out.sort(key=lambda x: x[1][0])
    return out


def find_times(text: str) -> list[tuple[time, tuple[int, int]]]:
    out = []
    for m in _TIME.finditer(text):
        g = m.groupdict()
        try:
            if g["noon"]:
                t = time(12, 0)
            elif g["mid"]:
                t = time(0, 0)
            elif g["h"]:
                h, mi = int(g["h"]), int(g["m"] or 0)
                ap = g["ap"].lower().replace(".", "").replace(" ", "")
                if not 1 <= h <= 12:
                    continue
                if ap in ("a", "p") and not g["m"]:
                    continue                      # "8 a" is not a time
                h = (h % 12) + (12 if ap.startswith("p") else 0)
                t = time(h, mi)
            elif g["h24"]:
                t = time(int(g["h24"]), int(g["m24"]))
            elif g["mil"]:
                t = time(int(g["mil"]), int(g["milm"]))
            elif g["oc"]:
                h = int(g["oc"])
                ap = (g["ocap"] or "").lower().replace(".", "")
                h = (h % 12) + (12 if ap.startswith("p") else 0) if ap else h
                t = time(h, 0)
            else:
                continue
        except ValueError:
            continue
        out.append((t, m.span()))
    return out


def find_family(text: str, after_time: int | None = None) -> str | None:
    """The zone family ``text`` names: an explicit UTC offset, an abbreviation (EST, CDT...; the two-letter ones only
    right after a time, ``after_time`` being where that time ends) or a word (Central, Mountain Time...)."""
    m = re.search(r"(?:UTC|GMT)\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?", text, re.I)
    mw = _WORD.search(text)
    if m and mw:
        # Windows' "(UTC-06:00) Central Time (US & Canada)": the name decides (the offset is the standard one)
        return WORD_FAMILY.get(mw.group(1).lower().split("-")[0].split()[0])
    if m:
        fam = OFFSET_FAMILY.get(int(m.group(2)) * (-1 if m.group(1) == "-" else 1))
        if fam:
            return fam
    for mm in _ABBR.finditer(text):
        ab = mm.group(1)
        if ab in SHORT and (after_time is None or mm.start() < after_time
                            or not re.fullmatch(r"[\s(]{0,3}", text[after_time:mm.start()])):
            continue
        return ABBR[ab]
    mw = _WORD.search(text)
    if mw:
        w = mw.group(1).lower().split("-")[0].split()[0]
        return WORD_FAMILY.get(w)
    return None


def parse(text: str, *, zone_hint: str | None = None, ref: datetime | None = None, state: str = "",
          city: str = "") -> When | None:
    """The first date in ``text`` with the time nearest it."""
    if not text:
        return None
    dates_ = find_dates(text, ref)
    if not dates_:
        return None
    day, span = dates_[0]
    times = find_times(text)
    # the time nearest the date (either side), within a short reach
    best, best_d = None, 10 ** 9
    for t, ts in times:
        if span[0] <= ts[0] < span[1]:
            continue
        dist = ts[0] - span[1] if ts[0] >= span[1] else span[0] - ts[1]
        if dist < best_d and dist <= 60:
            best, best_d = (t, ts), dist
    lo = min(span[0], best[1][0]) if best else span[0]
    hi = max(span[1], best[1][1]) if best else span[1]
    window = text[max(0, lo - 40):hi + 60]
    fam = find_family(window, after_time=(best[1][1] - max(0, lo - 40)) if best else None)
    if "local time" in text[max(0, lo - 40):hi + 40].lower() and zone_hint:
        fam = None                                   # "2:00 p.m. local time": the job's own clock
    zone, stated = None, False
    if fam:
        zone, stated = zone_for(fam, state, city), True
    elif zone_hint:
        zone = zone_hint
    return When(day=day, at=best[0] if best else None, zone=zone, zone_stated=stated, span=(lo, hi))
