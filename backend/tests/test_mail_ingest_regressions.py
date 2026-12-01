"""One test per mail-ingestion bug found while measuring it (docs/mail-ingestion/REPORT.md, "Bugs found"). Fictional
mail only."""
import random

import pytest

from mail_ingest import classify, decide, text, when
from mailboxes import relevance
from mailcorpus import generator, mime, mutate, newsys


def _keep(subject, snippet, names=()):
    import kentucky_ai
    from unittest import mock
    with mock.patch.object(kentucky_ai, "require", lambda f: None):
        return relevance.is_job_mail({"subject": subject, "from": "a@gc.test", "snippet": snippet,
                                      "attachment_names": list(names)}, {"terms": [], "domains": set(), "own": ""})[0]


def test_bug1_scanned_and_agency_invites_pass_the_prefilter():
    # dropped before download: "Scan" + scan0001.pdf, and agency notices that only say IFB-/RFB-
    assert _keep("Scan", "Please open the attached document. It was scanned and sent to you", ["scan0001.pdf"])
    assert _keep("Fw: IFB-2027-595 Westfield Public Library Renovation", "See below.")
    assert _keep("FW: Fw: New Project Invitation: Riverside Hotel", "FYI")
    assert not _keep("Dinner Saturday?", "Bring the kids.")


def test_bug2_windows_writes_the_standard_offset_all_year():
    # "(UTC-06:00) Central Time (US & Canada)" in July is Central daylight time, not Eastern
    w = when.parse("7/14/2027 2:00 PM (UTC-06:00) Central Time (US & Canada)", state="TN")
    assert w.aware().isoformat() == "2027-07-14T14:00:00-05:00"


def test_bug3_two_letter_zone_words_are_not_states():
    w = when.parse("Hartford, CT on 12/8/2026 at 2 pm", zone_hint="America/New_York")
    assert w.zone == "America/New_York"


def test_bug4_a_reply_in_the_invite_thread_is_not_a_new_invite():
    v = text.build(subject="RE: ITB - Riverside Clinic", sender="pm@gc.test", text="Got it, thanks for confirming.",
                   in_reply_to="<x@gc.test>")
    assert classify.classify(v, in_thread=True).kind == "correspondence"


def test_bug5_a_project_number_with_a_dot_keeps_its_number():
    v = text.build(subject="ITB - Mill Pond Fire Station No. 9", sender="pm@gc.test",
                   text="Mill Pond Construction is also bidding Mill Pond Fire Station No. 9 at 1 Main St, Tulsa, OK.")
    from mail_ingest import fields
    assert fields.project_name(v, "Mill Pond Construction") == "Mill Pond Fire Station No. 9"


def test_bug6_genuine_file_shares_are_not_lookalikes():
    from mail_ingest import platforms
    for d in ("www.dropbox.com", "acme.box.com", "acme.sharefile.com", "docusign.net"):
        assert platforms.lookalike(d) == "", d
    assert platforms.lookalike("dropbox-secure.test") == "dropbox"


def test_bug7_a_typo_in_the_city_does_not_make_it_another_job():
    e = next(x for x in generator.generate("dev") if x["id"] == "dev-00014")
    m = mutate.mutate(e, "typos", random.Random(1))            # "Tampa" became "Tmapa"
    p = newsys.predict(m, mode="rules+ml")
    assert p["job"] == "J1" or p["ask"]


def test_bug8_an_authenticated_platform_notice_with_a_cut_link_is_not_phishing():
    v = text.build(subject="Invitation to Bid: Riverside Clinic", sender="ConstructConnect <bidinvites@isqft.com>",
                   text="View project: https://app.isqft.co", authenticated=True)
    assert classify.phishing(v) == ""


def test_bug9_a_forwarded_lure_is_still_a_lure():
    v = text.build(subject="Fwd: Invitation to Bid: Riverside Clinic - documents shared with you",
                   sender="Lou <lou@bluegrassfloor.test>", authenticated=True,
                   text="Can we bid this?\n\n---------- Forwarded message ---------\nFrom: Bids <x@gc-bids.test>\n"
                        "Date: Mon, 1 Feb 2027\nSubject: Invitation to Bid\nTo: e@b.test\n\nTo view the documents you "
                        "must verify your email account: https://gc-bids.test/login\nThis link expires in 24 hours.")
    assert classify.phishing(v)
    assert decide.decide(v, []).job is None


