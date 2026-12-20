"""Project information read off the plans themselves: the jobsite address, the architect, the building owner and the plan
date, from the cover sheet and the title blocks, with the sheet and the line each came from.

owner 2026-10-20: "people can input the project info if they want or they can have ai do it/ wouldnt the indexer do
this??". Before this the proposal's address / architect / owner / plan date came only from the paid AI parse
(pipeline._promote_project_meta), so a new user's proposal printed "—" in all four. The plan index keeps every page's
text; this reads it for free, keyed on the labels title blocks print ("ARCHITECT:", "OWNER:", "PROJECT ADDRESS", "DATE"),
and never guesses: a field with no labeled, well-formed value is left out. Values only ever fill EMPTY fields
(``fill``); anything a person typed wins.
"""
from __future__ import annotations

import copy
import logging
import re
from pathlib import Path

log = logging.getLogger("spline.title_block")

FIELDS = ("address", "architect", "building_owner", "plan_date")
PAGES_PER_FILE = 3          # the cover sheet and the first sheets carry the project block
MAX_FILES = 2
COLUMN_X = 0.03             # page fraction: a value under its label starts this close to the label's left edge
BELOW_GAP = 0.03            # ...and within this far below it
NAME_GAP = 0.06             # a firm's name may sit further under its heading ("ARCHITECTURAL/ INTERIORS:" over a logo row)
ROW_TOL = 0.006             # a value on the label's row is within this of the label's centre line

# A label is the whole line ("ARCHITECT", "OWNER:") or a label, a colon and its value ("ADDRESS: 539 ..."); a heading or a
# sentence that merely starts with the word ("ARCHITECTURAL", "OWNER'S SIGNAGE VENDOR.", "ARCHITECT BEFORE PROCEEDING.")
# is not one. `strong` labels name the project's own field; a bare ADDRESS may be the owner's or the architect's office.
_LABEL_TAIL = r"\s*(?:$|:\s*(?P<rest>.*)$)"
_LABELS = {
    # "ARCHITECTURAL/ INTERIORS:" heads the architect's block on many covers; "ARCHITECTURAL SITE PLAN" (no colon) does not
    "architect": (re.compile(r"^\s*(?:(?:ARCHITECT(?:\s+OF\s+RECORD)?|ARCHITECT\s*/\s*ENGINEER|PROJECT\s+ARCHITECT)" + _LABEL_TAIL
                             + r"|ARCHITECTURAL(?:\s*/\s*(?:INTERIORS?|SITE|PLANNING))*\s*:\s*(?P<rest2>.*)$)", re.I), True),
    "building_owner": (re.compile(r"^\s*(?:BUILDING\s+)?(?:OWNER|CLIENT|DEVELOPER)(?:\s*/\s*(?:OWNER|CLIENT|DEVELOPER))?"
                                  + _LABEL_TAIL, re.I), True),
    "address": (re.compile(r"^\s*(?:(?P<own>PROJECT|SITE|JOB|JOBSITE)\s+)?(?:ADDRESS|LOCATION)" + _LABEL_TAIL, re.I), None),
    "plan_date": (re.compile(r"^\s*(?:ISSUE[D]?\s+DATE|DATE\s+ISSUED|DRAWING\s+DATE|INITIAL\s+DRAWING\s+DATE|PLAN\s+DATE|DATE)"
                             + _LABEL_TAIL, re.I), True),
}
_ROLE_ONLY = re.compile(r"^(?:(?:STRUCTURAL|MECHANICAL|ELECTRICAL|PLUMBING|CIVIL|LANDSCAPE|MEP|M\.?E\.?P\.?|FIRE\s+PROTECTION|"
                        r"INTERIOR|GENERAL|CONSULTING|ENGINEER(?:ING|S)?|CONSULTANTS?|CONTRACTORS?|DESIGNERS?|ARCHITECTS?|"
                        r"OWNER|CLIENT|DEVELOPER|OF|RECORD|AND|&|/|,)\s*)+$", re.I)   # "OF RECORD": a wrapped label
