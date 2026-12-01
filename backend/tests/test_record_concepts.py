"""Construction concept vocabulary and counts from callout text (2026-10-28).

A question in the estimator's words ("freeze protection", "backflow", "cleanouts") is searched with the spellings the
drawings print (HEAT TRACE / HEAT TAPE…, RPZ / DCVA…, CO / FCO…) as OR alternatives for the concept only, with the
expansion stated; the relevance gate and the absence verifier use the same subject. "How many new <item>" reads the
callouts that state it (a printed quantity, one callout per station) before tags, new apart from existing, each
instance with its station and sheets. Fictional fixtures (tests/test_project_record.py plus in-test page lines); no
customer data."""
import gzip
import json

from tests.test_project_record import SHA, project  # noqa: F401 - the fixture


def _add_blocks(d, blocks_by_page: dict):
    """Append printed callout blocks to the fixture's indexed pages: page number -> [[line, line…] (linked top to
    bottom, as the plan index links a callout's lines), …], each block at its own place on the sheet."""
    path = d / "index" / "pages" / f"{SHA}.v1.json.gz"
    doc = json.loads(gzip.decompress(path.read_bytes()))
    for p in doc["pages"]:
        for b, block in enumerate(blocks_by_page.get(p["page"], ())):
            first = len(p["lines"])
            for k, text in enumerate(block):
                i = len(p["items"])
                x, y = .1 + (b % 6) * .14, .1 + (b // 6) * .2 + k * .012
                p["items"].append([text, x * 1000, y * 1000, (x + .1) * 1000, (y + .01) * 1000])
                nxt = first + k + 1 if k + 1 < len(block) else -1
                p["lines"].append([text, [[i, 0, len(text)]], nxt])
    path.write_bytes(gzip.compress(json.dumps(doc).encode()))


# ── the concept map ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_concept_map_names_the_trade_spellings_of_the_estimators_words():
    from project_record import concepts
    got = {x["concept"]: x for x in concepts.find("what freeze protection is on the piping and is a backflow preventer "
                                                  "required; where are the cleanouts")}
    assert {"freeze protection", "backflow preventer", "cleanout"} <= set(got)
    assert {"HEAT TRACE", "HEAT TAPE", "SELF-REGULATING CABLE"} <= set(got["freeze protection"]["printed"])
    assert {"RPZ", "DCVA"} <= set(got["backflow preventer"]["printed"])
    assert {"CO", "FCO", "WCO"} <= set(got["cleanout"]["printed"])
    # the longest spelling wins over the shorter concept inside it; a printed form is not an ask form
    assert [x["concept"] for x in concepts.find("how many fire extinguisher cabinets")] == ["fire extinguisher cabinet"]
    assert [x["concept"] for x in concepts.find("what pipe insulation is used")] == ["pipe insulation"]
    assert concepts.find("how many exits does the building need") == []
    assert len(concepts.CONCEPTS) >= 100 and len({c[1] for c in concepts.CONCEPTS}) >= 15     # every CSI division


def test_a_concept_is_one_subject_term_whose_printed_spellings_are_alternatives_for_it_only():
    from agent_v2 import record, textsearch
    s = record.subject_terms("What freeze protection is required for the exposed attic piping?")
    assert "freeze protection" in s["words"] and "freeze" not in s["words"] and "attic" in s["words"]
    assert "HEAT TAPE" in s["aliases"]["freeze protection"]
    terms = textsearch.compile_terms(s)
    hits = {t for _k, t in textsearch._hits("PROVIDE SELF-REGULATING CABLES ON ALL WATER PIPING", terms)}
    assert "freeze protection" in hits and "attic" not in hits          # the alias stands for the concept only
    assert not textsearch.qualifies([("common", "piping")], s)
    # an abbreviation only whole: never a sheet number's prefix or a valve's OS&Y
    assert not textsearch.alias_rx("CO").search("SEE SHEET CO-101") and textsearch.alias_rx("CO").search("NEW CO AT WALL")
    assert not textsearch.alias_rx("OS").search("OS&Y GATE VALVE")
    assert textsearch.alias_rx("HEAT TRACE").search("HEAT TRACED PIPING")


def test_the_full_text_search_finds_the_printed_spelling_and_says_what_it_searched(project):   # noqa: F811
    from agent_v2 import record
    pid, d = project
    _add_blocks(d, {1: [["ALL EXPOSED DOMESTIC WATER PIPING SHALL RECEIVE HEAT TAPE AND INSULATION"]]})
    q = "What freeze protection is required for the exposed water piping?"
    res = record.text_facts(pid, q)
    ts = res["text_search"]
    assert ts["passages"] and "HEAT TAPE" in ts["passages"][0]["text"]
    assert ts["expanded"][0]["term"] == "freeze protection" and "HEAT TRACE" in ts["expanded"][0]["searched"]
    note = record.handoff_note("text_search", q, res, record.classify(q), None)
    assert "for freeze protection" in note and "HEAT TRACE" in note


def test_nothing_printed_for_a_concept_says_every_spelling_searched(project):   # noqa: F811
    from agent_v2 import record
    pid, _ = project
    res = record.text_facts(pid, "Is there any fire stopping at the rated walls?")
    assert res["status"] == "not_in_record"
    assert "FIRESTOP" in res["say"] and "for fire stopping" in res["say"]


def test_the_absence_verifier_expands_the_concept_and_contradicts_the_claim(project):   # noqa: F811
    import reply_checks
    pid, d = project
    _add_blocks(d, {1: [["HEAT TRACE ALL WATER PIPING IN THE UNHEATED ATTIC"]]})
    res = reply_checks.check_absence("The drawings do not show any freeze protection for the piping.", pid,
                                     project_dir=d)
    entry = res["checked"][0]
    assert entry["decision"] == "contradicted"
    assert entry["expanded"] and entry["expanded"][0]["concept"] == "freeze protection"


# ── counts from callout text ─────────────────────────────────────────────────────────────────────────────────────────

_PLAN = [["STA. 10+00.00", "INSTALL 1 - SANITARY MANHOLE", "RIM = 930.10"],
         ["STA. 12+50.00", "INSTALL 1 - SANITARY MANHOLE", "RIM = 931.40"],
         ["STA. 14+00.00", "TAP EXISTING SANITARY MANHOLE", "RECONSTRUCT INVERT"],
         ["EXISTING SANITARY MANHOLE", "PROPOSED SANITARY MANHOLE", "PROPOSED STORM INLET"],      # a legend
         ["MANHOLE COVER AND FRAME", "HEAVY TRAFFIC OR EQUAL"],                                  # a part of it
         ["(3) NEW CATCH BASINS", "PER CITY STANDARD"],
         ["4 DOUBLE CLEANOUT", "NO SCALE"]]                                                      # a detail title
_PROFILE = [["STA 10+00.00", "INSTALL 1 - SANITARY MANHOLE"], ["STA 12+50.00", "INSTALL 1 - SANITARY MANHOLE"],
            ["SANITARY MANHOLE", "NO SCALE"]]


def test_a_callout_line_is_read_for_its_quantity_and_status():
    from project_record.callouts import read_callout

    def read(text, item):
        at = text.upper().index(item)
        return read_callout(text, (at, at + len(item)))
    two = read("(2) NEW SANITARY MANHOLES", "MANHOLES")
    assert two["qty"] == 2 and two["status"] == "new"
    assert read("CLEANOUT - 2 EA", "CLEANOUT")["qty"] == 2
    assert read("FLOOR DRAIN TYP OF 4", "DRAIN")["qty"] == 4
    assert read("TAP EXISTING SANITARY MANHOLE", "MANHOLE")["status"] == "existing"
    assert read("CONNECT NEW 8\" PVC TO EXISTING MANHOLE", "MANHOLE")["status"] == "existing"
    assert read("4'-0\" DIA. MANHOLE", "MANHOLE")["qty"] is None
    assert read("3 DOUBLE CLEANOUT", "CLEANOUT")["qty"] is None          # a detail number
    assert read("REMOVE EXISTING HYDRANT", "HYDRANT")["status"] == "existing"
    assert read("INSTALL TWO NEW BOLLARDS", "BOLLARDS")["qty"] == 2


def test_a_countable_item_in_the_trades_words_is_a_count_but_an_item_type_keeps_its_schedule():
    from agent_v2 import record
    for q in ("How many new manholes?", "how many cleanouts", "how many exit signs", "how many backflow preventers",
              "how many new fire hydrants are shown on C-101"):
        assert record.classify(q)["op"] == "count_facts", q
    for q in ("how many lintels", "how many signs", "how many doors"):
        assert record.classify(q)["op"] == "schedule_facts", q