def test_bug10_an_invite_with_only_a_name_match_and_another_gc_is_asked():
    # same name, another GC, no place in the message: maybe another job of the same name elsewhere
    v = text.build(subject="ITB Bluebonnet Retail Shell Building", sender="pm@othergc.test", text="See attached.")
    jobs = [{"id": "p1", "name": "Bluebonnet Retail Shell Building", "project_number": "", "gc": "Ashgrove Builders",
             "gc_email": "e@ashgrove.test", "address": "1 Main St, Tulsa, OK", "refs": []}]
    d = decide.decide(v, jobs)
    assert d.ask or d.job == "p1"
    assert not (d.job == "new" and not d.ask)


def test_bug17_a_date_pushed_past_a_long_project_name_is_read():
    v = text.build(subject="Aspen Meadows Public Library Renovation: bid due date updated", sender="pm@gc.test",
                   text="Heads up - owner pushed Aspen Meadows Public Library Renovation and Site Improvements to "
                        "Tuesday, December 1, 2026 10:00 AM CST.")
    from mail_ingest import fields
    u = fields.update(v, None, "TX")
    assert u["due"].aware().isoformat() == "2026-12-01T10:00:00-06:00" and not u["postponed"]


def test_bug18_postponed_to_a_date_is_a_date_change():
    v = text.build(subject="Bid postponed", sender="pm@gc.test", text="The bid has been postponed to 3/3/2027 at 2:00 PM CST.")
    from mail_ingest import fields
    u = fields.update(v, None, "TX")
    assert u["due"] is not None and u["postponed"] is False
    v2 = text.build(subject="Bid postponed", sender="pm@gc.test", text="The bid is postponed until further notice.")
    assert fields.update(v2, None, "TX")["postponed"] is True


def test_bug19_a_replys_quoted_history_is_not_its_sender():
    v = text.build(subject="RE: Riverside Clinic", sender="Kit <kit@gc.test>", in_reply_to="<a@b>",
                   text="Bid day is now 3/3/2027 2 PM.\n\nFrom: Terry <terry@bluegrassfloor.test>\nSent: Monday\n"
                        "To: kit@gc.test\nSubject: RE: Riverside Clinic\n\nThanks")
    assert v.origin_sender == "kit@gc.test"


def test_bug20_unrecognised_job_mail_is_never_ignored_silently():
    v = text.build(subject="Hawthorne Shelter", sender="Pat <pat@gc.test>", text="see you thursday about the thing")
    d = decide.decide(v, [])
    assert d.kind != "other" or d.ask


def test_bug21_safe_links_and_mojibake_are_read_as_written():
    url = "https://www.dropbox.com/scl/fo/abc/plans?dl=0"
    from mailcorpus import wild
    v = text.build(subject="Weâ€™d like a bid", sender="pm@gc.test",
                   text=f"Weâ€™d like you to bid Riverside Clinic. Drawings: {wild.safelink(url, random.Random(1))}")
    assert "We'd like" in v.subject and any(u == url for u, _t in v.links)


def test_bug22_a_sideways_table_reads_as_rows():
    h = ("<table><tr><th>Project</th><th>Bid Date</th><th>Address</th></tr><tr><td>Riverside Clinic</td>"
         "<td>12/08/2026 2:00 PM CST</td><td>100 Maple St, Tulsa, OK 74103</td></tr></table>")
    v = text.build(subject="Pricing", sender="pm@gc.test", html=h)
    from mail_ingest import fields
    f = fields.extract(v)
    assert f["project_name"] == "Riverside Clinic" and f["bid_due"] == "2026-12-08T14:00:00-06:00"
    assert f["location"]["city"] == "Tulsa"


def test_bug23_a_forwarded_promotion_does_not_start_a_job():
    v = text.build(subject="Fwd: Win more bids in 2027 - free webinar Thursday", sender="Lou <lou@bluegrassfloor.test>",
                   text="fyi\n\n---------- Forwarded message ---------\nFrom: Vendor <news@vendor.test>\nDate: Mon\n"
                        "Subject: Win more bids\nTo: e@b.test\n\nRequest pricing and register for our webinar.")
    d = decide.decide(v, [])
    assert not (d.job == "new" and not d.ask)


def test_bug24_an_addendum_that_is_only_a_pdf_is_an_addendum():
    v = text.build(subject="ADD 3", sender="pm@gc.test", text="",
                   attachments=[text.Attachment("ADD 3.pdf", "application/pdf", "ADDENDUM NO. 3\nRiverside Clinic")])
    assert classify.classify(v).kind == "addendum"
    from mail_ingest import fields
    assert fields.addendum_number(v) == "3"


