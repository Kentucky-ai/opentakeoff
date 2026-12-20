"""Safe merge-field rendering for the Company Library's document templates.

A template is a small markdown subset with ``{{merge_fields}}``:

    # Heading / ## Heading / ### Heading      - bullet / 1. numbered      ---  (rule)
    **bold**  *italic*                           blank line = new paragraph
    {{project_name}}  {{n:03}} (zero-padded)    {{#field}} … {{/field}}  shown only when field has a value
                                                {{^field}} … {{/field}}  shown only when it is empty

Fields are either SCALARS (text the renderer escapes) or BLOCKS (tables, lists, the
signature block) — markup this module builds itself from escaped data. A block field on
a line of its own renders as a block; anywhere else it renders as its plain-text form.

No code from a template ever runs: there is no expression language, no attribute
access, no includes, no loops beyond the fixed sections above. Every character of user
text — the template and every value — passes through ``html.escape`` before it lands in
the HTML. ``mode="text"`` renders the same template as plain text (RFI emails).
"""
from __future__ import annotations

import html as _html
import re
from dataclasses import dataclass

# ── field catalogs ────────────────────────────────────────────────────────────
# What the editor offers, and what a save is validated against (an unknown field is
# almost always a typo, and a typo would print as a silent blank on a client document).

_COMPANY = {
    "company_name": "Your company name (Company standards)",
    "company_address": "Company address",
    "company_phone": "Company phone",
    "company_email": "Company email",
    "company_license": "Contractor license number(s)",
    "estimator_name": "The estimator sending it (else the company representative)",
    "letterhead": "BLOCK · logo + company + document title",
    "signature": "BLOCK · signature lines",
}
_PROJECT = {
    "project_name": "Project name",
    "project_address": "Jobsite address",
    "project_owner": "Building owner",
    "architect": "Architect",
    "plan_date": "Date of plans",
    "client_name": "GC / client",
    "client_attn": "Client contact (Attn)",
    "client_address": "Client address",
    "client_phone": "Client phone",
    "client_email": "Client email",
    "bid_due_date": "Bid due date",
    "year": "This year",
}
PROPOSAL_FIELDS = {
    **_COMPANY, **_PROJECT,
    "doc_title": "The template's document title",
    "bid_date": "Date the proposal is issued",
    "expiration_date": "Proposal expiration date",
    "valid_days": "Days the proposal is valid",
    "base_bid": "Base bid amount ($)",
    "scope_line": "Scope summary (condition types)",
    "trade_label": "The project's trades (Division 9 flooring on a flooring job)",
    "prepared_by": "Estimator, company",
    "client_block": "BLOCK · To / From address blocks",
    "project_info": "BLOCK · project information table",
    "cost_breakdown": "BLOCK · labor / materials / tax / markups → bid amount",
    "alternates_table": "BLOCK · bid alternates (add / deduct)",
    "inclusions": "BLOCK · inclusions list",
    "scope_by_tag": "BLOCK · each finish by tag: manufacturer/product and the rooms it goes in",
    "exclusions_only": "BLOCK · exclusions, without the clarifications",
    "inclusions_extra": "BLOCK · inclusions the scope by tag does not already state",
    "clarifications": "BLOCK · clarifications (answered questions) and RFI assumptions",
    "exclusions": "BLOCK · exclusions list",
    "qualifications": "BLOCK · assumptions carried from open RFIs",
    "warranty": "Warranty text",
    "terms": "Terms and conditions (Settings → Company)",
    "addenda": "BLOCK · addenda acknowledged",
    "materials_table": "BLOCK · materials & quantities per condition",
    "itemized_table": "BLOCK · itemized lines by cost category: labor, materials, equipment, subcontracts, other (sell)",
    "labor_table": "BLOCK · itemized labor (sell)",
    "material_table": "BLOCK · itemized materials, then equipment, subcontracts and other (sell)",
    "proposal_total": "BLOCK · proposal total summary",
    "bid_amount_table": "BLOCK · the bid amount alone (lump-sum proposals)",
    "general_notes": "BLOCK · internal review notes — printed only on an Internal draft, never on the client proposal",
    "labor_only_note": "Labor-only statement (when the bid is install-only)",
    "draft_banner": "BLOCK · INTERNAL DRAFT banner — only on an Internal draft (open readiness items)",
    "page_break": "BLOCK · start a new page",
}
RFI_FIELDS = {
    **_COMPANY, **_PROJECT,
    "rfi_number": "The RFI number (from the numbering format)",
    "n": "The RFI's sequence number (use {{n:03}} for 001)",
    "rfi_title": "The question",
    "rfi_detail": "Detail / why it matters",
    "proposed_solution": "Proposed solution / basis carried absent an answer",
    "references": "Drawing / spec references",
    "priority": "Priority",
    "date": "Today's date",
    "rfi_header": "BLOCK · RFI header table (project, to, date, reference)",
    "distribution": "BLOCK · distribution list",
    "page_break": "BLOCK · start a new page",
}
RFI_NUMBER_FIELDS = {"n": "", "project_number": "", "year": ""}
CATALOGS = {"proposal": PROPOSAL_FIELDS, "rfi": RFI_FIELDS, "rfi_number": RFI_NUMBER_FIELDS}

