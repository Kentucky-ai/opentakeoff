"""A bid invite a colleague passes on with "Forward as attachment" (the original rides along as an .eml). The original is
kept as a file with its own plans, its text reads as a forwarded message, and the job starts from it exactly as from an
inline forward. Fake Gmail, corpus mail, no model."""
import email
import email.policy
import json

import inbox
import store
from mail_ingest import pipeline, text
from mailboxes import sync
from mailcorpus import generator, mime
from test_mail_ingest_providers import env, _connect, _reads  # noqa: F401  (the fixture)


def _invite() -> dict:
    e = next(x for x in generator.generate("dev") if x["scenario"] == "gc_direct_invite")
    m = json.loads(json.dumps(e["msg"]))
    m["attachments"] = [{"name": "A-101 Plans.pdf", "content_type": "application/pdf", "text": "Floor plan"}]
    return m, e["label"]["fields"]


def _forwarded(inner: dict, *, html_only: bool = False) -> dict:
    out = generator.msg(__import__("random").Random(5), frm="Terry Ballard <terry@bluegrassfloor.test>", subject="FW: can we bid this?",
                        sent=__import__("datetime").datetime(2026, 12, 8, 9, tzinfo=__import__("datetime").timezone.utc),
                        text=None if html_only else "see attached", html="<p>see <b>attached</b></p>" if html_only else None,
                        to=["estimating@bluegrassfloor.test"], domain="bluegrassfloor.test")
    out["attachments"] = [{"name": "forward.eml", "content_type": "message/rfc822", "message": inner}]
    return out


def test_parse_keeps_the_attached_original_its_text_and_its_plans():
    inner, _ = _invite()
    parsed = sync.parse(mime.to_mime(_forwarded(inner)))
    names = [f["name"] for f in parsed["files"]]
    assert names[0].endswith(".eml") and "A-101 Plans.pdf" in names           # was: one 0-byte file named "attachment"
    eml = next(f for f in parsed["files"] if f["content_type"] == "message/rfc822")
    assert len(eml["data"]) > 500
    assert email.message_from_bytes(eml["data"], policy=email.policy.default)["Subject"] == inner["subject"]
    assert "Forwarded message" in parsed["text"] and inner["from"].split("<")[0].strip(' "') in parsed["text"]
    assert parsed["text"].startswith("see attached")


def test_the_reader_sees_the_attached_original_as_a_forward():
    inner, fields = _invite()
    v = text.from_mime(mime.to_mime(_forwarded(inner)))
    assert v.is_forward and v.embedded and v.embedded[-1].sender
    assert any(a.name == "A-101 Plans.pdf" for a in v.attachments)
    assert fields["project_name"] in v.body
    html_note = text.from_mime(mime.to_mime(_forwarded(inner, html_only=True)))
    assert fields["project_name"] in html_note.body and "attached" in html_note.body


def test_a_forward_of_a_forward_of_a_forward_of_a_forward_cannot_loop():
    inner, _ = _invite()
    deep = inner
    for _ in range(text.MAX_EML_DEPTH + 3):
        deep = _forwarded(deep)
    parsed = sync.parse(mime.to_mime(deep))                                    # terminates, keeps the outer file
    assert any(f["content_type"] == "message/rfc822" for f in parsed["files"])
    assert text.from_mime(mime.to_mime(deep)).subject == "FW: can we bid this?"


def test_an_invite_forwarded_as_an_attachment_starts_the_job_from_the_original(env):
    fake = env
    row = _connect("gmail")
    inner, fields = _invite()
    fake.add(_forwarded(inner), "fa1")
    assert sync.sync_mailbox(row["id"])["kept"] == 1
    pipeline.resume()
    (msg,) = [inbox.get_message(m["id"]) for m in inbox.list_messages()["messages"]]
    assert [f["size"] > 0 for f in msg["files"]] == [True, True]               # the .eml and the plans, none empty
    st = pipeline.status(msg["id"])
    assert st["state"] == "filed" and st["applied"]["created"]
    (job,) = store.list_projects()
    assert job["name"] == fields["project_name"] and job["gc"] == fields["gc_company"]     # the ORIGINAL sender's company
    assert job["bid_due_date"] == fields["bid_due"][:10]
    assert len(_reads()) == 1                                                  # one read for the message
