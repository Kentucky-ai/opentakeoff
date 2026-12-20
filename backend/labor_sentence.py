"""Labor in one sentence: "My crew hangs 1,200 SF of board a day, 3 guys, $85 an hour loaded" -> $1.70 per SF, with the
math shown.

    labor cost per unit = crew size x hours a day x loaded rate per hour / units the crew installs a day

What is read (rules, no model):
    output      "1,200 SF a day", "hangs 1200 sf/day", "does 40 doors a day", "150 LF an hour", "per man" / "each"
    crew        "3 guys", "crew of 3", "a 2-man crew", "two hangers", "by myself" (1)
    rate        "$85 an hour", "$85/hr", "at 85 per hour", "$680 a day" (a day rate per person)
    hours       "10-hour days", "8 hrs a day" (default 8)
    burden      "plus 30% burden" (added to the rate when the rate is not already "loaded" or "burdened")
Output stated per person ("each guy hangs 400 SF") is multiplied by the crew. Anything missing is named, never guessed.
"""
from __future__ import annotations

import re

from library_units import read_unit, money as fmt

WORD_NUMBERS = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10,
                'eleven': 11, 'twelve': 12, 'a pair of': 2, 'a couple of': 2, 'couple': 2, 'pair': 2}
_NUM = r'(\d[\d,]*(?:\.\d+)?|' + '|'.join(sorted(WORD_NUMBERS, key=len, reverse=True)) + r')'
_UNIT = r'(sf|sq\.? ?ft|square feet|sy|square yards?|lf|lin(?:ear)?\.? ?f(?:ee)?t|linear feet|feet|ft|ea|each|cy|cubic yards?|' \
        r'sq|squares?|sheets?|doors?|openings?|fixtures?|devices?|heads?|boxes|units?|pieces?|tons?|gal(?:lons)?|rooms?|' \
        r'studs?|lengths?|sticks?|drops?|outlets?|lights?|windows?|frames?)'
PEOPLE = r'(?:guys?|men|man|people|persons?|workers?|hands?|hangers?|tapers?|finishers?|painters?|installers?|carpenters?|' \
         r'laborers?|electricians?|plumbers?|fitters?|apprentices?|journeymen|journeyman|helpers?|mechanics?|techs?|folks)'
_COUNTED = {'door': 'ea', 'opening': 'ea', 'fixture': 'ea', 'device': 'ea', 'head': 'ea', 'box': 'ea', 'unit': 'ea',
            'piece': 'ea', 'room': 'ea', 'stud': 'ea', 'length': 'ea', 'stick': 'ea', 'drop': 'ea', 'outlet': 'ea',
            'light': 'ea', 'window': 'ea', 'frame': 'ea', 'sheet': 'sheet', 'feet': 'lf', 'ft': 'lf', 'square': 'sq',
            'squares': 'sq'}


def _n(text) -> float:
    t = str(text).strip().lower()
    return float(WORD_NUMBERS[t]) if t in WORD_NUMBERS else float(t.replace(',', ''))


def _unit(text) -> str:
    t = text.lower().rstrip('s') if text.lower() not in ('sq', 'gallons', 'gal') else text.lower()
    t = re.sub(r'es$', '', text.lower()) if text.lower() == 'boxes' else t
    if t in _COUNTED:
        return _COUNTED[t]
    if t.startswith('square y'):
        return 'sy'
    if t.startswith('square f') or t.startswith('sq'):
        return 'sf' if t != 'sq' else 'sq'
    if t.startswith('lin') or t in ('linear feet',):
        return 'lf'
    if t.startswith('cubic'):
        return 'cy'
    unit, _ = read_unit(t, supplier=False)
    return unit