_SENTENCE = re.compile(r"\b(?:SHALL|SHOULD|MUST|WILL|PRIOR|REFER|SEE|WITH|THE\s+CONTRACTOR|RESPONSIBLE|COORDINATE|PROVIDE)\b", re.I)
_STREET = re.compile(r"\b\d{1,6}\s+(?:[NSEW]\.?\s+)?[A-Z0-9][A-Z0-9 .'-]{0,40}?\s(?:ST|STREET|AVE|AVENUE|RD|ROAD|BLVD|BOULEVARD|DR|"
                     r"DRIVE|LN|LANE|WAY|PKWY|PARKWAY|HWY|HIGHWAY|CT|COURT|PL|PLACE|PIKE|TRL|TRAIL|CIR|CIRCLE|TER|TERRACE|"
                     r"SQ|SQUARE|ROUTE|RTE|LOOP|ROW|RUN|XING|CROSSING)\b\.?(?:\s*,?\s*(?:SUITE|STE|UNIT|#)\s*[A-Z0-9-]+)?", re.I)
_STATE_NAMES = (r"ALABAMA|ALASKA|ARIZONA|ARKANSAS|CALIFORNIA|COLORADO|CONNECTICUT|DELAWARE|FLORIDA|GEORGIA|HAWAII|IDAHO|"
                r"ILLINOIS|INDIANA|IOWA|KANSAS|KENTUCKY|LOUISIANA|MAINE|MARYLAND|MASSACHUSETTS|MICHIGAN|MINNESOTA|"
                r"MISSISSIPPI|MISSOURI|MONTANA|NEBRASKA|NEVADA|NEW\s+HAMPSHIRE|NEW\s+JERSEY|NEW\s+MEXICO|NEW\s+YORK|"
                r"NORTH\s+CAROLINA|NORTH\s+DAKOTA|OHIO|OKLAHOMA|OREGON|PENNSYLVANIA|RHODE\s+ISLAND|SOUTH\s+CAROLINA|"
                r"SOUTH\s+DAKOTA|TENNESSEE|TEXAS|UTAH|VERMONT|VIRGINIA|WASHINGTON|WEST\s+VIRGINIA|WISCONSIN|WYOMING")
# "SPRINGFIELD, IL 62701", and the state spelled out the way many covers print it ("Fort Wayne, Indiana 46802")
_CITY = re.compile(r"\b[A-Z][A-Za-z .'-]{1,30},?\s+(?:A[LKZR]|C[AOT]|D[EC]|FL|GA|HI|I[ADLN]|K[SY]|LA|M[ADEINOST]|N[CDEHJMVY]|"
                   r"O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[AT]|W[AIVY]|" + _STATE_NAMES + r")\b\.?\s*(?:\d{5}(?:-\d{4})?)?", re.I)
# a phone or fax line ("P: 317.555.0100", "O 859.555.0123", "(502) 555-0100"): an office's contact, never a name
_PHONE = re.compile(r"(?:^|\s|:)\(?\d{3}\)?[\s.-]\d{3}[.-]\d{4}\b")
# the issued set a cover's date belongs to ("PERMIT SET", "BIDDING & PERMITTING", "ISSUED FOR CONSTRUCTION")
_SET_NAME = re.compile(r"\b(?:PERMIT(?:TING)?|BID(?:DING)?|CONSTRUCTION\s+DOCUMENTS?|ISSUED\s+FOR|ISSUE|PROJECT\s+STATUS|"
                       r"CONSTRUCTION\s+SET|PRICING\s+SET|CD\s+SET|100%\s+CD)\b", re.I)
_DATE = re.compile(r"\b(?:\d{1,2}[/.-]\d{1,2}[/.-](?:\d{4}|\d{2})|(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|SEPT|OCT|NOV|DEC)[A-Z]*\.?"
                   r"\s+\d{1,2},?\s+\d{4}|\d{4}-\d{2}-\d{2}|(?:JANUARY|FEBRUARY|MARCH|APRIL|MAY|JUNE|JULY|AUGUST|SEPTEMBER|"
                   r"OCTOBER|NOVEMBER|DECEMBER)\s+\d{4})\b", re.I)