_FIELD = re.compile(r"\{\{\s*([a-z_][a-z0-9_]*)\s*(?::\s*(0?\d{1,2}))?\s*\}\}")
_SECTION = re.compile(r"\{\{\s*([#^])\s*([a-z_][a-z0-9_]*)\s*\}\}(.*?)\{\{\s*/\s*\2\s*\}\}", re.S)
_ANY_TAG = re.compile(r"\{\{\s*[#^/]?\s*([a-z_][a-z0-9_]*)")


@dataclass
class Block:
    """Pre-built markup for a block field, plus its plain-text form."""
    html: str
    text: str

    def __bool__(self) -> bool:
        return bool(self.html.strip() or self.text.strip())


def unknown_fields(body: str, kind: str) -> list[str]:
    known = CATALOGS.get(kind, {})
    return list(dict.fromkeys(m.group(1) for m in _ANY_TAG.finditer(body or "") if m.group(1) not in known))


def e(s) -> str:
    return _html.escape(str(s if s is not None else ""), quote=True)


def _truthy(v) -> bool:
    if isinstance(v, Block):
        return bool(v)
    if isinstance(v, (list, tuple)):
        return bool(v)
    if isinstance(v, (int, float)):
        return v != 0
    return bool(str(v or "").strip())


def _sections(body: str, fields: dict) -> str:
    """{{#x}}…{{/x}} / {{^x}}…{{/x}} — innermost-first, a bounded number of passes so a
    pathological template cannot loop."""
    for _ in range(25):
        changed = False

        def sub(m):
            nonlocal changed
            changed = True
            on = _truthy(fields.get(m.group(2)))
            keep = on if m.group(1) == "#" else not on
            return m.group(3) if keep else ""
        body = _SECTION.sub(sub, body)
        if not changed:
            break
    return body


def _scalar(v, fmt: str | None) -> str:
    if isinstance(v, Block):
        return v.text
    if fmt and fmt.startswith("0"):
        try:
            return f"{int(float(v)):0{int(fmt)}d}"
        except (TypeError, ValueError):
            return str(v if v is not None else "")
    if isinstance(v, float):
        return f"{v:g}"
    return str(v if v is not None else "")


# Private-use code points mark where a field goes while the surrounding text is escaped
# and formatted — they can't come from html.escape, and are stripped from user text first.
_PH_OPEN, _PH_CLOSE = "", ""
_PH = re.compile(_PH_OPEN + r"(\d+)" + _PH_CLOSE)


def _inline(line: str, fields: dict, missing: set, mode: str) -> str:
    vals: list[str] = []

    def hold(m):
        name, fmt = m.group(1), m.group(2)
        if name not in fields:
            missing.add(name)
        vals.append(_scalar(fields.get(name, ""), fmt))
        return f"{_PH_OPEN}{len(vals) - 1}{_PH_CLOSE}"

    line = line.replace(_PH_OPEN, "").replace(_PH_CLOSE, "")
    line = _FIELD.sub(hold, line)
    if mode == "text":
        line = re.sub(r"\*\*(.+?)\*\*", r"\1", line)
        line = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", line)
        return _PH.sub(lambda m: vals[int(m.group(1))], line)
    out = e(line)
    out = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", out)
    out = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", out)
    return _PH.sub(lambda m: e(vals[int(m.group(1))]).replace("\n", "<br>"), out)


_BLOCK_LINE = re.compile(r"^\s*\{\{\s*([a-z_][a-z0-9_]*)\s*\}\}\s*$")


