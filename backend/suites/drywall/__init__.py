"""Assisted proposal guidance; unattended extraction remains unavailable."""

BOUNDED_GUIDANCE = """Bounded Drywall workflow (pending human review):
Read the existing conditions and the person's selected installation work package.
Use shared find_schedule/query_table/read_sheet_text tools to find wall-type and
specification evidence; keep full citations and disclose missing or partial coverage.
Quote printed codes exactly. Never infer an unverified height, side count, layer
count, fire/acoustic requirement or opening policy, and never write human-authored
wall inputs on the person's behalf. If inputs are absent, contradictory or unsupported,
raise a Decision/RFI and ask the estimator to configure the assisted wall condition.
If those inputs already exist, use trace_line to locate one straight supported run,
inspect its candidate image and evidence, and select its immutable ID with
propose_candidates for that existing Drywall condition. Discover the documents or
measurement bundle first if a required tool is not offered. Do not invent coordinates.
The server computes gross wall/board demand from the existing authored inputs.
The result remains pencil. Explicitly identify wall-type placement, openings,
height changes, excluded scope and assembly completeness as requiring human review.
Arithmetic is not evidence that the wall belongs to this type or that all scope
was found. Never claim automatic framing, ceiling or whole-trade completeness.
Use the existing quantity/workflow verification after human acceptance; do not
send a pending proposal into the estimate or promote an ungraded workflow.
"""


def guidance(project_id, record):
    from project_scope import active_package
    import suites
    package = active_package(record)
    # Only for a Drywall package: "available to the company" put drywall rules into every Flooring/paint turn.
    if package and package.get("suite_id") == "drywall" and suites.is_available("drywall", project_id):
        return "\n" + BOUNDED_GUIDANCE
    return ""