_NAME_WORDS = re.compile(r"\b(?:ARCHITECT|ARCHITECTS|ARCHITECTURE|DESIGN|STUDIO|GROUP|ASSOCIATES|PARTNERS|INC|LLC|LLP|PC|PLLC|"
                         r"CORP|COMPANY|CO\b|DEVELOPMENT|PROPERTIES|HOLDINGS|BANK|TRUST)\b", re.I)


def _lines(source_dir: Path, sheet_id: str) -> list[dict]:
    import sheet_image
    try:
        return [l for l in sheet_image.extract_sheet_text(source_dir, sheet_id).get("lines") or []
                if len(l.get("bbox") or []) == 4 and str(l.get("text") or "").strip()]
    except Exception:  # noqa: BLE001 - an unreadable page answers nothing
        log.info("title block: %s unreadable", sheet_id, exc_info=True)
        return []


def _below(label: dict, lines: list[dict], n: int = 3, gap: float = BELOW_GAP) -> list[dict]:
    """The lines just under a label in its column, nearest first."""
    x0, y1 = label["bbox"][0], label["bbox"][3]
    out = [l for l in lines if l is not label and _flat(l) and abs(l["bbox"][0] - x0) <= COLUMN_X and 0 <= l["bbox"][1] - y1 <= gap]
    return sorted(out, key=lambda l: l["bbox"][1])[:n]


def _above(label: dict, lines: list[dict]) -> list[dict]:
    """The line just over a label in its column: a design-team list prints the firm, then its role ("ACME, INC." over
    "Architect"), then the address and phone."""
    x0, y0 = label["bbox"][0], label["bbox"][1]
    out = [l for l in lines if l is not label and _flat(l) and abs(l["bbox"][0] - x0) <= COLUMN_X and -ROW_TOL / 2 <= y0 - l["bbox"][3] <= ROW_TOL * 2]
    return sorted(out, key=lambda l: -l["bbox"][1])[:1]


def _beside(label: dict, lines: list[dict]) -> list[dict]:
    """The lines on the label's row, to its right, nearest first."""
    cy = (label["bbox"][1] + label["bbox"][3]) / 2
    out = [l for l in lines if l is not label and _flat(l) and abs((l["bbox"][1] + l["bbox"][3]) / 2 - cy) <= ROW_TOL
           and 0 <= l["bbox"][0] - label["bbox"][2] <= 0.12]
    return sorted(out, key=lambda l: l["bbox"][0])


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip(" :;,-")


def _name(text: str) -> str | None:
    """A firm or person name: short, not a sentence, not another label, not an address and not just a discipline."""
    t = _clean(text)
    if not (2 <= len(t) <= 70) or _SENTENCE.search(t) or any(p.match(t) for p, _strong in _LABELS.values()):
        return None
    if re.fullmatch(r"[\d\W]+", t) or _ROLE_ONLY.match(t) or _STREET.search(t) or _CITY.fullmatch(t) or _DATE.search(t):
        return None
    if str(text or "").rstrip().endswith(":"):
        return None     # another heading ("MEP&T ENGINEER:") beside this one
    if _PHONE.search(t) or _SHEET_NO.match(t.split(" ")[0]) or re.search(r"^(?:www\.|https?:)|@", t, re.I):
        return None     # "O 859.555.0123", "A-101 FLOOR PLAN", a web or mail address: what sits beside a firm, not the firm
    return t


def _address(texts: list[str]) -> str | None:
    """A street line and, when it is on the next line, its city/state/zip."""
    for i, text in enumerate(texts):
        m = _STREET.search(text)
        if not m:
            continue
        street = _clean(text[m.start():])
        if _CITY.search(street[len(m.group(0)):]):
            return street
        nxt = next((t for t in texts[i + 1:i + 3] if _CITY.search(t)), "")
        return f"{street}, {_clean(nxt)}" if nxt else street
    return None


def _value(field: str, rest: str, after: list[str]) -> str | None:
    if field == "plan_date":
        for text in [rest, *after]:
            m = _DATE.search(text or "")
            if m:
                return m.group(0)
        return None
    if field == "address":
        return _address([t for t in [rest, *after] if t])
    for text in [rest, *after]:
        v = _name(text) if text else None
        if v:
            return v
    return None