def test_bug25_a_colleagues_forward_and_add_n_files_pass_the_prefilter():
    import kentucky_ai
    from unittest import mock
    ctx = {"terms": [], "domains": set(), "own": "estimating@bluegrassfloor.test"}
    with mock.patch.object(kentucky_ai, "require", lambda f: None):
        keep = relevance.is_job_mail({"subject": "Fwd: Fw: Hawthorne Shelter", "from": "Lou <lou@bluegrassfloor.test>",
                                      "snippet": "fyi", "attachment_names": []}, ctx)[0]
        add = relevance.is_job_mail({"subject": "", "from": "pm@gc.test", "snippet": "",
                                     "attachment_names": ["ADD 3.pdf"]}, ctx)[0]
    assert keep and add


def test_bug26_mutating_a_wild_example_works():
    from mailcorpus import wild
    e = wild.generate(n=3)[0]
    assert mutate.mutate(e, "forward3", random.Random(1))["msg"]["subject"].lower().startswith("fw")


def test_bug27_the_stated_clock_tells_two_same_named_jobs_apart_and_an_unclear_guess_lends_no_clock():
    v = text.build(subject="Bid Date Change - Lantern Bay Animal Shelter", sender="Ember <ember@ivorystone.test>",
                   text="Heads up - owner pushed Lantern Bay Animal Shelter to October 3rd, 2026 by 10:00 AM HST.")
    jobs = [{"id": "al", "name": "Lantern Bay Animal Shelter", "project_number": "", "gc": "Ivorystone Contractors LLC",
             "gc_email": "h@ivorystone.test", "address": "2555 Union Blvd, Birmingham, AL", "refs": []},
            {"id": "hi", "name": "Lantern Bay Animal Shelter", "project_number": "", "gc": "Ivorystone Construction Co.",
             "gc_email": "ember@ivorystone.test", "address": "9820 Depot Ave, Honolulu, HI", "refs": []}]
    d = decide.decide(v, jobs)
    assert d.candidates[0][0] == "hi"
    assert d.fields["new_bid_due"] == "2026-10-03T10:00:00-10:00"


# ── the property test's counter-examples (test_mail_ingest_properties), kept as explicit cases ───────────────────────

# (example id, mutation, mutation seeds): each was NOT asked about and filed wrong before: an invite from another GC for a job we
# have, its project name misspelt, became a new job (the street was never consulted); a message whose last link was cut off
# ("https://www.dropbox.c") was dropped as phishing; a plan-room notice naming a known job with typos was filtered out.
COUNTER_EXAMPLES = [
    ("dev-00360", "typos", [31, 71, 209, 219, 252, 303, 309, 345, 373, 399, 524, 786, 874, 946, 948, 1073, 1075, 1076, 1131, 1288,
                            1296, 1374, 1507, 1520, 1552, 1849, 1905, 2028, 2113, 2130, 2136, 2246, 2251, 2539, 2556, 2574, 2814, 2959]),
    ("dev-00317", "truncate", [47527]), ("test-00257", "truncate", [13]), ("test-00323", "truncate", [7932]),
    ("test-00447", "truncate", [7932]), ("test-00850", "truncate", [7932]), ("dev-00343", "typos", [7932]),
]


@pytest.mark.parametrize("example_id,kind,seeds", COUNTER_EXAMPLES, ids=[c[0] + "~" + c[1] for c in COUNTER_EXAMPLES])
def test_a_counter_example_is_asked_or_filed_right_never_guessed(example_id, kind, seeds):
    import random
    from mailcorpus import generator, mutate, newsys
    corpus = {e["id"]: e for split in ("dev", "test") for e in generator.generate(split)}
    for seed in seeds:
        e = mutate.mutate(corpus[example_id], kind, random.Random(seed))
        p = newsys.predict(e, mode="rules+ml")
        want = e["label"]["job"]
        assert p["ask"] or p["job"] == want or (p["job"] is None and want is None), (example_id, kind, seed, p["job"], p["why"])


def _job(name="Ironwood Courthouse Annex", address="3267 Union St, Milwaukee, WI", gc="Vantmoor Construction Services"):
    return {"id": "J1", "name": name, "project_number": "", "gc": gc, "gc_email": "rfenwick@vantmoorgc.test", "address": address,
            "refs": [], "rfis": []}


