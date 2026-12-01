"""One message, normalized for reading: the clean subject, the sender, the body as text with its links, the part
the sender wrote now (above any quote or forward), the forwarded originals, attachment names and text, calendar
events, and the headers that mark bulk or automatic mail.

Built from the stored Inbox message (inbox.get_message) plus its raw headers when the mailbox kept them, or straight
from a MIME message (``from_mime``), so the evaluation and the app read mail the same way.
"""
from __future__ import annotations

import html as _html
import re
from dataclasses import dataclass, field
from email.utils import getaddresses, parseaddr

PREFIX = re.compile(r"^\s*(?:(?:re|fw|fwd|aw|wg|tr|rv|sv|vs|antw|r)\s*(?:\[\d+\])?\s*:\s*|\[(?:external|ext|caution|"
                    r"spam|suspicious)[^\]]*\]\s*|\*\*\s*external\s*\*\*\s*|external:\s*)+", re.I)
URL = re.compile(r"https?://[^\s<>\"'\])]+", re.I)
FORWARD_MARK = re.compile(
    r"^(?:-{2,}\s*(?:forwarded message|original message|mensaje reenviado|message transféré)\s*-{2,}|"
    r"begin forwarded message:|_{5,})\s*$", re.I | re.M)
OUTLOOK_HEAD = re.compile(r"^From:\s*(?P<from>.+)\n(?:Sent|Date):\s*(?P<date>.+)\n(?:To:.*\n)?(?:Cc:.*\n)?"
                          r"Subject:\s*(?P<subject>.*)$", re.I | re.M)
GMAIL_HEAD = re.compile(r"^From:\s*(?P<from>.+)\n(?:Date|Sent):\s*(?P<date>.+)\nSubject:\s*(?P<subject>.*)\n(?:To:.*\n)?"
                        r"(?:Cc:.*\n)?", re.I | re.M)
QUOTE_INTRO = re.compile(r"^(?:On .{4,160}(?:wrote|escribió|a écrit)\s*:|El .{4,120} escribió:|Le .{4,120} a écrit\s*:)\s*$",
                         re.I | re.M)


@dataclass
class Attachment:
    name: str
    content_type: str = ""
    text: str = ""                     # readable text (PDF text layer, calendar body); "" for a scan or binary
    scanned: bool = False              # a PDF with pages but no text layer


@dataclass
class Embedded:
    sender: str
    subject: str
    date: str
    body: str


@dataclass
class View:
    subject: str
    subject_clean: str
    sender_name: str
    sender: str                        # address, lower case
    sender_domain: str
    reply_to: str
    to: list[str]
    body: str                          # the whole body as text (HTML rendered, links kept as "text <url>")
    new_part: str                      # what the sender wrote above the quote / forward
    links: list[tuple[str, str]]       # (url, anchor text)
    embedded: list[Embedded]           # forwarded / quoted originals, outermost first
    attachments: list[Attachment]
    headers: dict = field(default_factory=dict)   # lower-case name -> value (bulk / auto markers, auth)
    message_id: str = ""
    in_reply_to: str = ""
    references: list[str] = field(default_factory=list)
    date: str = ""
    is_reply: bool = False
    is_forward: bool = False
    authenticated: bool | None = None

    @property
    def origin_sender(self) -> str:
        """Who wrote the original: the innermost forwarded sender when this was forwarded, else the sender (a reply's
        quoted history is not who wrote it)."""
        if not self.is_forward or self.is_reply:
            return self.sender
        for e in reversed(self.embedded):
            if e.sender:
                return e.sender
        return self.sender

    def all_text(self) -> str:
        parts = [self.subject, self.body] + [a.text for a in self.attachments if a.text]
        return "\n".join(parts)


def addr_of(s: str) -> str:
    return (parseaddr(s or "")[1] or "").strip().lower()


def domain_of(s: str) -> str:
    a = addr_of(s) if "<" in (s or "") or " " in (s or "") else (s or "").strip().lower()
    return a.rsplit("@", 1)[-1] if "@" in a else ""


def clean_subject(s: str) -> str:
    prev = None
    s = s or ""
    while prev != s:
        prev = s
        s = PREFIX.sub("", s)
    return re.sub(r"\s+", " ", s).strip()


SAFELINK = re.compile(r"https?://[\w.-]*safelinks\.protection\.outlook\.com/\?url=([^&\s\"'<>]+)[^\s\"'<>]*", re.I)
URLDEFENSE = re.compile(r"https?://urldefense(?:\.proofpoint)?\.com/v\d/__(.+?)__;[^\s\"'<>]*", re.I)
MOJIBAKE = {"â€™": "’", "â€˜": "‘", "â€œ": "“", "â€\x9d": "”", "â€�": "”", "â€“": "–", "â€”": "—", "â€¦": "…",
            "Ã©": "é", "Ã¨": "è", "Ã±": "ñ", "Ã³": "ó", "Ã¡": "á", "Ã­": "í", "Ãº": "ú", "Â ": " ", "Â·": "·", "Â": ""}