def read(source_dir: Path, sheets: list[str]) -> dict:
    """{field: {value, sheet, line, strong}} for the fields the given sheets state under a label; the first sheet that
    answers a field wins (the cover sheet comes first). ``strong``: the label names the project's own field (PROJECT
    ADDRESS, ARCHITECT, OWNER, DATE); a bare ADDRESS or an unlabeled cover address is a candidate only."""
    found: dict = {}
    for sheet in sheets:
        lines = _lines(source_dir, sheet)
        for field, (pat, strong) in _LABELS.items():
            if field in found and found[field]["strong"]:
                continue
            for label in lines:
                m = pat.match(str(label["text"]))
                if not m or _SENTENCE.search(label["text"]):
                    continue
                if field == "address" and not m.groupdict().get("own") and _contact_block(label, lines):
                    continue      # the ADDRESS of a contact block (owner, architect): an office, never the jobsite
                rest = _clean(m.groupdict().get("rest") or m.groupdict().get("rest2") or "")
                after = [l["text"] for l in _below(label, lines)] + [l["text"] for l in _beside(label, lines)]
                value = _value(field, rest, after)
                if not value and field in ("architect", "building_owner"):
                    # a firm a little further under its heading, or printed over its role line
                    value = _value(field, "", [l["text"] for l in _below(label, lines, 2, NAME_GAP)]
                                   + [l["text"] for l in _above(label, lines)])
                is_strong = bool(m.groupdict().get("own")) if strong is None else strong
                if value and (field not in found or is_strong):
                    found[field] = {"value": value, "sheet": sheet, "line": _clean(label["text"])[:80], "strong": is_strong}
                    if is_strong:
                        break
        if sheet == sheets[0] and not (found.get("address") or {}).get("strong"):
            # The project block of a title block prints the jobsite with no label; every office on the cover (the
            # architect's, the engineers', the owner's) prints a phone under its address. The one street address
            # with its city and no phone is the jobsite: a strong read. Several such addresses stay a candidate.
            sites = _site_addresses(lines)
            if len(sites) == 1:
                found["address"] = {"value": sites[0], "sheet": sheet, "line": "cover sheet project block", "strong": True}
            elif "address" not in found:
                # an office's address (a phone, an e-mail or a CONTACT label right by it) is never the jobsite
                texts = [l["text"] for l in sorted(lines, key=lambda l: (round(l["bbox"][0], 2), l["bbox"][1]))
                         if not (_STREET.search(str(l["text"])) and _office(l, lines))]
                value = sites[0] if sites else _address(texts)
                if value and _CITY.search(value):
                    found["address"] = {"value": value, "sheet": sheet, "line": "cover sheet", "strong": False}
        if not (found.get("plan_date") or {}).get("strong"):
            # no DATE label: the date printed with the set's name in the title block ("PERMIT SET" / "SEPTEMBER 18, 2026")
            dated = _set_date(lines)
            if dated:
                found["plan_date"] = {"value": dated[0], "sheet": sheet, "line": dated[1], "strong": True}
        if all(f in found and found[f]["strong"] for f in FIELDS):
            break
    return found


# a party's contact block prints these beside its ADDRESS: an office (the owner's, the architect's), not the jobsite
_CONTACT_LABEL = re.compile(r"^\s*(?:CONTACT|ATTN|EMAIL|E-MAIL|PHONE|TEL|FAX|CELL|MOBILE|WEB(?:SITE)?)\s*:?\s*$", re.I)


def _contact_block(label: dict, lines: list[dict]) -> bool:
    """A bare ADDRESS label in a contact block: a CONTACT / EMAIL / PHONE label in its column just under it, or a phone or
    e-mail among the lines beside and under it ("ADDRESS: 3765 S Higuera St ... CONTACT: ... P:(805) 543-1794")."""
    x0, y1 = label["bbox"][0], label["bbox"][3]
    near = [l for l in lines if l is not label and _flat(l) and 0 <= l["bbox"][1] - y1 <= 0.04
            and -0.02 <= l["bbox"][0] - x0 <= 0.12]
    return any(_CONTACT_LABEL.match(str(l["text"])) or _PHONE.search(str(l["text"])) or "@" in str(l["text"]) for l in near)


