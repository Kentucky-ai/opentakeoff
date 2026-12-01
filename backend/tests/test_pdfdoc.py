"""PDF boundary contracts against the immutable, owned PDF-1 evidence."""
from conftest import private_fixture
import json
from pathlib import Path

import sys

import pytest
import pdfdoc

ROOT = Path(__file__).parent / 'fixtures/pdf_parity'
# The committed baseline is Linux/Docker output. PDFium on macOS resolves the page's non-embedded base fonts
# through system fonts, so a few word boxes move up to ~1 pt there (dev machines only; hosted runs on Linux).
BOX_TOL = 1.5 if sys.platform == 'darwin' else .5
FRAME_FILES = sorted((ROOT / 'corpus').glob('frame-*.pdf'))


@pytest.mark.parametrize('path', FRAME_FILES, ids=lambda p: p.stem)
def test_saved_frames_are_exact(path):
    expected = json.loads((ROOT / 'baseline/documents' / path.name / 'pages.json').read_text())['pages'][0]['frame']
    with pdfdoc.open_pdf(path, engine='pdfium') as doc:
        page = doc[0]
        for key, read in [('rect', pdfdoc.page_rect), ('unrotated', pdfdoc.unrotated_rect),
                          ('rotation_matrix', pdfdoc.rotation_matrix), ('derotation_matrix', pdfdoc.derotation_matrix)]:
            assert tuple(read(page)) == pytest.approx(expected[key], abs=1e-6)
        assert pdfdoc.rotation(page) == expected['rotation']
    assert doc.closed


@pytest.mark.parametrize('path', sorted((ROOT / 'corpus').glob('*.pdf')), ids=lambda p: p.stem)
def test_owned_text_words_and_blocks(path):
    expected = json.loads((ROOT / 'baseline/documents' / path.name / 'pages.json').read_text())['pages']
    with pdfdoc.open_pdf(path, engine='pdfium') as doc:
        for i, old in enumerate(expected):
            page = doc[i]
            actual = pdfdoc.words(page)
            assert len(actual) == len(old['words'])
            for a, b in zip(actual, old['words']):
                assert a[:4] == pytest.approx(b[:4], abs=BOX_TOL)
                assert tuple(a[4:]) == tuple(b[4:])
            assert pdfdoc.text(page) == old['text']
            actual = pdfdoc.blocks(page)
            assert len(actual) == len(old['blocks'])
            for a, b in zip(actual, old['blocks']):
                assert a[:4] == pytest.approx(b[:4], abs=BOX_TOL)
                assert tuple(a[4:]) == tuple(b[4:])


def test_label_widths_keep_recorded_wrap_metrics():
    for case in json.loads((ROOT / 'baseline/summary.json').read_text())['text_widths']:
        assert pdfdoc.string_width(case['label'], case['size']) == pytest.approx(case['width'], abs=.01)


def test_shadow_agreement_ignores_float32_noise_but_not_real_differences():
    legacy = [[40.650002, 65.382004, 'A0000', 0], [97.042007, 110.324997, 'ROOM', 1]]
    native = [[40.649999, 65.382, 'A0000', 0], [97.042, 110.325, 'ROOM', 1]]
    assert legacy != native                      # exact comparison flags every page
    assert pdfdoc._agree(native, legacy)
    assert not pdfdoc._agree([[40.7, 65.382, 'A0000', 0], native[1]], legacy)   # 0.05 pt apart
    assert not pdfdoc._agree([[40.649999, 65.382, 'A0001', 0], native[1]], legacy)
    assert not pdfdoc._agree(native[:1], legacy)


def test_shadow_words_on_a_real_page_log_nothing(caplog):
    import logging
    with pdfdoc.open_pdf(FRAME_FILES[0], engine='shadow') as doc:
        pdfdoc.words(doc[0])
    with caplog.at_level(logging.WARNING, logger='pdfdoc'):
        pdfdoc._SHADOW_POOL.submit(lambda: None).result(timeout=10)
    assert 'difference' not in caplog.text and 'error' not in caplog.text


