"""Render the WorksheetModel into a single self-contained HTML guide.

This is the auditable, offline artifact frozen per version: brand-styled, all CSS
inlined (only Google Fonts external), with a provenance footer tying the guide to
its source documents, models, version, and decision count.
"""
from __future__ import annotations

import html
from datetime import datetime, timezone

import tenant_text as _tt
from config import APP_DIR
from modules.estimator_guide.model import WorksheetModel, person_rfis

_TOKENS = APP_DIR / "brand" / "tokens.css"
_SEV = {"critical": "var(--c-danger)", "high": "var(--c-danger)", "medium": "var(--c-warning)", "low": "var(--ink-muted)"}
_RESULT = {"pass": "var(--c-positive)", "fail": "var(--c-danger)", "needs_info": "var(--c-warning)"}


def _e(s) -> str:
    return html.escape(str(s if s is not None else ""))


def _tokens_css() -> str:
    return _TOKENS.read_text() if _TOKENS.exists() else ""


def _badge(text: str, color: str) -> str:
    return (f'<span style="font-family:var(--f-mono);font-size:9px;font-weight:700;letter-spacing:.12em;'
            f'text-transform:uppercase;color:{color};border:1px solid {color};padding:2px 6px;">{_e(text)}</span>')


def _section(title: str, count, body: str) -> str:
    if not body:
        return ""
    n = f" · {count}" if count is not None else ""
    return (f'<section style="margin-top:26px;"><div class="t-label" style="margin-bottom:10px;">{_e(title)}{n}</div>{body}</section>')