def _office(line: dict, lines: list[dict]) -> bool:
    """A street line printed with an office's contact details: a phone or e-mail under it in its column, or a CONTACT /
    PHONE label just left of the lines under it (the label column of a contact block)."""
    under = _column_after(line, lines, 0.05)
    if any(_PHONE.search(str(l["text"])) or "@" in str(l["text"]) for l in under):
        return True
    x0, y1 = line["bbox"][0], line["bbox"][3]
    return any(_CONTACT_LABEL.match(str(l["text"])) for l in lines
               if _flat(l) and 0 <= l["bbox"][1] - y1 <= 0.04 and 0 <= x0 - l["bbox"][2] <= 0.03)


def _flat(line: dict) -> bool:
    """Horizontal text. A title block's rotated lines come out one letter, or one reversed word run, at a time."""
    x0, y0, x1, y1 = line["bbox"]
    return (y1 - y0) <= max(x1 - x0, 0.02)


def _column_after(line: dict, lines: list[dict], depth: float = 0.045) -> list[dict]:
    """The lines under `line` in its column (left or right aligned) within `depth` of it, top down: an office's
    city, phone and web lines."""
    return sorted((l for l in lines if l is not line and _flat(l) and -0.002 <= l["bbox"][1] - line["bbox"][3] <= depth
                   and (abs(l["bbox"][0] - line["bbox"][0]) <= 0.05 or abs(l["bbox"][2] - line["bbox"][2]) <= 0.01)),
                  key=lambda l: l["bbox"][1])


def _dedupe_words(text: str) -> str:
    return re.sub(r"\b(\w+)(\s+\1\b)+", r"\1", text, flags=re.I)     # "SUITE SUITE 107" -> "SUITE 107"


def _site_addresses(lines: list[dict]) -> list[str]:
    """Street addresses on a sheet with their city and no phone under them (offices print one), and no label of their
    own (a labeled ADDRESS is read by its label). Distinct, in reading order."""
    out: list[str] = []
    for line in lines:
        text = str(line.get("text") or "")
        m = _STREET.search(text) if _flat(line) else None
        if not m or any(p.match(text) for p, _strong in _LABELS.values()) or ":" in text[:m.start()]:
            continue
        under = _column_after(line, lines)
        if _PHONE.search(text) or any(_PHONE.search(str(l["text"])) for l in under):
            continue
        street = _clean(text[m.start():])
        if _CITY.search(street[len(m.group(0)):]):
            value = street
        else:
            city = next((str(l["text"]) for l in under[:2] if _CITY.search(str(l["text"])) and not _STREET.search(str(l["text"]))), "")
            if not city:
                continue
            value = f"{street}, {_clean(city)}"
        value = _dedupe_words(value)
        if value.upper() not in {v.upper() for v in out}:
            out.append(value)
    return out


def _set_date(lines: list[dict]) -> tuple[str, str] | None:
    """(date, the set's name) when one full date is printed beside the issued set's name in the title block."""
    hits = []
    for line in lines:
        text = str(line.get("text") or "")
        m = _DATE.search(text)
        if not m or _SENTENCE.search(text) or len(text) > 40:
            continue
        for other in lines:
            name = str(other.get("text") or "")
            if other is line or len(name) > 40 or not _SET_NAME.search(name):
                continue
            near_y = abs(other["bbox"][1] - line["bbox"][1]) <= 0.04
            near_x = other["bbox"][0] <= line["bbox"][2] + 0.02 and line["bbox"][0] <= other["bbox"][2] + 0.02
            if near_y and near_x:
                hits.append((m.group(0), _clean(name)[:80]))
                break
    return hits[0] if len({h[0].upper() for h in hits}) == 1 else None


