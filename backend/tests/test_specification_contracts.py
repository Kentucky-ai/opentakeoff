"""Source ownership and viewer frames, including adversarial citation inputs."""
import pytest
from pydantic import ValidationError

from specifications.contracts import Block, Box, Citation, Generation, Page, digest
from specifications.coordinates import page_box, pdf_box

SHA = "a" * 64


def fixture():
    cite = Citation(source_sha256=SHA, page_ordinal=1, bbox=Box(coordinates=(.1, .2, .8, .4)),
                    reader="opendataloader", reading_origin="native", observation_id="1",
                    reader_box=(10., 20., 80., 40.), reader_origin="bottom_left")
    block = Block(id="block-" + digest("one"), kind="paragraph", text_raw="Do not exceed 0.5 mm.",
                  order=0, citations=(cite,))
    page = Page(ordinal=1, width_points=100, height_points=100, route="native",
                route_reasons=("native_text",), status="read", block_ids=(block.id,))
    return Generation(id="generation-" + digest("generation"), source_sha256=SHA,
                      source_bytes=100, page_count=1, parser_manifest={}, pages=(page,), blocks=(block,))


def test_generation_cannot_claim_semantic_completion():
    doc = fixture()
    assert doc.coverage()["source_read_complete"]
    assert not doc.coverage()["interpretation_complete"]
    with pytest.raises(ValidationError):
        Generation.model_validate({**doc.model_dump(), "interpretation_complete": True})


@pytest.mark.parametrize("change", [
    {"page_count": 2}, {"pages": []}, {"blocks": []},
    {"source_sha256": "b" * 64},
])
def test_invalid_ownership_is_refused(change):
    with pytest.raises(ValidationError): Generation.model_validate({**fixture().model_dump(), **change})


def test_bottom_left_and_top_left_readers_agree():
    a, _ = page_box((10, 60, 80, 80), 100, 100, origin="bottom_left")
    b, _ = page_box((10, 20, 80, 40), 100, 100, origin="top_left")
    assert a == b == Box(coordinates=(.1, .2, .8, .4))


@pytest.mark.parametrize("rotation,expected", [
    (0, (.1, .6, .3, .9)), (90, (.1, .1, .4, .3)),
    (180, (.7, .1, .9, .4)), (270, (.6, .7, .9, .9)),
])
def test_crop_rotation_and_userunit_are_explicit(rotation, expected):
    box, clipped = pdf_box((20, 40, 40, 100), (10, 20, 110, 220), rotation=rotation, user_unit=2)
    assert box.coordinates == pytest.approx(expected)
    assert not clipped


@pytest.mark.parametrize("values", [(0, 0, float("nan"), 1), (.8, 0, .1, 1), (-.1, 0, 1, 1)])
def test_invalid_canonical_boxes_are_refused(values):
    with pytest.raises(ValidationError): Box(coordinates=values)


def test_clipping_must_be_disclosed():
    box, clipped = page_box((-5, 0, 80, 40), 100, 100, origin="top_left")
    assert clipped and box.coordinates[0] == 0


def test_cyclic_clause_parents_and_cross_section_parents_are_refused():
    from specifications.structure import build
    from test_specification_structure import source
    doc=build(source(['SECTION 03 30 00 - CONCRETE','A. Test placement.',
                      'SECTION 26 05 19 - CONDUCTORS','A. Provide copper.']))
    payload=doc.model_dump()
    payload['clauses'][1]['parent_id']=payload['clauses'][1]['id']
    with pytest.raises(ValidationError,match='cyclic'):Generation.model_validate(payload)
    payload=doc.model_dump();payload['clauses'][3]['parent_id']=payload['clauses'][1]['id']
    with pytest.raises(ValidationError,match='another section'):Generation.model_validate(payload)