def render_guide_html(model: WorksheetModel, project: dict, mode: str = "full") -> str:
    m = model
    rooms_by_id = {r.id: r for r in m.rooms}

    # scope table
    scope_rows = ""
    for s in m.scope_items:
        color = {"present": "var(--c-positive)", "missing": "var(--c-warning)", "conflict": "var(--c-danger)"}.get(s.status.value, "var(--ink-muted)")
        chk = "✓" if s.reviewed else ""
        src = f'<div style="font-size:8.5px;color:var(--ink-muted);font-weight:400;">{_e(s.source_sheet)}</div>' if s.source_sheet else ""
        scope_rows += (
            f'<tr><td style="width:24px;color:var(--c-positive);">{chk}</td>'
            f'<td style="font-family:var(--f-mono);font-weight:600;color:var(--cobalt);">{_e(s.finish_tag)}{src}</td>'
            f'<td>{_e(s.flooring_type.value.replace("_", " "))}</td>'
            f'<td style="font-family:var(--f-mono);color:var(--ink-muted);">{len(s.room_ids)}</td>'
            f'<td style="font-family:var(--f-mono);font-size:10px;text-transform:uppercase;color:{color};">{_e(s.status.value)}</td></tr>'
        )
    scope = (f'<table style="width:100%;border-collapse:collapse;font-size:13px;">'
             f'<thead><tr style="border-bottom:1px solid var(--ink);font-family:var(--f-mono);font-size:9px;'
             f'letter-spacing:.14em;text-transform:uppercase;color:var(--ink-muted);text-align:left;">'
             f'<th>✓</th><th>Tag</th><th>Type</th><th>Rooms</th><th>Status</th></tr></thead>'
             f'<tbody>{scope_rows}</tbody></table>') if scope_rows else ""

    # substrate / general
    g = m.general
    gen = (f'<div style="font-family:var(--f-mono);font-size:12px;color:var(--ink-soft);line-height:1.6;">'
           f'Substrate: <b>{_e(g.substrate_type or "—")}</b> · slab-on-grade: {_e(g.slab_on_grade)} · '
           f'moisture testing specified: {_e(g.moisture_testing_specified)}</div>')

    # risks
    risk_body = ""
    for r in m.risks:
        std = f' · {", ".join(r.affects_standards)}' if r.affects_standards else ""
        risk_body += (f'<div style="border:1px solid var(--ink-faint);border-left:3px solid {_SEV.get(r.severity.value)};'
                      f'background:var(--paper-bright);padding:12px 14px;margin-bottom:8px;">'
                      f'<div style="margin-bottom:5px;">{_badge(r.severity.value, _SEV.get(r.severity.value))} '
                      f'<span style="font-family:var(--f-mono);font-size:9.5px;text-transform:uppercase;color:var(--ink-muted);letter-spacing:.1em;">{_e(r.category)}{_e(std)}</span></div>'
                      f'<div style="font-weight:600;font-size:13.5px;">{_e(r.title)}</div>'
                      f'<div style="font-size:12.5px;color:var(--ink-soft);margin-top:3px;">→ {_e(r.mitigation)}</div></div>')

    # compliance
    comp_body = ""
    for c in m.compliance:
        refs = f' · {", ".join(c.standard_refs)}' if c.standard_refs else ""
        comp_body += (f'<div style="border-bottom:1px solid var(--ink-faint);padding:10px 0;">'
                      f'{_badge(c.result.value.replace("_", " "), _RESULT.get(c.result.value))} '
                      f'<span style="font-family:var(--f-mono);font-size:9.5px;text-transform:uppercase;color:var(--ink-muted);">{_e(c.check)}{_e(refs)}</span>'
                      f'<div style="font-size:12.5px;color:var(--ink-soft);margin-top:3px;">{_e(c.detail)}</div></div>')

    # rfis
    rfi_body = ""
    rfis = person_rfis(m)   # a person's RFIs; an engine's old unsent suggestion is not one (2026-10-21)
    for r in rfis:
        alt = f'<div style="font-size:12px;color:var(--c-positive);margin-top:3px;"><b>Alternative:</b> {_e(r.alternative)}</div>' if r.alternative else ""
        ans = f'<div style="font-size:12px;margin-top:3px;"><b>Answer ({_e(r.status.value)}):</b> {_e(r.answer)}</div>' if r.answer else f'<div style="font-family:var(--f-mono);font-size:10px;color:var(--ink-muted);margin-top:3px;">status: {_e(r.status.value)}</div>'
        rfi_body += (f'<div style="border-bottom:1px solid var(--ink-faint);padding:10px 0;">'
                     f'<span style="font-weight:500;font-size:13px;">{_e(r.title)}</span>'
                     f'<div style="font-size:12px;color:var(--ink-muted);margin-top:2px;">{_e(r.rationale)}</div>{alt}{ans}</div>')

    # inclusions / exclusions / flags. Inclusions fall back to the live (non-excluded)
    # scope when the estimator hasn't curated a list yet — the bid always states what
    # it covers. Excluded scope items surface as stated exclusion lines (never a
    # silent disappearance from the proposal).
    incl_lines = m.inclusions or [
        f"{s.finish_tag} — {s.flooring_type.value.replace('_', ' ')}"
        for s in m.scope_items if s.finish_tag and not s.excluded]
    incl = "".join(f'<div style="font-size:12.5px;color:var(--ink-soft);">· {_e(x)}</div>' for x in incl_lines)
    excl_lines = list(m.exclusions) + [
        f"{s.finish_tag} — {s.exclude_reason or 'excluded from this bid'}"
        for s in m.scope_items if s.excluded]
    excl = "".join(f'<div style="font-size:12.5px;color:var(--ink-soft);">· {_e(x)}</div>' for x in excl_lines)
    flags = "".join(f'<div style="font-size:12.5px;color:var(--ink-soft);border-left:3px solid var(--c-warning);padding-left:10px;margin-bottom:5px;"><b>{_e(f.condition)}</b> — {_e(f.why_out_of_bounds)}</div>' for f in m.flags)

    # vendor rfq
    rfq_body = ""
    for d in m.vendor_rfq.drafts:
        rfq_body += (f'<div style="border:1px solid var(--ink-faint);background:var(--paper-bright);padding:12px;margin-bottom:8px;">'
                     f'<b>{_e(d.get("vendor_name"))}</b> <span style="font-family:var(--f-mono);font-size:10px;color:var(--ink-muted);">{d.get("item_count")} items · {_e(d.get("vendor_email") or "no email")}</span>'
                     f'<pre style="white-space:pre-wrap;font-family:var(--f-mono);font-size:10.5px;color:var(--ink-soft);margin:8px 0 0;">{_e(d.get("body"))}</pre></div>')

    notes = f'<div style="white-space:pre-wrap;font-size:13px;color:var(--ink-soft);">{_e(m.notes)}</div>' if m.notes else ""

    # site-walk (only when generated)
    sw_body = ""
    if m.site_walk.enabled and m.site_walk.sections:
        for s in m.site_walk.sections:
            items = "".join(f"<li>{_e(it)}</li>" for it in s.get("items", []))
            sw_body += f'<div style="margin-bottom:10px;"><b>{_e(s.get("title"))}</b><ul style="margin:4px 0 0 18px;color:var(--ink-soft);font-size:12.5px;line-height:1.6;">{items}</ul></div>'

    # provenance footer
    src = "".join(f'<li>{_e(s.path)} <span style="color:var(--ink-muted);">({_e(s.kind)}, sha {_e(s.sha256[:12])})</span></li>' for s in m.source_inputs)
    foot = (f'<div style="margin-top:34px;border-top:2px solid var(--ink);padding-top:14px;font-family:var(--f-mono);font-size:10.5px;color:var(--ink-muted);line-height:1.7;">'
            f'<div style="text-transform:uppercase;letter-spacing:.14em;color:var(--ink);margin-bottom:6px;">Provenance &amp; audit</div>'
            f'Version {m.audit.version} · generated {_e(m.generated_at[:19])} · extract {_e(m.parse_meta.extract_model)} · reason {_e(m.parse_meta.reason_model)} · {len(m.audit.decisions)} estimator decisions'
            f'<ul style="margin:6px 0 0 16px;padding:0;">{src}</ul></div>')

    if mode == "gc_digest":
        # GC-facing read-only artifact: the gaps + questions in the bid package,
        # framed as change-order prevention. No vendor RFQ, estimator notes,
        # AI-model provenance, or anything pricing-adjacent.
        gaps = [s for s in m.scope_items if s.status.value in ("missing", "conflict")]
        gap_rows = ""
        for s in gaps:
            color = {"missing": "var(--c-warning)", "conflict": "var(--c-danger)"}.get(s.status.value, "var(--ink-muted)")
            src = f' <span style="color:var(--ink-muted);font-size:10px;">{_e(s.source_sheet)}</span>' if s.source_sheet else ""
            gap_rows += (f'<div style="border-bottom:1px solid var(--ink-faint);padding:9px 0;">'
                         f'{_badge(s.status.value, color)} '
                         f'<span style="font-family:var(--f-mono);font-weight:600;color:var(--cobalt);">{_e(s.finish_tag)}</span> '
                         f'<span style="font-size:12.5px;">{_e(s.flooring_type.value.replace("_", " "))}</span>{src}</div>')
        gaps_body = gap_rows or '<div style="font-size:12.5px;color:var(--ink-soft);">No scope gaps — every item is fully specified.</div>'

        open_rfis = [r for r in rfis if r.status.value != "resolved"]
        gc_rfi_body = ""
        for r in open_rfis:
            gc_rfi_body += (f'<div style="border-bottom:1px solid var(--ink-faint);padding:10px 0;">'
                            f'<span style="font-weight:600;font-size:13px;">{_e(r.title)}</span>'
                            f'<div style="font-size:12px;color:var(--ink-muted);margin-top:2px;">{_e(r.rationale)}</div></div>')

        key_risks = [r for r in m.risks if r.severity.value in ("high", "critical")]
        gc_risk_body = ""
        for r in key_risks:
            gc_risk_body += (f'<div style="border:1px solid var(--ink-faint);border-left:3px solid {_SEV.get(r.severity.value)};'
                             f'background:var(--paper-bright);padding:11px 14px;margin-bottom:8px;">'
                             f'<div style="font-weight:600;font-size:13px;">{_e(r.title)}</div>'
                             f'<div style="font-size:12px;color:var(--ink-soft);margin-top:3px;">→ {_e(r.mitigation)}</div></div>')

        summary = (f'<div style="display:flex;gap:24px;flex-wrap:wrap;margin-top:6px;">'
                   f'<div><div style="font-family:var(--f-display);font-size:30px;color:var(--ink);">{len(gaps)}</div>'
                   f'<div class="t-label">scope gaps</div></div>'
                   f'<div><div style="font-family:var(--f-display);font-size:30px;color:var(--ink);">{len(open_rfis)}</div>'
                   f'<div class="t-label">open questions</div></div></div>')

        gc_body = (
            _section("Pre-bid scope review", None,
                     '<div style="font-size:13px;color:var(--ink-soft);line-height:1.55;">OpenTakeoff reviewed this bid package for ' + _e(_trade(m))
                     + ' scope gaps, ambiguities, and code/warrantability questions — the items that turn into change orders if they '
                     'reach the field unanswered. Resolve the open questions below before award.</div>' + summary)
            + _section("Open questions (RFIs)", len(open_rfis), gc_rfi_body)
            + _section("Scope gaps", len(gaps), gaps_body)
            + _section("Conditions that drive cost &amp; risk", len(key_risks), gc_risk_body)
            + _section("Included in this bid", len(incl_lines), incl)
            + _section("Excluded (by others)", len(excl_lines), excl)
            + (f'<div style="margin-top:30px;border-top:2px solid var(--ink);padding-top:12px;font-family:var(--f-mono);'
               f'font-size:10.5px;color:var(--ink-muted);line-height:1.7;">Prepared by {html.escape(_tt.prepared_by())} · '
               f'{_e(datetime.now(timezone.utc).isoformat()[:10])} · read-only pre-bid review</div>')
        )
        title = f"Pre-bid scope review — {_e(m.project_name)}"
        header_sub = f"{_e(_trade(m))} pre-bid scope review"
        body = gc_body
    else:
        body = (
            _section("Scope", len(m.scope_items), scope)
            + _section("Substrate &amp; general" if _flooring(m) else "General", None, gen)
            + _section("Substrate &amp; risk register" if _flooring(m) else "Risk register", len(m.risks), risk_body)
            + _section("ASTM / IBC / warrantability", len(m.compliance), comp_body)
            + _section("RFIs", len(rfis), rfi_body)
            + _section("Inclusions", len(incl_lines), incl)
            + _section("Standard exclusions", len(excl_lines), excl)
            + _section("Flagged for review", len(m.flags), flags)
            + _section("Vendor RFQ", len(m.vendor_rfq.drafts), rfq_body)
            + _section("Site-walk (field checklist)", None, sw_body)
            + _section("Estimator notes", None, notes)
            + foot
        )
        title = f"OpenTakeoff Estimator Guide — {_e(m.project_name)} v{m.audit.version}"
        header_sub = f"{_e(_trade(m))} Estimator Guide"

    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>{_tokens_css()}