def test_shadow_queue_full_notices_are_rate_limited(caplog, monkeypatch):
    import logging
    from types import SimpleNamespace
    monkeypatch.setattr(pdfdoc, '_DROP_STATE', {'count': 0, 'last': 0.0})
    page = SimpleNamespace(number=0)
    with caplog.at_level(logging.WARNING, logger='pdfdoc'):
        for k in range(1500):
            pdfdoc._note_dropped(page, 'text.words', now=100.0 + k * 0.001)
        assert caplog.text.count('queue full') == 1
        pdfdoc._note_dropped(page, 'text.words', now=100.0 + pdfdoc.DROP_LOG_SECONDS + 1)
    assert caplog.text.count('queue full') == 2 and 'skipped 1500' in caplog.text


def test_invalid_engine_and_closed_document_are_explicit(monkeypatch):
    monkeypatch.setenv('OTP_PDF_ENGINE', 'typo')
    with pytest.raises(ValueError, match='OTP_PDF_ENGINE'):
        pdfdoc.open_pdf(FRAME_FILES[0])


def test_shadow_returns_legacy_values_and_logs_only_metadata(caplog):
    import logging
    # The document lock holds background native work until foreground close.
    with pdfdoc.open_pdf(FRAME_FILES[0], engine='shadow') as doc:
        page = doc[0]
        assert pdfdoc.words(page) == page.legacy.get_text('words')
        assert pdfdoc.render(page).size == (266, 156)
    # Fence queued operations without sharing native pages across threads.
    with caplog.at_level(logging.WARNING, logger='pdfdoc'):
        pdfdoc._SHADOW_POOL.submit(lambda: None).result(timeout=10)
    assert 'ROOM' not in caplog.text
    assert 'FINISH' not in caplog.text
    assert str(FRAME_FILES[0]) not in caplog.text


@pytest.mark.parametrize('path', FRAME_FILES, ids=lambda p: p.stem)
def test_search_substrings_and_crop_keep_legacy_hit_boxes(path):
    old = json.loads((ROOT / 'baseline/documents' / path.name / 'pages.json').read_text())['pages'][0]
    with pdfdoc.open_pdf(path, engine='pdfium') as doc:
        for kind, clip in [('search', None), ('clipped_search', [v * .5 for v in doc[0].unrotated])]:
            for needle, hits in old[kind].items():
                found = pdfdoc.search(doc[0], needle, clip=clip)
                assert len(found) == len(hits)
                for a, b in zip(found, hits):
                    assert tuple(a) == pytest.approx(b, abs=.5)


def _same_within(a, b, tol):
    """Deep equality where numbers may differ by tol and everything else is exact."""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same_within(a[k], b[k], tol) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_same_within(x, y, tol) for x, y in zip(a, b))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        return abs(a - b) <= tol
    return a == b


def test_engine_switch_isolates_persisted_sheet_reads(tmp_path, monkeypatch):
    import sheet_index
    monkeypatch.setenv('OTP_PDF_ENGINE', 'pymupdf')
    old = sheet_index._cache_path(tmp_path, 'abc')
    monkeypatch.setenv('OTP_PDF_ENGINE', 'shadow')
    assert sheet_index._cache_path(tmp_path, 'abc') == old
    monkeypatch.setenv('OTP_PDF_ENGINE', 'pdfium')
    assert sheet_index._cache_path(tmp_path, 'abc') != old
    assert sheet_index._cache_path(tmp_path, 'abc').name == 'abc.v6.pdfium.json'


@pytest.mark.parametrize('gap,same_line', [(.7, True), (.9, False), (1.4, False)])
@pytest.mark.parametrize('rotation', [0, 90, 180, 270])
def test_inferred_spaces_keep_recorded_legacy_column_boundaries(gap, same_line, rotation):
    from pdf_fixtures import Document
    fixture = Document()
    page = fixture.new_page(width=600, height=800)
    page.set_rotation(rotation)
    page.insert_text((100, 100), 'LABEL:', fontsize=27)
    page.insert_text((100 + pdfdoc.string_width('LABEL:', 27) + 27*gap, 101.377), 'X123', fontsize=27)
    # Clean-room baseline from the legacy reader: inferred gaps beyond .8 em
    # start a new line, while actual repeated space characters stay together.
    with pdfdoc.open_pdf(fixture.tobytes(), engine='pdfium') as doc:
        a, b = pdfdoc.words(doc[0])
        assert (a[5:7] == b[5:7]) == same_line