def unwrap(text: str) -> str:
    """Links a mail gateway rewrote (Outlook Safe Links, Proofpoint URL Defense) back to the link the sender wrote."""
    import urllib.parse
    text = SAFELINK.sub(lambda m: urllib.parse.unquote(m.group(1)), text or "")
    return URLDEFENSE.sub(lambda m: m.group(1).replace("_", "/") if "://" in m.group(1) else m.group(0), text)


def repair(text: str) -> str:
    """UTF-8 read as Windows-1252 ("Weâ€™d"), non-breaking spaces and zero-width characters, put right."""
    t = text or ""
    if "â€" in t or "Ã" in t or "Â" in t:
        try:
            fixed = t.encode("cp1252").decode("utf-8")
            if fixed.count("\ufffd") <= t.count("\ufffd"):
                t = fixed
        except (UnicodeEncodeError, UnicodeDecodeError):
            for bad, good in MOJIBAKE.items():
                t = t.replace(bad, good)
    t = t.translate({0x2019: "'", 0x2018: "'", 0x201C: '"', 0x201D: '"', 0x2013: "-", 0x2014: "-", 0xA0: " "})
    return re.sub(r"[\u200b\u200c\u200d\ufeff]", "", t)


def _tables_as_rows(h: str) -> str:
    """A table laid out sideways (a header row, then a value row) becomes "Header: value" lines, as a reader sees it."""
    def one(m):
        rows = re.findall(r"(?is)<tr\b[^>]*>(.*?)</tr>", m.group(0))
        cells = [re.findall(r"(?is)<t([hd])\b[^>]*>(.*?)</t[hd]>", r) for r in rows]
        if len(cells) == 2 and cells[0] and len(cells[0]) == len(cells[1]) and len(cells[0]) >= 2 and \
                all(k == "h" for k, _ in cells[0]):
            return "<div>" + "".join(f"<div>{re.sub(r'<[^>]+>', ' ', a[1]).strip()}: {b[1]}</div>"
                                      for a, b in zip(cells[0], cells[1])) + "</div>"
        return m.group(0)
    return re.sub(r"(?is)<table\b.*?</table>", one, h or "")


def html_to_text(h: str) -> tuple[str, list[tuple[str, str]]]:
    """Rendered text with each link kept as "anchor <url>", and the links."""
    links = []
    h = _tables_as_rows(unwrap(h or ""))
    h = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", " ", h or "")
    h = re.sub(r"(?is)<!--.*?-->", " ", h)

    def a(m):
        url = _html.unescape(m.group(1))
        text = re.sub(r"<[^>]+>", " ", m.group(2))
        text = re.sub(r"\s+", " ", _html.unescape(text)).strip()
        links.append((url, text))
        return f" {text} <{url}> " if text and text != url else f" {url} "
    h = re.sub(r"""(?is)<a\b[^>]*?href\s*=\s*["']([^"']+)["'][^>]*>(.*?)</a>""", a, h)
    h = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</h\d>|</li>|</table>", "\n", h)
    h = re.sub(r"(?i)</td>|</th>", "\t", h)
    h = re.sub(r"<[^>]+>", " ", h)
    t = _html.unescape(h)
    t = re.sub(r"[ \t\xa0]*\t[ \t\xa0]*", " \t ", t)
    t = re.sub(r"[ \xa0]+", " ", t)
    t = "\n".join(line.strip(" \t") for line in t.split("\n"))
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip(), links


