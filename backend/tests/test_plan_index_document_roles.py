"""Specification books use their own pipeline; drawing disciplines stay general."""
import plan_index


def test_plan_index_excludes_declared_specs_but_keeps_every_drawing_discipline(tmp_path):
    source = tmp_path / 'source'
    source.mkdir()
    entries = [
        {'name': 'book.pdf', 'document_role': 'specification'},
        {'name': 'legacy.pdf', 'kind': 'spec'},
        {'name': 'architectural.pdf', 'document_role': 'drawing'},
        {'name': 'electrical.pdf', 'document_role': 'drawing'},
        {'name': 'mechanical.pdf'},
        {'name': 'spec-detail.pdf', 'kind': 'spec', 'document_role': 'drawing'},
    ]
    for row in entries:
        (source / row['name']).write_bytes(b'fictional PDF boundary')
    rows = plan_index.plan_files(tmp_path, {'source_files': entries})
    assert [row['name'] for row in rows] == [
        'architectural.pdf', 'electrical.pdf', 'mechanical.pdf', 'spec-detail.pdf']