@pytest.mark.parametrize('rotation', [0, 90, 180, 270])
def test_rectangular_text_clip_excludes_invisible_footer_words(rotation):
    from pdf_fixtures import Document
    fixture = Document()
    page = fixture.new_page(width=600, height=800)
    page.set_rotation(rotation)
    page.set_contents(b'q 300 200 120 40 re W n BT /helv 12 Tf '
                      b'1 0 0 1 310 210 Tm (INSIDE) Tj '
                      b'1 0 0 1 310 150 Tm (HIDDEN) Tj ET Q')
    with pdfdoc.open_pdf(fixture.tobytes(), engine='pdfium') as doc:
        assert [w[4] for w in pdfdoc.words(doc[0])] == ['INSIDE']
        assert pdfdoc.search(doc[0], 'HIDDEN') == []


@pytest.mark.parametrize('content', [
    b'1 2 m 3 4 l S /OC /Layer#201 BDC 1 2 3 4 re f EMC',
    b'(S \\( hi \\) (nested)) Tj [1 (q) << /OCGs [] >>] TJ <534D43> Tj',
    b'/OC << /Type /OCMD /OCGs [] /P /AnyOn /Visible true /Missing null >> BDC true false null /Tag DP EMC',
    b'BI /W 1 /H 1 /BPC 8 /CS /RGB ID \x00\x01\x02\nEI 1 2 m 3 4 l S',
    b'1 2% comment containing fake paint: S BDC\n m 3 4 l S',
    b'/OC /Layer#C3#A9 BDC 1 2 m 3 4 l S EMC /Layer\xc3\xa9 Do',
])
def test_fast_structure_parser_preserves_nested_objects_and_inline_images(content):
    from pypdf.generic import BooleanObject, ContentStream, DecodedStreamObject, NullObject
    stream = DecodedStreamObject()
    stream.set_data(content)
    def semantic(value):
        # pypdf booleans/null compare by object identity, not parsed value.
        if isinstance(value, BooleanObject):
            return value.value
        if isinstance(value, NullObject):
            return None
        if isinstance(value, dict):
            return {k: semantic(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [semantic(v) for v in value]
        return value
    assert semantic(list(pdfdoc._structural_operations(stream, None))) == semantic(ContentStream(stream, None).operations)


@pytest.mark.parametrize('rotation', [0, 90, 180, 270])
def test_source_font_advances_exclude_substituted_glyph_overhang(rotation):
    import io
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import ArrayObject, NameObject, NumberObject
    from pdf_fixtures import Document
    fixture = Document()
    page = fixture.new_page(width=600, height=800)
    page.set_rotation(rotation)
    page.insert_text((100, 100), 'rj,', fontsize=12)
    reader = PdfReader(io.BytesIO(fixture.tobytes()))
    font = reader.pages[0]['/Resources']['/Font']['/helv']
    font[NameObject('/BaseFont')] = NameObject('/ArialNarrow')
    font[NameObject('/Subtype')] = NameObject('/TrueType')
    font[NameObject('/FirstChar')] = NumberObject(32)
    font[NameObject('/LastChar')] = NumberObject(126)
    advances = [500] * 95
    for code, width in ((114,273), (106,228), (44,228)):
        advances[code-32] = width
    font[NameObject('/Widths')] = ArrayObject(map(NumberObject, advances))
    writer = PdfWriter()
    writer.add_page(reader.pages[0])
    data = io.BytesIO()
    writer.write(data)
    with pdfdoc.open_pdf(data.getvalue(), engine='pdfium') as doc:
        word, = pdfdoc.words(doc[0])
        # Recorded legacy logical box: starts at the source origin and ends
        # after its three PDF advances, regardless of replacement ink bounds.
        assert word[0] == pytest.approx(100, abs=1e-6)
        assert word[2] == pytest.approx(108.74800109863281, abs=1e-6)
        assert word[4] == 'rj,'


@pytest.mark.parametrize('path', sorted((ROOT / 'corpus').glob('*.pdf')), ids=lambda p: p.stem)
def test_owned_path_geometry_and_cad_attribution(path):
    """Compare the caller schema, including SHX appearances and all four rotations."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    from pdf_parity import serial, reader_match
    expected = json.loads((ROOT / 'baseline/documents' / path.name / 'pages.json').read_text())['pages']
    with pdfdoc.open_pdf(path, engine='pdfium') as doc:
        for i, old in enumerate(expected):
            rows = pdfdoc.drawings(doc[i])
            actual = serial([{key: row.get(key) for key in ('type','items','width','closePath')} for row in rows])
            assert reader_match('drawings', old['drawings'], actual, .25)
            assert pdfdoc.drawing_layers(doc[i], rows) == old['layers']


@pytest.mark.parametrize('rotation', [0,90,180,270])
def test_path_closures_quads_and_collapsed_curves(rotation):
    from pdf_fixtures import Document
    fixture = Document()
    page = fixture.new_page(width=200,height=200)
    page.set_rotation(rotation)
    page.set_contents(b"1 w 10 10 m 20 12 l 22 30 l 12 28 l 10 10 l h B* "
                      b"50 50 m 60 50 l 60 50 60 50 60 50 c 70 50 l S "
                      b"90 90 m 100 90 l 100 100 l 90 100 l 90 90 l h "
                      b"110 110 m 120 110 l 120 120 l 110 120 l 110 110 l h f")
    with pdfdoc.open_pdf(fixture.tobytes(),engine='pdfium') as doc:
        rows = pdfdoc.drawings(doc[0])
        assert [r['type'] for r in rows] == ['f','s','s','f']
        assert [i[0] for i in rows[0]['items']] == ['l']*4
        quad = rows[1]['items'][0][1]
        assert tuple(quad.ul) == (10,190)
        assert tuple(quad.ll) == (20,188)
        assert [i[0] for i in rows[2]['items']] == ['l','l']
        assert [i[0] for i in rows[3]['items']] == ['l']*8


@pytest.mark.parametrize('path', FRAME_FILES, ids=lambda p:p.stem)
def test_writer_api_frame_keeps_recorded_crop_rotation_and_userunit_quirks(path):
    expected=json.loads((ROOT/'writer-transforms.json').read_text())[path.name]
    with pdfdoc.open_pdf(path,engine='pdfium') as doc:
        assert tuple(pdfdoc._drawing_transform(doc[0]))==pytest.approx(expected,abs=1e-6)


@pytest.mark.parametrize('rotation',[0,90,180,270])
def test_optional_overlay_layers_render_and_attribute_without_native_object_leaks(rotation):
    with pdfdoc.new_pdf(engine='pdfium') as doc:
        wall=doc.add_ocg('A-WALL',on=True)
        hidden=doc.add_ocg('A-HIDDEN',on=False)
        page=doc.new_page(width=160,height=100)
        page.draw_line((10,20),(150,20),width=2,oc=wall)
        page.draw_line((10,40),(150,40),width=2,oc=hidden)
        page.set_rotation(rotation)
        data=doc.tobytes()
    with pdfdoc.open_pdf(data,engine='pdfium') as doc:
        rows=pdfdoc.drawings(doc[0])
        assert len(rows)==1
        assert pdfdoc.drawing_layers(doc[0],rows)==['A-WALL']
        image=pdfdoc.render(doc[0])
        assert image.size==((100,160) if rotation in (90,270) else (160,100))


def test_writer_shadow_replays_copy_shapes_and_text_with_private_logging(caplog):
    import logging
    with caplog.at_level(logging.WARNING,logger='pdfdoc'):
        with pdfdoc.open_pdf(FRAME_FILES[0],engine='shadow') as source:
            with pdfdoc.new_pdf(engine='shadow') as doc:
                doc.insert_pdf(source)
                page=doc[0]
                shape=page.new_shape()
                shape.draw_line((10,10),(30,10))
                shape.finish(width=1,closePath=False)
                shape.commit()
                page.insert_text((15,35),'PRIVATE WRITER CONTENT')
                data=doc.tobytes()
        pdfdoc._SHADOW_POOL.submit(lambda:None).result(timeout=20)
    assert data.startswith(b'%PDF-')
    assert 'PRIVATE WRITER CONTENT' not in caplog.text
    assert 'error' not in caplog.text


@pytest.mark.parametrize('engine', ['pymupdf', 'shadow'])
def test_served_legacy_render_is_byte_identical_to_pymupdf(engine):
    """The default engine must hand back PyMuPDF's own PNG bytes, not a pixel-equal PIL re-encode."""
    fitz = pdfdoc.legacy_engine()
    path = FRAME_FILES[0]
    with fitz.open(path) as old:
        page = old[0]
        clip = fitz.Rect(10, 10, page.rect.width * .6, page.rect.height * .6)
        want = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), clip=clip).tobytes('png')
        whole = page.get_pixmap(matrix=fitz.Matrix(.5, .5)).tobytes('png')
    with pdfdoc.open_pdf(path, engine=engine) as doc:
        page = doc[0]
        got = page.get_pixmap(matrix=pdfdoc.Matrix(1.5, 1.5), clip=pdfdoc.Rect(*clip)).tobytes('png')
        assert got == want
        assert page.get_pixmap(matrix=pdfdoc.Matrix(.5, .5)).tobytes('png') == whole
    if engine == 'shadow':  # fence queued comparisons once this thread has released the document lock
        pdfdoc._SHADOW_POOL.submit(lambda: None).result(timeout=60)


