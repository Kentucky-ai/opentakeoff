"""Cross-row corruption, blank cells, duplicate marks and provenance are held."""
import pytest
from modules.estimator_guide.cell_grounding import ground_schedule, sync_derived_products
from modules.estimator_guide.confidence import annotate_review


def table(rows, source='native_vectorgrid'):
    return {'type': 'table', 'sheet': 'drawing.pdf#18', 'source': source,
            'raw_cells': [{'row': r, 'column': c, 'text': text, 'bbox': [0, 0, 1, 1]}
                          for r, values in enumerate(rows) for c, text in enumerate(values)]}


def test_wrong_row_value_is_corrected_with_exact_cell_identity():
    fact = table([['KEY NAME', 'MANUFACTURER', 'SERIES', 'COLOR/FINISH', 'SIZE'],
                  ['EP-1', 'Acme', 'Flake', 'Kiwi', ''],
                  ['VB-1', 'Other', 'COLOR MATCH', 'Toast', '6 inches']])
    raw = {'finish_schedule': [{'tag': 'EP-1', 'color': 'COLOR MATCH', 'size': '6 inches',
                               'product': 'Flake', 'manufacturer': 'Acme'}],
           'products': [{'tag': 'EP-1', 'name': 'Flake', 'manufacturer': 'Acme'}]}
    changes = ground_schedule(raw['finish_schedule'], [fact])
    row = raw['finish_schedule'][0]
    assert row['color'] == 'Kiwi' and row['size'] == '' and row['needs_review']
    assert next(c for c in changes if c['field'] == 'color')['cells'][0]['row'] == 1
    assert next(c for c in changes if c['field'] == 'color')['cells'][0]['column'] == 3


def test_same_mark_in_base_and_floor_categories_cannot_merge_size_or_product():
    fact = table([['KEY NAME', 'MANUFACTURER', 'SERIES', 'COLOR/FINISH', 'SIZE'],
                  ['EP-1', 'Acme', 'Flake', 'Kiwi', '6 inches'],
                  ['EP-1', 'Acme', 'Flake (Epoxy)', 'Kiwi', '']])
    raw = {'finish_schedule': [{'tag': 'EP-1', 'product': 'Flake', 'size': '6 inches'}],
           'products': [{'tag': 'EP-1', 'name': 'Flake', 'manufacturer': 'Wrong'}]}
    changes = ground_schedule(raw['finish_schedule'], [fact])
    sync_derived_products(raw, changes)
    row = raw['finish_schedule'][0]
    assert row['product'] == row['size'] == ''
    assert row['color'] == 'Kiwi' and 'unverified:product' in row['review_reasons']
    assert raw['products'][0]['name'] == '' and raw['products'][0]['manufacturer'] == 'Acme'


@pytest.mark.parametrize('mark,value', [('AHU-1', '480 V / 3 PH'), ('P-1', '20 GPM'), ('B-1', 'W12x26')])
def test_native_schedule_validation_is_not_tied_to_flooring_tags(mark, value):
    fact = table([['MARK', 'MANUFACTURER', 'MODEL', 'SIZE'], [mark, 'Acme', value, '']])
    row = {'tag': mark, 'product': 'WRONG ADJACENT MODEL', 'source_file': 'drawing.pdf'}
    changes = ground_schedule([row], [fact])
    assert row['product'] == value and changes and row['needs_review']


def test_ocr_or_other_source_file_cannot_override_row():
    fact = table([['MARK', 'MANUFACTURER', 'MODEL'], ['AHU-1', 'Acme', 'Native']])
    for source, source_file in [('ocr', 'drawing.pdf'), ('native_vectorgrid', 'other.pdf')]:
        fact['source'] = source
        row = {'tag': 'AHU-1', 'product': 'Original', 'source_file': source_file}
        assert ground_schedule([row], [fact]) == [] and row['product'] == 'Original'


def test_confidence_does_not_erase_server_page_ambiguity():
    row = {'tag': 'T-1', 'product': 'Named model', 'review_reasons': ['unverified:source_page']}
    annotate_review([row])
    assert row['needs_review'] and row['review_reasons'] == ['unverified:source_page']


def test_general_reader_publishes_native_grid_and_keeps_unverified_model_drafts():
    from general_reader import _with_native_tables
    fact = table([['MARK', 'LOAD', 'EXCEPTION'], ['AHU-1', '480 V / 3 PH', ''],
                  ['P-1', '20 GPM', 'By others']])
    fact['table'] = {'title': {'text': 'EQUIPMENT SCHEDULE', 'bbox': [0, 0, 1, 1], 'sheet': 'drawing.pdf#18'}}
    draft = {'text': 'Wrong reconstructed schedule', 'rows': [['AHU-1', '20 GPM']]}
    result = _with_native_tables({'drawing.pdf#18': {'schedules': [draft]}},
                                [{'deterministic_facts': [fact]}])['drawing.pdf#18']
    assert result['schedules'][0]['rows'] == [
        ['MARK', 'LOAD', 'EXCEPTION'], ['AHU-1', '480 V / 3 PH', ''], ['P-1', '20 GPM', 'By others']]
    assert result['model_schedule_drafts'] == [draft]
    assert result['schedules'][0]['text'] == 'EQUIPMENT SCHEDULE'
    assert isinstance(result['schedules'][0]['text'], str)
    assert result['schedules'][0]['source_cells'] == fact['raw_cells']
    assert _with_native_tables({}, [{'deterministic_facts': [fact]}]) == {}


def test_unique_native_type_removes_invented_duplicate_category_qualifier():
    fact = table([['KEY NAME', 'TYPE', 'MANUFACTURER', 'SERIES'],
                  ['EP-1', 'EPOXY', 'Acme', 'Flake'], ['EP-1', 'EPOXY', 'Acme', 'Flake (Epoxy)']])
    row = {'tag': 'EP-1', 'description': 'EPOXY (base)', 'product': 'Flake'}
    ground_schedule([row], [fact])
    assert row['description'] == 'EPOXY' and not row['product']
    assert 'native_cell_corrected:description' in row['review_reasons']


def test_compact_cells_keep_merged_header_spans_and_original_blank_cells():
    from reading.model_inputs import compact_facts
    fact = table([['GROUP', '', ''], ['MARK', 'MODEL', 'SIZE'], ['AHU-1', 'X100', '']])
    fact['raw_cells'][0].update(column_span=3, row_span=1)
    compact = compact_facts([fact])[0]
    assert compact['cell_spans'] == [[0, 0, 1, 3]]
    assert [2, 2, ''] in compact['cells']