def project_sheets(project_dir: Path) -> list[str]:
    """The sheets to read: the first pages of the first source files (the cover sheet first)."""
    import pdfdoc
    import json
    # drawings first: a specification book or a reference document sorted ahead of the set has no title block, and its
    # first pages took the reads the cover sheet needed (live 2026-11-05: "Fill from the plans" filled nothing)
    try:
        rows = json.loads((project_dir / "project.json").read_text()).get("source_files") or []
    except (OSError, ValueError, AttributeError):
        rows = []
    not_drawing = {str(r.get("name")) for r in rows if isinstance(r, dict) and (
        r.get("document_role") in ("specification", "reference") or r.get("role") in ("specification", "reference")
        or r.get("document_type") in ("specification", "reference") or r.get("kind") == "attachment")}
    # the bid set, not its addenda: files an addendum record delivered go last, and the rest in upload order (the set
    # first came in first), so "Date of Plans", the architect and the owner are the bid set's (audit B35: sorted by
    # name, addendum_01.pdf was read before clinic_bid_set.pdf and the proposal printed the addendum's date)
    addenda_files = _addendum_files(project_dir)
    order = {str(r.get("name")): i for i, r in enumerate(rows) if isinstance(r, dict)}
    pdfs = sorted((project_dir / "source").glob("*.pdf"),
                  key=lambda p: (p.name in not_drawing, p.name in addenda_files, order.get(p.name, len(order)), p.name))
    out = []
    for pdf in pdfs[:MAX_FILES]:
        try:
            with pdfdoc.open_pdf(pdf) as doc:
                n = doc.page_count
        except Exception:  # noqa: BLE001 - a broken file reads nothing
            continue
        out += [f"{pdf.name}#{i}" for i in range(1, min(n, PAGES_PER_FILE) + 1)]
    return out


def _addendum_files(project_dir: Path) -> set[str]:
    """The file names an addendum / ASI / revision record delivered (project.json addendum_records)."""
    import json
    try:
        rec = json.loads((Path(project_dir) / "project.json").read_text())
    except (OSError, ValueError):
        return set()
    return {str(f) for a in rec.get("addendum_records") or [] if isinstance(a, dict) for f in a.get("files") or []}


def for_project(project_dir: Path) -> dict:
    return read(project_dir / "source", project_sheets(project_dir))


_FROM_PLANS: dict = {}


def plans_key(project_dir: Path) -> str:
    """The source files' signature plans_info.json is kept under (the Plan Indexer's plans_info is stored with it)."""
    import hashlib
    import json
    stamp = sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in (Path(project_dir) / "source").glob("*.pdf"))
    # recording an addendum changes which files are the set's (project_sheets): the read is kept per that too
    return hashlib.sha256(json.dumps([stamp, sorted(_addendum_files(project_dir))]).encode()).hexdigest()[:24]


def from_plans(project_dir: Path) -> dict:
    """for_project's fields and the directory, kept per source files in memory and under the project's index folder: a
    read opens the PDFs, and a long drawing read elsewhere holds the PDF lock (Office Building, 2026-10-27: "who is the
    architect?" waited 100 s on an electrical read, then 2 x 30 s in a fresh server)."""
    import json
    source = project_dir / "source"
    key = plans_key(project_dir)
    if key not in _FROM_PLANS:
        kept = project_dir / "index" / "plans_info.json"
        got = None
        try:
            saved = json.loads(kept.read_text())
            got = saved["data"] if saved.get("key") == key else None
        except (OSError, ValueError, KeyError, TypeError):
            got = None
        if got is None:
            sheets = project_sheets(project_dir)
            got = {"found": read(source, sheets), **directory(source, sheets)}
            try:
                kept.parent.mkdir(parents=True, exist_ok=True)
                tmp = kept.with_suffix(".tmp")
                tmp.write_text(json.dumps({"key": key, "data": got}))
                tmp.replace(kept)
            except OSError:
                pass        # read-only workspace: memory still serves this process
        if len(_FROM_PLANS) > 200:
            _FROM_PLANS.clear()
        _FROM_PLANS[key] = got
    out = copy.deepcopy(_FROM_PLANS[key])
    out["offices"] = office_addresses(out)
    _drop_offices(out.get("found") or {}, out["offices"])
    return out


def _street_key(text) -> str:
    """A street address's comparable key without its suite ("3765 S Higuera St, Suite 102" -> "3765SHIGUERAST")."""
    m = _STREET.search(str(text or ""))
    if not m:
        return ""
    street = re.sub(r"\s*,?\s*(?:SUITE|STE|UNIT|#)\s*[A-Z0-9-]+$", "", m.group(0), flags=re.I)
    return re.sub(r"[^A-Z0-9]", "", street.upper())