def _ocg_fixture_pdf():
    fitz = pdfdoc.legacy_engine()
    doc = fitz.open()
    page = doc.new_page(width=400, height=400)
    walls, off = doc.add_ocg('A-WALL', on=True), doc.add_ocg('A-HIDE', on=False)
    both = doc.set_ocmd(ocgs=[walls, off], policy='AnyOn')
    for i in range(6):
        page.draw_line((10, 10 + i * 20), (300, 10 + i * 20), width=1, oc=walls)
    page.draw_rect(fitz.Rect(20, 200, 120, 300), width=1, oc=off)
    page.draw_line((10, 350), (300, 350), width=1, oc=both)
    page.draw_line((10, 370), (300, 370), width=1)
    src = fitz.open()
    sp = src.new_page(width=100, height=100)
    sp.draw_line((0, 0), (90, 90), width=1)
    page.show_pdf_page(fitz.Rect(250, 200, 350, 300), src, 0, oc=walls)
    data = doc.tobytes()
    doc.close()
    return data


def test_fast_layer_scan_matches_the_full_walk_and_falls_back_on_unmodelled_syntax():
    """The cold-read fast path must answer exactly what the full content walk answers."""
    paths = [FRAME_FILES[0], *sorted((ROOT / 'corpus').glob('*.pdf'))[:6]]
    sources = [p.read_bytes() for p in paths] + [_ocg_fixture_pdf()]
    checked = 0
    for data in sources:
        with pdfdoc.open_pdf(data, engine='pymupdf') as doc:
            for page in doc:
                full = [(e['kind'], e['layer']) for e in pdfdoc._path_events(page) if e['visible']]
                try:
                    fast = pdfdoc._fast_layer_events(page)
                except pdfdoc._NeedsFullParse:
                    continue
                assert fast == full
                checked += 1
    assert checked >= 7
    # layers_only (what ocwalk asks for) agrees whichever parser served it
    with pdfdoc.open_pdf(_ocg_fixture_pdf(), engine='pymupdf') as doc:
        got = [(e['kind'], e['layer']) for e in pdfdoc._path_events(doc[0], layers_only=True)]
        assert got == [(e['kind'], e['layer']) for e in pdfdoc._path_events(doc[0]) if e['visible']]
        assert 'A-WALL' in {layer for _, layer in got}