def render(body: str, fields: dict, mode: str = "html") -> tuple[str, list[str]]:
    """Render ``body`` with ``fields``. Returns (output, fields the template used that
    had no value supplied)."""
    missing: set = set()
    body = _sections(str(body or "").replace("\r\n", "\n"), fields)
    out: list[str] = []
    para: list[str] = []
    lst: list[str] = []
    lst_kind = ""

    def flush_para():
        if para:
            if mode == "text":
                out.append("\n".join(para))
            else:
                out.append("<p>" + "<br>".join(para) + "</p>")
            para.clear()

    def flush_list():
        nonlocal lst_kind
        if lst:
            if mode == "text":
                out.append("\n".join(lst))
            else:
                out.append(f"<{lst_kind}>" + "".join(f"<li>{x}</li>" for x in lst) + f"</{lst_kind}>")
            lst.clear()
        lst_kind = ""

    for raw in body.split("\n"):
        line = raw.rstrip()
        if not line.strip():
            flush_para()
            flush_list()
            continue
        bm = _BLOCK_LINE.match(line)
        if bm and isinstance(fields.get(bm.group(1)), Block):
            flush_para()
            flush_list()
            blk = fields[bm.group(1)]
            if blk:
                out.append(blk.text if mode == "text" else f'<div class="blk blk-{bm.group(1)}">{blk.html}</div>')
            continue
        hm = re.match(r"^(#{1,3})\s+(.*)$", line)
        if hm:
            flush_para()
            flush_list()
            level = len(hm.group(1))
            txt = _inline(hm.group(2), fields, missing, mode)
            out.append(txt if mode == "text" else f"<h{level}>{txt}</h{level}>")
            continue
        if re.match(r"^\s*(-{3,}|\*{3,})\s*$", line):
            flush_para()
            flush_list()
            out.append("—" * 24 if mode == "text" else "<hr>")
            continue
        um = re.match(r"^\s*[-*]\s+(.*)$", line)
        om = re.match(r"^\s*(\d{1,3})[.)]\s+(.*)$", line)
        if um or om:
            flush_para()
            kind = "ul" if um else "ol"
            if lst_kind and lst_kind != kind:
                flush_list()
            lst_kind = kind
            txt = _inline((um or om).group(1 if um else 2), fields, missing, mode)
            if mode == "text":
                txt = ("- " if um else f"{om.group(1)}. ") + txt
            lst.append(txt)
            continue
        flush_list()
        para.append(_inline(line.strip(), fields, missing, mode))
    flush_para()
    flush_list()
    joiner = "\n\n" if mode == "text" else "\n"
    text = joiner.join(x for x in out if x != "")
    if mode == "text":
        text = re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"
    return text, sorted(missing)


# ── shared block builders ─────────────────────────────────────────────────────

def list_block(items) -> Block:
    items = [str(x).strip() for x in (items or []) if x is not None and str(x).strip().strip("-–—• ")]
    if not items:
        return Block("", "")
    return Block("<ul>" + "".join(f"<li>{e(x)}</li>" for x in items) + "</ul>",
                 "\n".join(f"- {x}" for x in items))


def kv_block(rows) -> Block:
    rows = [(k, v) for k, v in rows]
    body = "".join(f'<tr><td class="k">{e(k)}</td><td>{e(v) or "—"}</td></tr>' for k, v in rows)
    return Block(f'<table class="kv">{body}</table>',
                 "\n".join(f"{k}: {v}" for k, v in rows if str(v or "").strip()))


def letterhead_block(company: dict, logo_uri: str, kind: str, lines: list[str]) -> Block:
    """The page header: logo + company identity left, the document's kind and dates right."""
    contact = " · ".join(x for x in (company.get("phone"), company.get("email")) if x)
    logo = f'<img class="lh-logo" src="{e(logo_uri)}" alt="">' if logo_uri else ""
    left = (f'<div class="lh-co">{logo}<div><div class="brand">{e(company.get("name"))}</div>'
            + (f'<div class="lh-sub">{e(company.get("address"))}</div>' if company.get("address") else "")
            + (f'<div class="lh-sub">{e(contact)}</div>' if contact else "")
            + (f'<div class="lh-sub">License {e(company.get("license"))}</div>' if company.get("license") else "") + "</div></div>")
    right = (f'<div class="doc"><div class="kind">{e(kind.upper())}</div>'
             + "".join(f"<div>{e(x)}</div>" for x in lines if x) + "</div>")
    text = "\n".join(x for x in (company.get("name"), company.get("address"), contact,
                                 f'License {company["license"]}' if company.get("license") else "") if x)
    return Block(f'<header class="lh">{left}{right}</header>', text)