def read(text: str) -> dict:
    """{ok, per_unit, unit, hours_per_unit, crew, hours_per_day, rate, units_per_day, basis, math, missing, burden_pct}"""
    t = ' ' + re.sub(r'\s+', ' ', str(text or '').lower()) + ' '
    out = {'ok': False, 'per_unit': None, 'unit': '', 'hours_per_unit': None, 'crew': None, 'hours_per_day': 8.0,
           'rate': None, 'rate_per': 'hour', 'units_per_day': None, 'basis': 'crew', 'burden_pct': None, 'math': [],
           'missing': []}
    # hours in a day
    m = re.search(r'(\d{1,2}(?:\.\d)?)[- ]?(?:hour|hr)s?[- ]?(?:a |per |/)?(?:days?|shifts?)', t) or \
        re.search(r'(?:days?|shifts?) (?:are|of|is) (\d{1,2}) ?(?:hours|hrs)', t)
    if m:
        out['hours_per_day'] = float(m.group(1))
    # crew
    m = re.search(r'crew of ' + _NUM, t) or re.search(_NUM + r'[- ](?:man|person|guy|people)[- ]crew', t) or \
        re.search(_NUM + r' ' + PEOPLE + r'\b', t)
    if m:
        out['crew'] = _n(m.group(1))
    elif re.search(r'\b(by myself|just me|alone|one guy|single installer)\b', t) or re.search(
            r'\b(?:a|one|1) (?:plumber|electrician|fitter|pipefitter|carpenter|painter|installer|laborer|mason|tech(?:nician)?|'
            r'man|guy|worker|helper|hand|finisher|roofer|glazier|sprinkler fitter|tile setter|setter)\b', t):
        out['crew'] = 1.0
    # per person or per crew
    if re.search(r'\b(each|per (?:man|guy|person|worker|hanger|installer)|apiece|a man|a guy|one (?:man|guy) (?:can )?(?:does|hangs|installs|lays|paints))\b', t):
        out['basis'] = 'person'
    # rate: hourly, or a day rate per person
    m = re.search(r'\$\s?(\d[\d,]*(?:\.\d{1,2})?)\s*(?:/|an?|per)\s*(?:hour|hr)\b', t) or \
        re.search(r'(?:at|@)\s*\$?\s?(\d[\d,]*(?:\.\d{1,2})?)\s*(?:/|an?|per)\s*(?:hour|hr)\b', t) or \
        re.search(r'(\d[\d,]*(?:\.\d{1,2})?)\s*(?:dollars|bucks)\s*(?:an?|per|/)\s*(?:hour|hr)\b', t)
    if m:
        out['rate'] = float(m.group(1).replace(',', ''))
    else:
        m = re.search(r'\$\s?(\d[\d,]*(?:\.\d{1,2})?)\s*(?:/|an?|per)\s*(?:day|shift)\b', t)
        if m:
            out['rate'] = float(m.group(1).replace(',', ''))
            out['rate_per'] = 'day'
    m = re.search(r'(\d{1,3}(?:\.\d+)?)\s*%\s*(?:labor )?burden', t) or re.search(r'burden(?: of)? (\d{1,3}(?:\.\d+)?)\s*%', t)
    if m and not re.search(r'\b(loaded|burdened|all[- ]in|fully loaded)\b', t):
        out['burden_pct'] = float(m.group(1))
    # output: N <unit> a day / an hour
    m = re.search(_NUM + r'\s*' + _UNIT + r'\b(?: of [a-z /-]{1,30}?)?\s*(?:an|a|per|/|each|in a|in an|every)\s*(day|shift|hour|hr)\b', t) or \
        re.search(_NUM + r'\s*' + _UNIT + r'\b(?: of [a-z /-]{1,30}?)?\s*(?:in|over) (?:an? )?(\d{1,2})?\s*(day|hour)', t)
    counted = None
    if not m:
        # "6 water closets a day", "12 VAV boxes per week": things counted each
        counted = re.search(_NUM + r'\s+([a-z][a-z /-]{1,30}?)\s+(?:an|a|per|/|each|in a|in an|every)\s*(day|shift|hour|hr|week|wk)\b', t)
    if counted and not re.search(r'\b(?:people|men|guys|man|person|hours?|hrs?)\b', counted.group(2)):
        qty = _n(counted.group(1))
        out['unit'] = 'ea'
        period = counted.group(3)
        if period in ('week', 'wk'):
            out['math'].append(f'{_fmt(qty)} {counted.group(2).strip()} a week / 5 days = {_fmt(qty / 5)} a day')
            qty /= 5
        elif period in ('hour', 'hr'):
            out['math'].append(f'{_fmt(qty)} an hour x {_fmt(out["hours_per_day"])} hours = {_fmt(qty * out["hours_per_day"])} a day')
            qty *= out['hours_per_day']
        out['units_per_day'] = qty
    if m:
        qty = _n(m.group(1))
        out['unit'] = _unit(m.group(2))
        period = m.groups()[-1]
        if period in ('hour', 'hr'):
            qty *= out['hours_per_day']
            out['math'].append(f'{_fmt(_n(m.group(1)))} {out["unit"].upper()} an hour x {_fmt(out["hours_per_day"])} hours = '
                               f'{_fmt(qty)} {out["unit"].upper()} a day')
        out['units_per_day'] = qty
    if out['crew'] is None:
        out['missing'].append('how many people are on the crew')
    if out['rate'] is None:
        out['missing'].append('the hourly rate (for example "$85 an hour loaded")')
    if out['units_per_day'] is None:
        out['missing'].append('how much the crew installs in a day (for example "1,200 SF a day")')
    if out['missing']:
        return out
    crew, hours, rate = out['crew'], out['hours_per_day'], out['rate']
    if out['rate_per'] == 'day':
        out['math'].append(f'{fmt(rate)} a day / {_fmt(hours)} hours = {fmt(rate / hours)} an hour')
        rate = rate / hours
    if out['burden_pct']:
        loaded = rate * (1 + out['burden_pct'] / 100)
        out['math'].append(f'{fmt(rate)} + {_fmt(out["burden_pct"])}% burden = {fmt(loaded)} an hour')
        rate = loaded
    out['rate'] = round(rate, 4)
    units_day = out['units_per_day']
    if out['basis'] == 'person':
        out['math'].append(f'{_fmt(units_day)} {out["unit"].upper()} each x {_fmt(crew)} people = {_fmt(units_day * crew)} '
                           f'{out["unit"].upper()} a day for the crew')
        units_day *= crew
        out['units_per_day'] = units_day
    day_cost = crew * hours * rate
    out['math'].append(f'{_fmt(crew)} {"person" if crew == 1 else "people"} x {_fmt(hours)} hours x {fmt(rate)} = '
                       f'{fmt(day_cost)} a day')
    per = day_cost / units_day
    out['math'].append(f'{fmt(day_cost)} / {_fmt(units_day)} {out["unit"].upper()} = {fmt(per)} per {out["unit"].upper()}')
    out['per_unit'] = round(per, 4)
    out['hours_per_unit'] = round(crew * hours / units_day, 5)
    out['math'].append(f'{_fmt(crew * hours)} labor hours / {_fmt(units_day)} {out["unit"].upper()} = '
                       f'{out["hours_per_unit"]:.4f} hours per {out["unit"].upper()}')
    out['ok'] = True
    return out


def _fmt(value) -> str:
    v = float(value)
    return f'{v:,.0f}' if v == int(v) else f'{v:,.2f}'.rstrip('0').rstrip('.')