def _split_embedded(body: str) -> tuple[str, list[Embedded]]:
    """(the new part, the forwarded / quoted originals)."""
    out: list[Embedded] = []
    first = None
    pos = 0
    rest = body
    while True:
        cands = []
        m1 = FORWARD_MARK.search(rest, pos)
        if m1:
            cands.append(("mark", m1))
        m2 = OUTLOOK_HEAD.search(rest, pos)
        if m2:
            cands.append(("head", m2))
        m3 = GMAIL_HEAD.search(rest, pos)
        if m3:
            cands.append(("head", m3))
        m4 = QUOTE_INTRO.search(rest, pos)
        if m4:
            cands.append(("quote", m4))
        if not cands:
            break
        kind, m = min(cands, key=lambda x: x[1].start())
        if first is None:
            first = m.start()
        if kind == "mark":
            after = rest[m.end():].lstrip("\n")
            h = GMAIL_HEAD.match(after) or OUTLOOK_HEAD.match(after)
            if h:
                start = m.end() + (len(rest[m.end():]) - len(after))
                out.append(Embedded(sender=h.group("from").strip(), subject=h.group("subject").strip(),
                                    date=h.group("date").strip(), body=""))
                pos = start + h.end()
            else:
                pos = m.end()
                out.append(Embedded(sender="", subject="", date="", body=""))
        elif kind == "head":
            out.append(Embedded(sender=m.group("from").strip(), subject=m.group("subject").strip(),
                                date=m.group("date").strip(), body=""))
            pos = m.end()
        else:
            out.append(Embedded(sender="", subject="", date="", body=""))
            pos = m.end()
        # the body of this embedded message runs to the next marker
        nxt = [x.start() for x in (FORWARD_MARK.search(rest, pos), OUTLOOK_HEAD.search(rest, pos),
                                   GMAIL_HEAD.search(rest, pos), QUOTE_INTRO.search(rest, pos)) if x]
        end = min(nxt) if nxt else len(rest)
        out[-1].body = rest[pos:end].strip()
    new = body[:first] if first is not None else body
    return new.strip(), out


def unquote(s: str) -> str:
    return "\n".join(re.sub(r"^\s*(?:>\s?)+", "", line) for line in s.split("\n"))


def build(*, subject: str, sender: str, reply_to: str = "", to=None, text: str | None = None, html: str | None = None,
          attachments: list[Attachment] | None = None, headers: dict | None = None, message_id: str = "",
          in_reply_to: str = "", references=None, date: str = "", authenticated: bool | None = None) -> View:
    links: list[tuple[str, str]] = []
    subject = repair(subject or "")
    text = repair(unwrap(text)) if text else text
    html = repair(html) if html else html
    if text and text.strip():
        body = text
        if html:
            _t, links = html_to_text(html)
    elif html:
        body, links = html_to_text(html)
    else:
        body = ""
    body = unquote(body.replace("\r\n", "\n"))
    for u in URL.findall(body):
        u = u.rstrip(".,;:)>")
        if not any(u == x for x, _ in links):
            links.append((u, ""))
    new, embedded = _split_embedded(body)
    name, addr = parseaddr(sender or "")
    clean = clean_subject(subject)
    reply = bool(in_reply_to) or bool(re.match(r"^\s*(re|aw|sv|antw|r)\s*:", subject or "", re.I))
    fwd = bool(re.match(r"^\s*(?:(?:re|aw)\s*:\s*)*(fw|fwd|wg|tr|rv)\s*:", subject or "", re.I)) or any(
        e.sender for e in embedded) and not reply
    return View(subject=subject or "", subject_clean=clean, sender_name=name.strip().strip('"'), sender=addr.lower(),
                sender_domain=addr.lower().rsplit("@", 1)[-1] if "@" in addr else "", reply_to=addr_of(reply_to),
                to=[a for _n, a in getaddresses(to or [])], body=body, new_part=new, links=links,
                embedded=embedded, attachments=attachments or [],
                headers={k.lower(): str(v) for k, v in (headers or {}).items()}, message_id=message_id,
                in_reply_to=in_reply_to, references=list(references or []), date=date, is_reply=reply,
                is_forward=fwd, authenticated=authenticated)


def ics_events(text: str) -> list[dict]:
    """VEVENTs of a calendar attachment: summary, location, start (date, time, TZID)."""
    out = []
    unfolded = re.sub(r"\r?\n[ \t]", "", text or "")
    for block in re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", unfolded, re.S):
        ev = {}
        for line in block.splitlines():
            if ":" not in line:
                continue
            key, val = line.split(":", 1)
            name, *params = key.split(";")
            name = name.upper()
            if name in ("SUMMARY", "LOCATION", "DESCRIPTION"):
                ev[name.lower()] = val.replace("\\,", ",").replace("\\n", "\n").strip()
            elif name == "DTSTART":
                ev["start"] = val.strip()
                for p in params:
                    if p.upper().startswith("TZID="):
                        ev["tzid"] = p.split("=", 1)[1].strip('"')
        out.append(ev)
    return out


MAX_EML_DEPTH = 3     # a forward of a forward of a forward; anything deeper is kept as a file only