def _invite(project, street="3267 Union St, Milwaukee, WI 95395", subject=None, frm="Wren <wrenb@nettlefieldbuilds.test>"):
    from mail_ingest import text
    return text.build(subject=subject or f"{project} - Nettlefield bid request", sender=frm, to=["estimating@bluegrassfloor.test"],
                      text=f"Hello,\n\nNettlefield Contracting is also bidding {project} at {street} and invites your firm to submit "
                           f"pricing for Plumbing. Bids are due to us Mar 1, 2027 at 12:00 Noon Central.\nDocuments: https://we.tl/t-0be8998932",
                      date="Mon, 01 Feb 2027 15:00:00 +0000")


@pytest.mark.parametrize("name", ["Irronwood Courthouse Annnex", "Ironwood Courthouse Anex", "Ironwod Courthouse Annxe",
                                  "Ironwood Courthose Anx", "Ironwod Courhouse Anex"])
def test_a_misspelt_project_name_at_the_jobs_own_street_is_never_a_new_job(name):
    from mail_ingest import decide
    d = decide.decide(_invite(name), [_job()], llm=None)
    assert d.job != "new" or d.ask, (name, d.job, d.ask, d.why)          # a new job only ever as a question
    assert d.job in ("J1", "new") and (d.job == "J1" or "J1" in d.why)


def test_the_same_street_alone_is_a_candidate_for_the_person_to_confirm_never_a_filing():
    from mail_ingest import match, fields as fields_mod
    v = _invite("The Courthouse Wing", subject="ITB - Nettlefield")              # the name says nothing; the street is the job's
    m = match.match(v, fields_mod.extract(v, ""), [_job()])
    assert m.job_id == "J1" and 0.45 <= m.score < 0.85 and "same street" in m.why


def test_different_projects_with_alike_names_are_still_told_apart():
    from mail_ingest import match
    assert not match._same_word("hall", "hill") and not match._same_word("wing", "wind")        # one letter apart, short words
    assert not match._same_word("station7", "station17")
    assert match._same_word("annex", "annnex") and match._same_word("center", "centre") and match._same_word("annex", "anex")
    v = _invite("Ironwood Courthouse Annex Phase 2", street="9 Other Rd, Tulsa, OK 74101")
    m = match.match(v, {"project_name": "Ironwood Courthouse Annex Phase 2", "location": {"street": "9 Other Rd", "city": "Tulsa"}},
                    [_job()])
    assert m.job_id is None or m.score < 0.85                                     # a different phase at another place


def test_a_link_cut_off_in_the_middle_is_not_a_look_alike_and_is_confirmed_by_a_person():
    from mail_ingest import classify, text
    for cut in ("https://www.dropbox.c", "https://www.dropbox.co", "https://app.planhub.c", "https://heathcote.sharefile.c"):
        v = text.build(subject="Invitation to Bid: Hawthorne Dental Clinic Fit-Out", sender="Pat <pat@gcbuilds.test>",
                       to=["estimating@bluegrassfloor.test"], date="Mon, 01 Feb 2027 15:00:00 +0000",
                       text=f"Hello, we're pricing Hawthorne Dental Clinic Fit-Out and need a number by 2027-03-05 14:00 EST. Site is "
                            f"1044 Meadow Ln, Charleston, WV 10489.\nDocs: {cut}")
        verdict = classify.classify(v)
        assert not verdict.phishing and verdict.kind == "bid_invite", (cut, verdict)
        assert verdict.confidence <= 0.7 and "cut off" in verdict.why           # below the threshold: a person decides
    lure = text.build(subject="Documents", sender="Pat <pat@gcbuilds.test>", to=["estimating@bluegrassfloor.test"],
                      date="Mon, 01 Feb 2027 15:00:00 +0000",
                      text="Please review the documents: https://dropbox-secure.example/plans and confirm.")
    assert classify.phishing(lure)                                                   # a real look-alike is still one


def test_a_typo_in_a_known_projects_name_still_passes_the_job_mail_filter():
    from mailboxes import relevance
    ctx = {"terms": ["bluebonnet recreation center pool enclosure", "fire station 7 renovation"], "domains": set(), "own": "me@x.test"}
    meta = {"subject": "Underhill approved your NDA request for Bluebnonet Recreation Center Pool Enclosurre", "snippet": "", "from": "n@gc.test",
            "attachment_names": [], "labels": []}
    import kentucky_ai
    from unittest import mock
    with mock.patch.object(kentucky_ai, "require", lambda f: None):
        assert relevance.is_job_mail(meta, ctx)[0] is True
        other = {**meta, "subject": "Fire Station 17 Renovation walkthrough notes"}       # another number: another job
        assert relevance.is_job_mail(other, ctx)[0] is False