def signature_block(left_caption: str, right_caption: str | None) -> Block:
    right = (f'<div><div class="line"></div><div class="cap">{e(right_caption)}</div></div>'
             if right_caption else "")
    return Block(f'<div class="sig"><div><div class="line"></div><div class="cap">{e(left_caption)}</div></div>{right}</div>',
                 left_caption.replace(" · Date", ""))


PAGE_BREAK = Block('<div class="pagebreak"></div>', "")

DOC_CSS = """
@page { size: letter; margin: .75in; }
body { font: 10.5pt/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
       color: #111; margin: 0; overflow-wrap: anywhere; word-break: break-word; }
header.lh { border-bottom: 2px solid #1a1a1a; padding-bottom: 10px; margin-bottom: 16px;
            display: flex; justify-content: space-between; align-items: flex-end; gap: 16px; }
header.lh .lh-co { display: flex; align-items: center; gap: 12px; }
header.lh .lh-logo { max-height: 56px; max-width: 200px; object-fit: contain; }
header.lh .brand { font-weight: 700; letter-spacing: .04em; font-size: 14pt; }
header.lh .lh-sub { font-size: 8.5pt; color: #555; }
header.lh .doc { text-align: right; font-size: 9pt; color: #444; }
header.lh .doc .kind { font-weight: 700; font-size: 11pt; color: #1a1a1a; letter-spacing: .04em; }
h1 { font-size: 15pt; margin: 0 0 10px 0; }
h2 { font-size: 11pt; margin: 18px 0 6px 0; padding-bottom: 3px; border-bottom: 1px solid #ccc;
     text-transform: uppercase; letter-spacing: .05em; }
h3 { font-size: 10.5pt; margin: 12px 0 4px 0; }
p { margin: 6px 0; font-size: 9.5pt; }
hr { border: none; border-top: 1px solid #ddd; margin: 22px 0 8px; }
table { width: 100%; border-collapse: collapse; font-size: 9.5pt; }
th, td { border-bottom: 1px solid #e3e3e3; padding: 5px 8px; text-align: left; vertical-align: top; }
th { background: #f3f3f1; font-weight: 600; text-transform: uppercase; font-size: 8pt; letter-spacing: .04em; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.cols { display: flex; gap: 24px; } .cols > div { flex: 1; min-width: 0; }
.block { background: #f7f7f5; border-left: 3px solid #1a1a1a; padding: 10px 12px; font-size: 9.5pt; }
.block .label { font-size: 8pt; font-weight: 700; text-transform: uppercase; letter-spacing: .06em; color: #555; }
.kv td { border: none; padding: 2px 8px 2px 0; } .kv td.k { font-weight: 600; width: 32%; white-space: nowrap; }
ul, ol { margin: 4px 0 0 0; padding-left: 18px; } li { margin: 2px 0; font-size: 9.5pt; }
.total-row td { border-top: 2px solid #1a1a1a; border-bottom: none; font-weight: 700; font-size: 11pt; padding-top: 7px; }
.flag { display: inline-block; background: #fff5d8; border: 1px solid #e0b000; color: #5a4500;
        font-size: 8pt; padding: 1px 6px; border-radius: 3px; }
.draft { color: #a33; font-weight: 700; }
.pagebreak { page-break-before: always; }
h1, h2, h3 { break-after: avoid; page-break-after: avoid; }
tr { break-inside: avoid; page-break-inside: avoid; }
thead { display: table-header-group; }
tr.rounding td { color: #555; font-style: italic; }
tr.rounding { break-before: avoid; page-break-before: avoid; }
/* a heading that starts a later part of the document (the bid breakdown) stands apart from what precedes it */
.blk + h1, ul + h1, p + h1, table + h1 { margin-top: 26px; }
.blk-letterhead + h1, .blk-draft_banner + h1 { margin-top: 0; }
.sig { display: flex; gap: 40px; margin-top: 30px; } .sig > div { flex: 1; }
.sig .line { border-bottom: 1px solid #1a1a1a; height: 26px; margin-bottom: 4px; }
.sig .cap { font-size: 8.5pt; color: #555; }
.blk-alternates_table, .blk-cost_breakdown { break-inside: avoid; page-break-inside: avoid; }
@media screen { body { max-width: 7.5in; margin: 0 auto; padding: 28px 32px 48px; background: #fff; } }
"""


def document(title: str, body_html: str) -> str:
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f"<title>{e(title)}</title><style>{DOC_CSS}</style></head><body>\n{body_html}\n</body></html>")


