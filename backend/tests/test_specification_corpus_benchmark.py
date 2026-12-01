"""The external-corpus diagnostic must not turn duplicate text into accuracy."""
import importlib.util
import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

path=Path(__file__).resolve().parents[2]/'scripts/specification_corpus_benchmark.py'
spec=importlib.util.spec_from_file_location('spec_corpus_benchmark',path)
benchmark=importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)


def block(page,text):
    return SimpleNamespace(text_raw=text,citations=[SimpleNamespace(page_ordinal=page)]*2)


def test_duplicate_reader_text_cannot_fill_a_missing_negation_or_another_page(tmp_path):
    reference=tmp_path/'reference.txt'
    reference.write_text('shall not exceed 0.5 mm.\frequired qualifier.\f')
    doc=SimpleNamespace(page_count=2,blocks=[block(1,'shall exceed 0.5 mm.'),
        block(1,'shall exceed 0.5 mm.'),block(2,'required qualifier.')])
    result=benchmark.compare_text(doc,reference)
    assert result['reference_words']==7 and result['matched_words']==6
    assert result['word_overlap']==6/7 and result['independent_accuracy_evaluated'] is False
    doc.blocks=[block(1,'shall not exceed 0.5 mm. required qualifier.')]
    result=benchmark.compare_text(doc,reference)
    assert result['pages'][1]['matched_words']==0


def test_unreliable_native_reference_text_remains_disclosed(tmp_path):
    reference=tmp_path/'reference.txt';reference.write_text('\x01unreadable\x02\f')
    result=benchmark.compare_text(SimpleNamespace(page_count=1,blocks=[]),reference)
    assert result['pages'][0]['reference_character_mapping_unreliable']
    assert result['independent_accuracy_evaluated'] is False
    assert result['comparable_pages']==0 and result['comparable_reference_words']==0
    assert result['comparable_word_overlap'] is None


@pytest.mark.parametrize('text',['only one original page\f','one\ftwo\fthree\f'])
def test_incomplete_or_foreign_reference_page_sets_are_refused(tmp_path,text):
    reference=tmp_path/'reference.txt';reference.write_text(text)
    with pytest.raises(ValueError,match='every original page'):
        benchmark.compare_text(SimpleNamespace(page_count=2,blocks=[]),reference)


def test_heading_controls_require_both_the_title_and_its_original_page():
    control={'page':2,'number':'095100','expected_title_sha256':hashlib.sha256(b'ACOUSTICAL CEILINGS').hexdigest()}
    section=SimpleNamespace(number='09 51 00',title='Acoustical\nCeilings',block_ids=['heading'])
    doc=SimpleNamespace(page_count=2,pages=[SimpleNamespace(block_ids=['heading']),
        SimpleNamespace(block_ids=['other'])],sections=[section])
    assert benchmark.compare_headings(doc,[control])['matched']==0
    doc.pages[1].block_ids=['heading']
    assert benchmark.compare_headings(doc,[control])['matched']==1
    section.title='Ceilings'
    result=benchmark.compare_headings(doc,[control])
    assert result['matched']==0 and 'Ceilings' not in str(result)


@pytest.mark.parametrize('page,expected',[(0,'a'*64),(3,'a'*64),(True,'a'*64),(1,'invalid')])
def test_invalid_heading_control_cannot_count_as_a_pass(page,expected):
    with pytest.raises(ValueError,match='original-page heading control'):
        benchmark.compare_headings(SimpleNamespace(page_count=2),[
            {'page':page,'number':'095100','expected_title_sha256':expected}])
