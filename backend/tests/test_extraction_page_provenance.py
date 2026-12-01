"""Selected-page reads must cite original PDF pages, never subset offsets."""
from modules.estimator_guide.pipeline import _stamp_source_files


def test_selected_finish_schedule_and_scope_use_original_pages():
    raw = {'finish_schedule': [{'tag': 'EP-1', 'source_page': 3}],
           'scope_items': [{'finish_tag': 'EP-1', 'source_page': 18}]}
    _stamp_source_files(raw, [{'name': 'subset.pdf', 'original_file': 'plans.pdf',
                              'model_page_map': [9, 15, 18, 19]}])
    for key in raw:
        assert raw[key][0]['source_page'] == 18
        assert raw[key][0]['source_file'] == 'plans.pdf'


def test_ambiguous_or_impossible_citation_is_reviewed_not_guessed():
    raw = {'finish_schedule': [{'source_page': 2}, {'source_page': 99}]}
    _stamp_source_files(raw, [{'name': 'plans.pdf', 'model_page_map': [2, 18]}])
    for row in raw['finish_schedule']:
        assert row['source_page'] is None
        assert row['needs_review']
        assert 'unverified:source_page' in row['review_reasons']


def test_whole_documents_and_multifile_batches_keep_existing_provenance():
    raw = {'finish_schedule': [{'source_page': 3, 'source_file': 'echo.pdf'}]}
    _stamp_source_files(raw, [{'name': 'plans.pdf'}])
    assert raw['finish_schedule'][0] == {'source_page': 3, 'source_file': 'plans.pdf'}
    _stamp_source_files(raw, [{'name': 'a.pdf'}, {'name': 'b.pdf'}])
    assert raw['finish_schedule'][0]['source_page'] == 3
