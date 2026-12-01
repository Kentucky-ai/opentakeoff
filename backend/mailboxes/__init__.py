"""Connected mailboxes: a person's own Gmail or Microsoft 365 mailbox (or the company's shared estimating@ box) as a
source of JOB mail and as the address OpenTakeoff email leaves from (mail_transport.py).

owner, 2026-10-21: contractors get bids, addenda, quotes, purchase orders and proposals by email from general
contractors, subs and vendors; forwarding each one to the workspace inbox address is a chore nobody keeps up. A
connected mailbox brings that mail in on its own, and sends RFIs, RFQs, estimates and proposals from the estimator's
own address so the GC's reply lands in the same thread.

  oauth.py      the OAuth web flow (state + PKCE), token refresh, revoke
  tokens.py     tokens encrypted at rest with the workspace's OTP_SECRET_KEY (sealed_store.py)
  store.py      the mailbox records (inbox.sqlite3 `mailboxes`), who may see and manage each
  gmail.py      Gmail API over httpx: history sync, raw messages, drafts, send
  outlook.py    Microsoft Graph over httpx: message delta sync, MIME, drafts, send
  relevance.py  which messages are job mail; everything else is never stored
  sync.py       new job mail into the company Inbox (inbox.py), through the same triage and one-click actions

Personal mail never comes in: a message is stored only when it carries a job signal (or sits in the label/folder the
company picked). For the rest only the provider's sync position moves; no body, header or attachment is kept.

Named ``mailboxes`` (not ``mailbox``) because ``mailbox`` is a Python standard-library module the backend directory
would shadow on the import path.
"""
from mailboxes import http, oauth, relevance, store, sync, tokens  # noqa: F401
