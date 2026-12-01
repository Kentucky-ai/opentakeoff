"""Assistant tools for the company Inbox (inbox.py): replies to RFIs the workspace emailed and job mail from the
connected mailboxes. Read-only: the assistant reads and summarizes; applying an answer to an RFI stays the
estimator's click (or the existing RFI edit tools, which ask first)."""
from __future__ import annotations

TOOLS = [
    {
        "name": "list_inbox",
        "description": ("The company Inbox, newest first: replies to RFIs this workspace emailed (each tied to its project and "
                        "RFI) and job mail from the connected mailboxes — sender, subject, a preview, attachments, read/unread "
                        "and the assistant's own summary and suggested action when it has read the message. Use it when the "
                        "person asks what came in, whether the GC answered, or what to do about new mail; then read_inbox_message "
                        "for the full text."),
        "input_schema": {"type": "object", "additionalProperties": False, "required": [], "properties": {
            "unread": {"type": "boolean", "description": "only unread messages (default false)"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100, "description": "how many (default 30)"},
        }},
        "method": "GET", "path": "/api/inbox", "scoped": False, "query": {"unread": "unread", "limit": "limit"},
        "kind": "read",
    },
    {
        "name": "read_inbox_message",
        "description": ("One Inbox message in full: sender, recipients, subject, the whole text, its attachments (names, types, "
                        "sizes), the project and RFI it answers when it is a reply, and the assistant's summary, suggested action "
                        "and — for an RFI answer — the resolution it implies. Quote the sender for anything you rely on; never "
                        "apply an answer to the estimate without asking."),
        "input_schema": {"type": "object", "additionalProperties": False, "required": ["message_id"], "properties": {
            "message_id": {"type": "string", "pattern": "^msg_[0-9a-f]{16}$", "description": "the id list_inbox returned"},
        }},
        "method": "GET", "path": "/api/inbox/{message_id}", "path_args": ("message_id",), "scoped": False, "kind": "read",
    },
    {
        "name": "propose_inbox_action",
        "description": ("The one action an Inbox message offers, ready for the person's click: start_project (bid invite), "
                        "add_addendum, apply_quote (vendor prices onto estimate lines), apply_sub_quote (a sub's bid as a "
                        "subcontract line), mark_awarded, record_customer_po (PO/subcontract to us), log_change_order "
                        "(a draft change order with the GC's number), record_bid_result (lost/cancelled/postponed) or "
                        "add_schedule_note (dates on the timeline). Nothing runs here: the reply shows a card that opens the "
                        "message in the Inbox, where the person confirms it. Say what the card will do."),
        "input_schema": {"type": "object", "additionalProperties": False, "required": ["message_id"], "properties": {
            "message_id": {"type": "string", "pattern": "^msg_[0-9a-f]{16}$", "description": "the id list_inbox returned"},
        }},
        "method": "GET", "path": "/api/inbox/{message_id}/action", "path_args": ("message_id",), "scoped": False,
        "kind": "read",
    },
]