def office_addresses(info: dict) -> list[str]:
    """The street addresses the cover's design-team directory prints under a role (the architect's, an engineer's, the
    owner's): an office, never the jobsite (tester 2026-12-15: the proposal's jobsite read "3765 S Higuera St, Suite
    102", the architect's office in the title block). Street keys (_street_key)."""
    out: list[str] = []
    for block in (info or {}).get("directory") or []:
        for text in block.get("lines") or []:
            own = _LABELS["address"][0].match(str(text))
            if own and own.group("own"):
                continue        # "PROJECT ADDRESS: …" stacked under a heading is the project's own, not the firm's
            k = _street_key(text)
            if k and k not in out:
                out.append(k)
    return out


def is_office(address, offices) -> bool:
    """`address` is one of the directory's office addresses (office_addresses)."""
    k = _street_key(address)
    return bool(k) and k in set(offices or [])


def _drop_offices(found: dict, offices: list[str]) -> None:
    """An address read that is an office's is no jobsite: never printed, filled or offered."""
    if is_office((found.get("address") or {}).get("value"), offices):
        found.pop("address", None)


def fill(project_id: str) -> dict:
    """Copy what the plans state under the project's own labels into its EMPTY address / architect / owner / plan date
    fields; a typed value always wins, and a weak read (a bare ADDRESS, an unlabeled cover address) is only returned as a
    candidate for the person or the assistant to confirm. Returns {found, filled: [fields written], current}."""
    import store
    rec = store.get_project(project_id) or {}
    project_dir = store.PROJECTS_DIR / project_id
    found = for_project(project_dir)
    try:
        sheets = project_sheets(project_dir)
        info = directory(project_dir / "source", sheets)
        _from_directory(found, info)
        _drop_offices(found, office_addresses(info))
    except Exception:   # noqa: BLE001 - the labeled reads still answer
        log.warning("project directory read failed for %s", project_id, exc_info=True)
    patch = {f: v["value"] for f, v in found.items() if v["strong"] and not str(rec.get(f) or "").strip()}
    if patch:
        store.update_project(project_id, **patch, project_info_source={f: {k: found[f][k] for k in ("sheet", "line")}
                                                                       for f in patch})
        rec = store.get_project(project_id) or rec
    # what the plans state without a clear label, for the person to take with one click (the Bid tab's "Use what the
    # plans say"); before, the button's toast read `candidates` the route never returned and said "nothing to fill"
    candidates = {f: v for f, v in found.items() if f not in patch and not v["strong"] and not str(rec.get(f) or "").strip()}
    return {"found": found, "filled": sorted(patch), "candidates": candidates,
            "current": {f: rec.get(f) or "" for f in FIELDS}}


_DIRECTORY_FIELDS = {"architect": re.compile(r"^ARCHITECT(?:\s+OF\s+RECORD)?$"),
                     "building_owner": re.compile(r"^(?:BUILDING\s+)?(?:OWNER|CLIENT|DEVELOPER)$")}
_DATA_ADDRESS = re.compile(r"^(?:(?P<own>PROJECT|SITE|JOB|JOBSITE|BUILDING)\s+)?(?:ADDRESS|LOCATION)$", re.I)


def _from_directory(found: dict, info: dict) -> None:
    """Fields a cover states in its project directory rather than under a title-block label: the firm under the
    ARCHITECT / OWNER heading (strong: the heading names the role) and a PROJECT ADDRESS: data line. Only where the
    labeled read found nothing strong."""
    for field, role in _DIRECTORY_FIELDS.items():
        if field in found and found[field]["strong"]:
            continue
        block = next((r for r in info.get("directory") or [] if role.match(r["role"])), None)
        value = next((v for v in (_name(t) for t in (block or {}).get("lines") or []) if v), None) if block else None
        if value:
            found[field] = {"value": value, "sheet": block["sheet"], "line": block["role"], "strong": True}
    if not (found.get("address") or {}).get("strong"):
        for row in info.get("project_data") or []:
            m = _DATA_ADDRESS.match(row["label"])
            value = _address([row["value"]]) if m else None
            if value:
                found["address"] = {"value": value, "sheet": row["sheet"], "line": row["label"],
                                    "strong": bool(m.group("own"))}
                if m.group("own"):
                    break