def _drawn(rows):
    """Every key of every drawing row, points and rectangles as plain numbers."""
    def plain(v):
        if isinstance(v, (list, tuple)):
            return [plain(x) for x in v]
        if isinstance(v, dict):
            return {k: plain(x) for k, x in v.items()}
        if hasattr(v, 'x0') and hasattr(v, 'y1'):
            return ('R', v.x0, v.y0, v.x1, v.y1)
        if hasattr(v, 'ul') and hasattr(v, 'lr'):
            return ('Q', *[plain(getattr(v, k)) for k in ('ul', 'ur', 'll', 'lr')])
        if hasattr(v, 'x') and hasattr(v, 'y'):
            return ('P', v.x, v.y)
        return v
    return plain(rows)


def test_the_paint_only_walk_gives_the_drawings_the_full_walk_gives():
    """A page's drawings (extended=False, what the door, wall and symbol readers share) walk the content stream for its paint
    events only, mapping a point only where it is compared or kept: on a large sheet the full walk spent about half the parse
    mapping points no reader of these drawings looks at. Every key of every row is what the full walk gives: Set E A100 (the
    existing wing drawn one stroke per path), A401 (dashed fixtures and clearances) and SET04 A102 (a Revit export)."""
    import demo_set
    demo = demo_set.require()
    a102 = Path(__file__).parent / 'fixtures' / 'campaign' / 'set04-a102.pdf'
    private_fixture(a102)
    for path, n in ((demo, 11), (demo, 18), (a102, 0)):
        with pdfdoc.open_pdf(path) as doc:
            page = doc[n]
            fast = _drawn(page.get_drawings(extended=False, styles=True))
            assert hasattr(page, '_paint_events') and not hasattr(page, '_appearance_events')
        with pdfdoc.open_pdf(path) as doc:
            page = doc[n]
            pdfdoc._path_events(page, include_annots=True)          # the full walk, as the extended readers leave it on the page
            full = _drawn(page.get_drawings(extended=False, styles=True))
        assert fast == full and len(fast) > 1000, (path.name, n)