def _mime_parts(msg, depth: int = 0):
    """(plain text, html, attachments, forwarded blocks) of one message. A message attached to it ("Forward as
    attachment", an .eml) reads as an inline forward would: its headers and text become a forwarded block and its own
    attachments are read as the outer message's."""
    text = html = None
    try:
        b = msg.get_body(preferencelist=("plain",))
        text = b.get_content() if b is not None else None
    except (LookupError, ValueError, KeyError):
        text = None
    try:
        b = msg.get_body(preferencelist=("html",))
        html = b.get_content() if b is not None else None
    except (LookupError, ValueError, KeyError):
        html = None
    atts, forwarded = [], []
    for part in msg.iter_attachments():
        ctype = part.get_content_type()
        if ctype == "message/rfc822":
            if depth >= MAX_EML_DEPTH:
                continue
            try:
                inner = part.get_content()
                it, ih, iatts, ifwd = _mime_parts(inner, depth + 1)
            except Exception:  # noqa: BLE001 - a damaged inner message is only skipped
                continue
            body = it if it and it.strip() else (html_to_text(ih)[0] if ih else "")
            head = [f"From: {inner.get('From') or ''}"] + ([f"Date: {inner['Date']}"] if inner.get("Date") else []) + \
                   [f"Subject: {inner.get('Subject') or ''}"] + ([f"To: {inner['To']}"] if inner.get("To") else [])
            forwarded.append("---------- Forwarded message ---------\n" + "\n".join(str(h) for h in head) + "\n\n" + body +
                             "".join("\n\n" + f for f in ifwd))
            atts.extend(iatts)
            continue
        name = part.get_filename() or ""
        if not name and ctype != "text/calendar":
            continue
        try:
            data = part.get_payload(decode=True) or b""
        except Exception:  # noqa: BLE001
            continue
        atts.append(attachment_from_bytes(name or "invite.ics", ctype, data))
    return text, html, atts, forwarded


def from_mime(raw: bytes) -> View:
    """A View straight from MIME (the evaluation, and the app when it has the raw message)."""
    import email
    import email.policy
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    text, html, atts, forwarded = _mime_parts(msg)
    if forwarded:
        block = "\n\n" + "\n\n".join(forwarded)
        if text is not None or html is None:
            text = (text or "") + block
        else:   # an html-only note: the links in it stay links
            import html as _html
            html = html + "<br><br>" + _html.escape(block).replace("\n", "<br>")
    auth = " ".join(str(v) for v in msg.get_all("Authentication-Results") or [])
    authenticated = None if not auth else bool(re.search(r"\b(dkim|spf)=pass\b", auth, re.I))
    headers = {k: str(v) for k, v in msg.items() if k.lower() in (
        "list-unsubscribe", "precedence", "auto-submitted", "x-auto-response-suppress", "list-id", "x-mailer",
        "return-path")}
    return build(subject=str(msg.get("Subject") or ""), sender=str(msg.get("From") or ""),
                 reply_to=str(msg.get("Reply-To") or ""), to=[str(x) for x in msg.get_all("To") or []],
                 text=text, html=html, attachments=atts, headers=headers,
                 message_id=str(msg.get("Message-ID") or "").strip(), in_reply_to=str(msg.get("In-Reply-To") or "").strip(),
                 references=re.findall(r"<[^<>\s]+>", str(msg.get("References") or "")), date=str(msg.get("Date") or ""),
                 authenticated=authenticated)


ATTACHMENT_TEXT_PAGES = 6
ATTACHMENT_TEXT_CHARS = 8000


def attachment_from_bytes(name: str, ctype: str, data: bytes) -> Attachment:
    """Readable text of a short PDF (through pdfdoc, the app's PDF door) or a calendar file. A long PDF (a plan set)
    is named, not read; a PDF with pages and no text layer is a scan."""
    low = (name or "").lower()
    if ctype == "text/calendar" or low.endswith(".ics"):
        return Attachment(name, ctype, data.decode("utf-8", "replace"))
    if ctype == "application/pdf" or low.endswith(".pdf"):
        try:
            import pdfdoc
            import tempfile
            with tempfile.NamedTemporaryFile(suffix=".pdf") as fh:
                fh.write(data)
                fh.flush()
                with pdfdoc.open_pdf(fh.name) as doc:
                    if doc.page_count > ATTACHMENT_TEXT_PAGES:
                        return Attachment(name, ctype, "")
                    txt = "\n".join(p.get_text() for p in doc)
            return Attachment(name, ctype, txt[:ATTACHMENT_TEXT_CHARS], scanned=not txt.strip())
        except Exception:  # noqa: BLE001 - an unreadable attachment is only its name
            return Attachment(name, ctype, "")
    if ctype.startswith("text/") and not ctype.endswith("html"):
        return Attachment(name, ctype, data.decode("utf-8", "replace")[:ATTACHMENT_TEXT_CHARS])
    return Attachment(name, ctype, "")