# The cover's project directory: a role heading ("STRUCTURAL", "CIVIL ENGINEER", "ARCHITECT____") over the firm, address,
# person and contact stacked under it. Read whole so "who is the structural engineer" is one call (held-out benchmark
# 2026-10-26: the model read the cover's flattened text, took the civil engineer listed before STRUCTURAL for the
# structural engineer, and spent 8 tool calls getting there).
_ROLE_HEAD = re.compile(
    r"^\s*(?P<role>ARCHITECT(?:\s+OF\s+RECORD)?|LANDSCAPE\s+ARCHITECT|INTERIOR\s+DESIGN(?:ER)?|CLIENT|(?:BUILDING\s+)?OWNER|"
    r"DEVELOPER|(?:GENERAL\s+)?CONTRACTOR|CONSTRUCTION\s+MANAGER|SURVEYOR|GEOTECHNICAL(?:\s+ENGINEER)?|"
    r"(?:CIVIL|STRUCTURAL|MECHANICAL|ELECTRICAL|PLUMBING|LIGHTING|LANDSCAPE|FIRE\s+PROTECTION|MEP|M\.?E\.?P\.?|"
    r"TECHNOLOGY|SECURITY|ACOUSTICAL|FOOD\s*SERVICE|ENERGY|COMMISSIONING)(?:\s+(?:ENGINEER(?:ING|S)?|DESIGN(?:ER)?|"
    r"CONSULTANT))?)[\s_:.-]*$", re.I)
_DATA_LINE = re.compile(r"^\s*(?P<label>[A-Z][A-Z0-9 /&().#-]{2,40}?)\s*:\s*(?P<value>\S.{0,120})$")
DIRECTORY_LINES = 6
_SHEET_NO = re.compile(r"^[A-Z]{1,3}-?\d{1,3}(?:\.\d{1,3})?[A-Z]?$")
DIRECTORY_GAP = 0.02


def _block_under(head: dict, lines: list[dict]) -> list[str]:
    """The lines stacked under a heading in its column, each within DIRECTORY_GAP of the one above, up to the next heading."""
    out, last = [], head
    for _ in range(DIRECTORY_LINES):
        nxt = sorted((l for l in lines if l is not last and abs(l["bbox"][0] - head["bbox"][0]) <= COLUMN_X
                      and 0 <= l["bbox"][1] - last["bbox"][3] <= DIRECTORY_GAP), key=lambda l: l["bbox"][1])
        if not nxt or _ROLE_HEAD.match(str(nxt[0]["text"])):
            break
        last = nxt[0]
        out.append(_clean(last["text"]))
    return out


def directory(source_dir: Path, sheets: list[str]) -> dict:
    """{"directory": [{role, lines, sheet}], "project_data": [{label, value, sheet}]} from the first sheets that print them."""
    roles, data = [], []
    for sheet in sheets:
        lines = _lines(source_dir, sheet)
        if not roles:
            for l in lines:
                m = _ROLE_HEAD.match(str(l["text"]))
                if m:
                    block = _block_under(l, lines)
                    role = _clean(re.sub(r"_+", " ", m.group("role"))).upper()
                    # a sheet index's discipline heading lists sheet numbers, not a firm
                    if block and sum(bool(_SHEET_NO.match(t)) for t in block) * 2 < len(block) \
                            and role not in {r["role"] for r in roles}:
                        roles.append({"role": role, "lines": block,
                                      "sheet": sheet})
        if not data:
            for l in lines:
                m = _DATA_LINE.match(_clean(l["text"]))
                if m and not _SENTENCE.search(l["text"]) and (_clean(m.group("label")), _clean(m.group("value"))) not in {
                        (d["label"], d["value"]) for d in data}:
                    data.append({"label": _clean(m.group("label")), "value": _clean(m.group("value")), "sheet": sheet})
            data = data[:40]
        if roles and data:
            break
    return {"directory": roles[:30], "project_data": data}