def test_forms_nested_thirteen_deep_are_read_as_pdfium_draws_them():
    """A CAD export (corpus 043, a VA air-handler set) nests its sheet in forms 13 deep; the walks stopped at 8 as if the content
    ran away and the sheet read nothing. Forms nest to FORM_DEPTH_MAX now, a form inside itself is skipped, and each level's
    line is read where PDFium draws it."""
    import io
    from pypdf import PdfWriter
    from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject
    writer = PdfWriter()
    page = writer.add_blank_page(200, 200)
    inner = None
    for level in range(13, -1, -1):
        form = DecodedStreamObject()
        form.set_data(f'{level} {level} m {level + 50} {level} l S'.encode() + (b' /F Do' if inner is not None else b''))
        form.update({NameObject('/Type'): NameObject('/XObject'), NameObject('/Subtype'): NameObject('/Form'),
                     NameObject('/BBox'): ArrayObject([FloatObject(0), FloatObject(0), FloatObject(200), FloatObject(200)])})
        if inner is not None:
            form[NameObject('/Resources')] = DictionaryObject({NameObject('/XObject'): DictionaryObject({NameObject('/F'): inner})})
        inner = writer._add_object(form)
    content = DecodedStreamObject()
    content.set_data(b'/F Do')
    page[NameObject('/Contents')] = writer._add_object(content)
    page[NameObject('/Resources')] = DictionaryObject({NameObject('/XObject'): DictionaryObject({NameObject('/F'): inner})})
    buf = io.BytesIO()
    writer.write(buf)
    with pdfdoc.open_pdf(buf.getvalue(), engine='pdfium') as doc:
        rows = doc[0].get_drawings(extended=False, styles=True)
        assert len(rows) == 14
        assert len([e for e in pdfdoc._path_events(doc[0], include_annots=True) if e['kind'] == 'paint']) == 14
        assert len(pdfdoc._fast_layer_events(doc[0])) == 14