# ── default templates ─────────────────────────────────────────────────────────

DEFAULT_PROPOSAL = """{{letterhead}}
{{draft_banner}}
# {{project_name}}

{{client_block}}

## Project information
{{project_info}}

## Trades bidding / scope of work
{{trade_label}} — {{scope_line}}. Quantities per the plans; see the Materials & Quantities schedule in the bid breakdown.

{{#scope_by_tag}}
{{scope_by_tag}}
{{/scope_by_tag}}

{{#labor_only_note}}
**Labor-only bid** — {{labor_only_note}}
{{/labor_only_note}}

{{#warranty}}
## Warranty
{{warranty}}
{{/warranty}}

## Bid prices / cost breakdown
{{cost_breakdown}}

{{#alternates_table}}
## Alternates
Priced separately and NOT included in the Base Bid Total. Each amount is the change to the Base Bid if the alternate is accepted.
{{alternates_table}}
{{/alternates_table}}

{{#addenda}}
## Addenda acknowledged
{{addenda}}
{{/addenda}}

{{#inclusions}}
## Inclusions
{{inclusions}}
{{/inclusions}}

{{#exclusions}}
## Exclusions
{{exclusions}}
{{/exclusions}}

{{#qualifications}}
## Qualifications
{{qualifications}}
{{/qualifications}}

# Bid breakdown — {{project_name}}

## Materials & Quantities
{{materials_table}}

{{itemized_table}}

## Proposal total
{{proposal_total}}

{{#terms}}
## Terms and conditions
{{terms}}
{{/terms}}

{{signature}}

Expiration date of bid proposal: **{{expiration_date}}**

---
{{#prepared_by}}Prepared by {{prepared_by}} · {{/prepared_by}}{{bid_date}}

{{#general_notes}}
## Internal review notes
{{general_notes}}
{{/general_notes}}
"""

# The letterhead proposal (a selectable built-in beside the bid submittal form): the format a flooring estimator sends
# when the GC has no form of its own — letterhead, to/from, project, Base Bid, Alternates, Scope by finish tag
# (product and rooms), Inclusions, Exclusions, Clarifications, then quantities, warranty, terms and acceptance.
LETTERHEAD_PROPOSAL = """{{letterhead}}
{{draft_banner}}
{{client_block}}

# {{project_name}}
{{project_info}}

## Base Bid
Furnish and install the {{trade_label}} scope below{{#plan_date}}, per the plans dated {{plan_date}}{{/plan_date}}, with the inclusions, exclusions and clarifications stated in this proposal.
{{cost_breakdown}}

{{#alternates_table}}
## Alternates
Priced separately and not included in the Base Bid. Each amount is the change to the Base Bid if the alternate is accepted.
{{alternates_table}}
{{/alternates_table}}

## Scope
{{#scope_by_tag}}
{{scope_by_tag}}
{{/scope_by_tag}}

{{#labor_only_note}}
**Labor-only bid** — {{labor_only_note}}
{{/labor_only_note}}

{{#inclusions_extra}}
## Inclusions
{{inclusions_extra}}
{{/inclusions_extra}}

{{#exclusions_only}}
## Exclusions
{{exclusions_only}}
{{/exclusions_only}}

{{#clarifications}}
## Clarifications
{{clarifications}}
{{/clarifications}}

{{#addenda}}
## Addenda acknowledged
{{addenda}}
{{/addenda}}

## Quantities
{{materials_table}}

{{#warranty}}
## Warranty
{{warranty}}
{{/warranty}}

{{#terms}}
## Terms and conditions
{{terms}}
{{/terms}}

{{signature}}

Expiration date of bid proposal: **{{expiration_date}}**

---
{{#prepared_by}}Prepared by {{prepared_by}} · {{/prepared_by}}{{bid_date}}

{{#general_notes}}
## Internal review notes
{{general_notes}}
{{/general_notes}}
"""

DEFAULT_RFI = """{{letterhead}}
# {{rfi_number}} — {{rfi_title}}

{{rfi_header}}

## Question / clarification requested
{{rfi_title}}

{{#rfi_detail}}
{{rfi_detail}}
{{/rfi_detail}}

{{#proposed_solution}}
## Proposed solution
Absent a timely response, we intend to carry the following basis / qualification in our bid: {{proposed_solution}}
{{/proposed_solution}}

Please advise at your earliest convenience so we can finalize our estimate.

Thank you,

{{signature}}

{{#distribution}}
## Distribution
{{distribution}}
{{/distribution}}
"""
