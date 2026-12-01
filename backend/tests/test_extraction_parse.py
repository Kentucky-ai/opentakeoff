"""_parse_extraction_text — robustness of the shared backend-JSON parser.

Regression-shaped: each case is a way a real model broke strict JSON in the
2026-07-23 union smoke (GPT-5.6-luna) or earlier (Gemini truncation)."""
import pytest

from modules.estimator_guide import pipeline as P


def test_clean_object():
    out = P._parse_extraction_text('{"finish_schedule": [{"tag": "CT-1"}]}', "gpt")
    assert out["finish_schedule"] == [{"tag": "CT-1"}]


def test_trailing_extra_data_takes_leading_object():
    """The exact GPT-luna failure: a complete object then a stray trailing token/text
    ('Extra data: line 1 column N'). Must recover the object, not degrade the leg."""
    text = '{"finish_schedule": [{"tag": "CT-1"}, {"tag": "RB-1"}]}\n\nDone.'
    out = P._parse_extraction_text(text, "openai")
    assert [r["tag"] for r in out["finish_schedule"]] == ["CT-1", "RB-1"]


def test_trailing_second_object():
    """output_text concatenated two JSON values — take the first (the extraction)."""
    text = '{"finish_schedule": [{"tag": "A"}]}{"note": "ignore me"}'
    out = P._parse_extraction_text(text, "openai")
    assert out["finish_schedule"] == [{"tag": "A"}]


def test_markdown_fenced():
    text = '```json\n{"finish_schedule": [{"tag": "VCT-1"}]}\n```'
    out = P._parse_extraction_text(text, "gemini")
    assert out["finish_schedule"] == [{"tag": "VCT-1"}]


def test_truncated_salvages_complete_rows():
    """Overran the output cap mid-row → keep the rows that fully serialized."""
    text = '{"finish_schedule": [{"tag": "C-1"}, {"tag": "C-2"}, {"tag": "C-3'
    out = P._parse_extraction_text(text, "gemini")
    assert [r["tag"] for r in out["finish_schedule"]] == ["C-1", "C-2"]


def test_unparseable_raises():
    with pytest.raises(RuntimeError, match="was not valid JSON"):
        P._parse_extraction_text("not json at all, no schedule here", "openai")


def test_strip_code_fence_noop_without_fence():
    assert P._strip_code_fence('{"a": 1}') == '{"a": 1}'


# ── alternate-row collapse (precision: one row per printed code) ────────────────

def test_collapse_folds_alternates_into_parent():
    """Fabricated TAG(ALT)/TAG(GROUT)/TAG(V-…) sub-rows fold into the parent code;
    the parent's stated fields win and the accessory is noted in remarks."""
    rows = [
        {"tag": "302", "product": "Base", "color": "Gray"},
        {"tag": "302(ALT)", "product": "Alt A"},
        {"tag": "302(ALT2)", "product": "Alt B"},
        {"tag": "214(GROUT)", "product": "Grout X"},   # no bare parent → promotes to 214
    ]
    out = P._collapse_alternate_rows(rows)
    assert [r["tag"] for r in out] == ["302", "214"]
    assert out[0]["product"] == "Base"                 # parent's value kept
    assert "ALT" in out[0].get("remarks", "")          # alternate preserved, not lost


def test_collapse_keeps_printed_options():
    """Printed options (OPT..) stay distinct — roberts-louisville's golden uses them."""
    rows = [{"tag": "SP-B-2(OPT1)", "product": "one"}, {"tag": "SP-B-2(OPT2)", "product": "two"}]
    out = P._collapse_alternate_rows(rows)
    assert [r["tag"] for r in out] == ["SP-B-2(OPT1)", "SP-B-2(OPT2)"]


def test_collapse_leaves_bare_tags_untouched():
    rows = [{"tag": "CPT-1", "product": "Carpet"}, {"tag": "100", "product": "X"}]
    assert P._collapse_alternate_rows(rows) == rows