body{{margin:0;}} .wrap{{max-width:960px;margin:0 auto;padding:0 0 60px;}}
table td{{padding:9px 8px;border-bottom:1px solid var(--ink-faint);vertical-align:top;}}
.t-label{{font-family:var(--f-mono);font-size:10px;letter-spacing:.16em;text-transform:uppercase;color:var(--ink-muted);font-weight:600;}}
</style></head>
<body class="paper-cream">
<header class="ink-panel" style="padding:26px 0;">
  <div class="wrap" style="display:flex;align-items:flex-end;justify-content:space-between;">
    <div>
      <div style="font-family:var(--f-display);font-style:italic;font-weight:800;font-size:30px;letter-spacing:-.04em;color:var(--paper-cream);">OpenTakeoff</div>
      <div style="font-family:var(--f-mono);font-size:10px;letter-spacing:.18em;text-transform:uppercase;color:var(--ink-faint);margin-top:4px;">{header_sub}</div>
    </div>
    <div style="text-align:right;font-family:var(--f-mono);font-size:11px;color:var(--paper-shadow);">
      <div style="color:var(--paper-cream);font-size:15px;">{_e(m.project_name)}</div>
      <div>{_e(project.get("gc") or "")} · {_e(project.get("market") or "")}</div>
      <div style="margin-top:4px;">{_e(datetime.now(timezone.utc).isoformat()[:10])}</div>
    </div>
  </div>
</header>
<main class="wrap" style="padding-top:10px;">{body}</main>
</body></html>"""


def _trade(m) -> str:
    """'Division 9 flooring' on a flooring project, else its trades (project_scope.trade_label)."""
    try:
        from project_scope import trade_label
        return trade_label(m.project_id)
    except Exception:  # noqa: BLE001 - a document always renders
        return "Construction"


def _flooring(m) -> bool:
    """A flooring project (a Flooring package, or one older than packages): the substrate wording is its own."""
    try:
        import store
        from project_scope import suite_packages
        return bool(suite_packages(store.get_project(m.project_id) or {}, "flooring"))
    except Exception:  # noqa: BLE001 - a document always renders
        return True