def test_fast_layer_scan_refuses_inline_dictionaries_and_nested_strings():
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, NameObject
    for body in (b'/OC <</Type /OCMD>> BDC 0 0 m 10 10 l S EMC', b'BT (a (b) c) Tj ET 0 0 m 5 5 l S'):
        writer = PdfWriter()
        page = writer.add_blank_page(100, 100)
        stream = DecodedStreamObject()
        stream.set_data(body)
        page[NameObject('/Contents')] = writer._add_object(stream)
        import io
        buf = io.BytesIO()
        writer.write(buf)
        with pdfdoc.open_pdf(buf.getvalue(), engine='pymupdf') as doc:
            with pytest.raises(pdfdoc._NeedsFullParse):
                pdfdoc._fast_layer_events(doc[0])
            assert any(e['kind'] == 'paint' for e in pdfdoc._path_events(doc[0], layers_only=True))


@pytest.mark.parametrize('engine', ['pymupdf', 'shadow'])
def test_served_legacy_text_width_is_pymupdfs_own(engine, monkeypatch):
    """Label positions come from this width; the AFM figure differs in the 6th decimal and changes export bytes."""
    fitz = pdfdoc.legacy_engine()
    monkeypatch.setenv('OTP_PDF_ENGINE', engine)
    for text, font in [('Ceramic tile LVT-1 539.94 SF', 'helv'), ('FLOOR PLAN A-101', 'hebo'), ('Qé—x', 'helv')]:
        for size in (6.5, 7, 9.5, 11):
            assert pdfdoc.get_text_length(text, font, size) == fitz.get_text_length(text, fontname=font, fontsize=size)


def _visual_segments(page):
    """Every stroked segment in the visual frame, as the door/wall/linear readers expand them."""
    out = []
    for row in pdfdoc.drawings(page):
        for item in row['items']:
            if item[0] == 'l':
                out.append((item[1], item[2]))
            elif item[0] in ('re', 'qu'):
                shape = item[1]
                c = ([shape.ul, shape.ur, shape.lr, shape.ll] if item[0] == 'qu' else
                     [pdfdoc.Point(shape.x0, shape.y0), pdfdoc.Point(shape.x1, shape.y0),
                      pdfdoc.Point(shape.x1, shape.y1), pdfdoc.Point(shape.x0, shape.y1)])
                out += [(c[i], c[(i + 1) % 4]) for i in range(4)]
    m = page.rotation_matrix if page.rotation else None
    return [tuple(pdfdoc.Point(*p) * m if m is not None else pdfdoc.Point(*p) for p in seg) for seg in out]


@pytest.mark.parametrize('rotation', [0, 90, 180, 270])
def test_rotated_userunit_sheet_reads_all_linework_inside_the_page(rotation):
    """/Rotate turns about the UserUnit-scaled box. Turning about the unscaled box put rotated linework of a
    UserUnit 1.75 sheet outside the page (4, 1 and 7 of 16 segments inside at 90/180/270)."""
    with pdfdoc.open_pdf(ROOT / f'projects/pdf-frame-{rotation}/source/frame.pdf', engine='pdfium') as doc:
        page = doc[0]
        assert page.unit == 1.75 and page.rotation == rotation
        segments, rect = _visual_segments(page), page.rect
        inside = [s for s in segments if all(rect.x0 - 1e-3 <= p.x <= rect.x1 + 1e-3 and
                                             rect.y0 - 1e-3 <= p.y <= rect.y1 + 1e-3 for p in s)]
        assert (len(inside), len(segments)) == (16, 16)


@pytest.mark.parametrize('rotation', [90, 180, 270])
def test_rotated_userunit_sheet_text_sits_where_the_turned_page_prints_it(rotation, monkeypatch):
    """Sheet text boxes on a turned UserUnit 1.75 sheet are the upright sheet's boxes turned with it (they sat
    at the unscaled box's corner before, e.g. ROOM 101 at x 0.38 instead of 0.81 on the 90° sheet)."""
    import sheet_image
    monkeypatch.setenv('OTP_PDF_ENGINE', 'pdfium')
    read = lambda r: sheet_image.extract_sheet_text(ROOT / f'projects/pdf-frame-{r}/source', 'frame.pdf')['lines']
    turn = {90: lambda x0, y0, x1, y1: (1 - y1, x0, 1 - y0, x1),
            180: lambda x0, y0, x1, y1: (1 - x1, 1 - y1, 1 - x0, 1 - y0),
            270: lambda x0, y0, x1, y1: (y0, 1 - x1, y1, 1 - x0)}[rotation]
    upright, turned = read(0), read(rotation)
    assert len(upright) == len(turned) == 2
    words = lambda line: tuple(sorted(line['text'].split()))
    turned = {words(line): line for line in turned}
    for a in upright:
        assert turned[words(a)]['bbox'] == pytest.approx(turn(*a['bbox']), abs=2e-3)