# ── _Tolerant scalar-for-list coercion (live failure: I.C.B.B 2026-07-24) ────
# A leg answered existing_finishes_to_remove (list[str]) with the prose string
# "flooring and base throughout U.N.O." — a valid single-item answer in the
# wrong shape. Rejecting it failed the WHOLE parse over packaging. _Tolerant
# now wraps a bare string on any list-typed field into a one-element list.

def test_tolerant_wraps_scalar_string_on_list_fields():
    from modules.estimator_guide.model import GeneralConditions
    gc = GeneralConditions.model_validate(
        {"existing_finishes_to_remove": "flooring and base throughout U.N.O."})
    assert gc.existing_finishes_to_remove == ["flooring and base throughout U.N.O."]
    # whitespace-only means "nothing" — the empty list, never [""]
    assert GeneralConditions.model_validate(
        {"existing_finishes_to_remove": "  "}).existing_finishes_to_remove == []
    # real lists and nulls keep their existing behavior
    assert GeneralConditions.model_validate(
        {"existing_finishes_to_remove": ["vct", "base"]}).existing_finishes_to_remove == ["vct", "base"]
    assert GeneralConditions.model_validate(
        {"existing_finishes_to_remove": None}).existing_finishes_to_remove == []
    # non-list string fields are untouched by the wrap
    assert GeneralConditions.model_validate({"notes": "keep me"}).notes == "keep me"


# ── _Tolerant prose-for-int coercion (live failure: UPS Elizabethtown 2026-08-14) ──
# A leg answered FinishScheduleRow.source_page (Optional[int]) with the prose
# string "page 3" — a valid answer in the wrong shape — and the ValidationError
# failed the WHOLE parse. _Tolerant now keeps the number the prose carries.

def test_tolerant_coerces_prose_on_int_fields():
    from modules.estimator_guide.model import FinishScheduleRow
    assert FinishScheduleRow.model_validate(
        {"id": "FS-x", "source_page": "page 3"}).source_page == 3
    # pydantic's own lax "3" → 3 path still holds through the coercion
    assert FinishScheduleRow.model_validate(
        {"id": "FS-x", "source_page": "3"}).source_page == 3
    # numberless prose falls back to the field default instead of failing
    assert FinishScheduleRow.model_validate(
        {"id": "FS-x", "source_page": "unknown"}).source_page is None
    # real ints and nulls keep their existing behavior
    assert FinishScheduleRow.model_validate(
        {"id": "FS-x", "source_page": 7}).source_page == 7
    assert FinishScheduleRow.model_validate(
        {"id": "FS-x", "source_page": None}).source_page is None
    # str-typed fields never lose their prose to the int coercion
    assert FinishScheduleRow.model_validate(
        {"id": "FS-x", "source_sheet": "page 3"}).source_sheet == "page 3"


# ── _Tolerant number-for-str coercion (live failure: Cove & Willoughby 2026-09-03) ──
# A leg answered SpecLine.confidence (str, low|medium|high) with the float 0.95 —
# a valid "high" in the wrong shape — and the ValidationError failed the WHOLE
# parse after every extraction leg had already been paid for.

def test_tolerant_coerces_number_on_str_fields():
    from modules.estimator_guide.model import SpecLine
    base = {"id": "SL-x", "section": "096519", "text": "8 mil wear layer"}
    assert SpecLine.model_validate({**base, "confidence": 0.95}).confidence == "high"
    assert SpecLine.model_validate({**base, "confidence": 0.6}).confidence == "medium"
    assert SpecLine.model_validate({**base, "confidence": 0.2}).confidence == "low"
    assert SpecLine.model_validate({**base, "confidence": 1}).confidence == "high"
    # a real bucket string is untouched; nulls still fall to the default
    assert SpecLine.model_validate({**base, "confidence": "low"}).confidence == "low"
    assert SpecLine.model_validate({**base, "confidence": None}).confidence == "medium"
    # a number on any other str field keeps its digits as text
    assert SpecLine.model_validate({**base, "section": 96519}).section == "96519"
