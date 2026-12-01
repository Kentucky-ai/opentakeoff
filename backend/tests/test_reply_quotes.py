"""The quote check (reply_checks.quote_check): a phrase the reply quotes as the set's words that no indexed text prints.
Fictional fixtures only."""
import reply_checks as rc


def _corpus(monkeypatch, *lines):
    monkeypatch.setattr(rc, "_project_corpus", lambda pid, d=None: "|".join(rc._glued(x) for x in lines))


def test_an_invented_quote_is_found_and_a_printed_one_is_not(monkeypatch):
    _corpus(monkeypatch, "PROVIDE 2 LAYERS 5/8\" TYPE X GYP. BD. EACH SIDE", "WALL TYPE W3")
    reply = ('A-501 reads "PROVIDE 2 LAYERS 5/8 TYPE X GYP. BD. EACH SIDE", and one sheet prints "STANDING SEAM '
             'COPPER ROOFING" for the canopy.')
    got = rc.quote_check(reply, "p")
    assert [g["missing"] for g in got] == [["STANDING SEAM COPPER ROOFING"]]


def test_two_unrelated_lines_are_never_one_quote(monkeypatch):
    _corpus(monkeypatch, "SHEET METAL", "ROOFING")
    assert rc.quote_check('The sheet prints "SHEET METAL ROOFING".', "p")


def test_inch_marks_scare_quotes_table_pieces_and_misreadings_are_not_flagged(monkeypatch):
    _corpus(monkeypatch, "TOILET PAPER DISPENSER", "BOBRICK", "B-3888", "5. CONTRACTOR TO COORDINATE ALL UTILITY WORK")
    for reply in ('Mount at 48" AFF to bottom, 6\'-0" max.',
                  'Treat "no heater scheduled" as what the readable record shows.',
                  'The row reads "Toilet paper Dispenser · BOBRICK · B-3888".',
                  'Note S reads "S. CONTRACTOR TO COORDINATE ALL UTILITY WORK".'):
        assert rc.quote_check(reply, "p") == [], reply


def test_a_quote_from_this_turns_results_or_the_question_passes(monkeypatch):
    _corpus(monkeypatch, "UNRELATED")
    assert rc.quote_check('The result says "MAXIMUM 2 PIPES PER CONDUIT".', "p",
                          [{"text": "MAXIMUM 2 PIPES PER / CONDUIT"}]) == []
    assert rc.quote_check('You asked about "the sleeper detail at the gym".', "p",
                          question="the sleeper detail at the gym") == []


def test_a_sheet_image_look_skips_the_check_and_an_unfound_quote_is_labelled(monkeypatch):
    _corpus(monkeypatch, "UNRELATED")
    reply = 'C4.00 prints "CONSTRUCTION EXIT TYPE 2, 50 FT MINIMUM".'
    assert rc.source_check(reply, None, (), looked=True)["quotes"] == []
    res = rc.source_check(reply, "p", ())
    assert res["found"] and res["quotes"]
    assert rc.QUOTE_LABEL in rc.source_replace(reply, res)