@pytest.mark.parametrize('path', [p for p in FRAME_FILES if p.stem.startswith('frame-unit-')], ids=lambda p: p.stem)
def test_both_engines_serve_the_same_frame_on_userunit_sheets(path):
    """The frame is structural PDF metadata: PyMuPDF and PDFium report the same turn about the UserUnit-scaled box."""
    pytest.importorskip('fitz')
    frames = {}
    for engine in ('pymupdf', 'pdfium'):
        with pdfdoc.open_pdf(path, engine=engine) as doc:
            page = doc[0]
            frames[engine] = {name: tuple(read(page)) for name, read in [
                ('rect', pdfdoc.page_rect), ('unrotated', pdfdoc.unrotated_rect),
                ('rotation_matrix', pdfdoc.rotation_matrix), ('derotation_matrix', pdfdoc.derotation_matrix)]}
    for name, value in frames['pdfium'].items():
        assert frames['pymupdf'][name] == pytest.approx(value, abs=1e-6), name


def test_derived_base_and_symbol_sweep_are_the_same_at_every_rotation(tmp_path):
    """The pdf-frame sheets are one drawing turned 0/90/180/270. With the room rings turned with the sheet, the
    derived base (its line/door/open cuts and total) and the symbol sweep read the same at every rotation."""
    import os
    import shutil
    import subprocess
    from reading.settings import ENGINE_VARIABLES
    root = Path(__file__).resolve().parents[2]
    turn = {0: lambda x, y: (x, y), 90: lambda x, y: (1 - y, x), 180: lambda x, y: (1 - x, 1 - y),
            270: lambda x, y: (y, 1 - x)}
    upright = json.loads((ROOT / 'projects/pdf-frame-0/takeoff_canvas/annotations.json').read_text())['shapes']
    projects = tmp_path / 'projects'
    for r in turn:
        shutil.copytree(ROOT / f'projects/pdf-frame-{r}', projects / f'pdf-frame-{r}')
        path = projects / f'pdf-frame-{r}/takeoff_canvas/annotations.json'
        ann = json.loads(path.read_text())
        for shape, ref in zip(ann['shapes'], upright):
            shape['verts_norm'] = [list(turn[r](x, y)) for x, y in ref['verts_norm']]
            shape['computed'] = ref['computed']          # the same physical ring
        path.write_text(json.dumps(ann))
    env = {**os.environ, **{name: 'off' for name in ENGINE_VARIABLES.values()}, 'OTP_PDF_ENGINE': 'pdfium'}
    subprocess.run([sys.executable, str(root / 'scripts/pdf_parity_projects.py'), 'record', str(projects),
                    str(tmp_path / 'out'), '--as-of', '2026-10-13'], check=True, env=env, capture_output=True)
    read = lambda r: json.loads((tmp_path / f'out/pdf-frame-{r}/state.json').read_text())['cases']
    keys = ('gross_lf', 'net_lf', 'line_lf', 'door_lf', 'open_lf', 'skipped_open_lf', 'outside_lf')
    base = {r: {k: read(r)['derived-base']['rooms'][0].get(k) for k in keys} | {'total': read(r)['derived-base']['total_lf']}
            for r in turn}
    sweep = {r: (read(r)['symbol-counts']['seed']['segments'],
                 read(r)['symbol-counts']['sheets'][0]['candidates']['considered']) for r in turn}
    for r in (90, 180, 270):
        assert base[r] == pytest.approx(base[0], abs=0.15), r
        assert sweep[r] == sweep[0], r
