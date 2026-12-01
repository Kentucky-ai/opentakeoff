"""Routes for connected mailboxes (mailboxes/): connect (OAuth), status, filter, sync now, disconnect.

A PERSON connects their own mailbox; a company admin may connect the shared one. The assistant and service tokens
are refused everywhere here: connecting a mailbox is an account-level grant only its owner makes.
"""
from __future__ import annotations

from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from deps import current_user, is_real_manager, require_auth

router = APIRouter(dependencies=[Depends(require_auth)])   # 401 before any body is read


def _person(request: Request) -> dict:
    from mailboxes import store
    user = current_user(request)
    if not store.is_person(user):
        raise HTTPException(status_code=403, detail="A person connects and manages mailboxes.")
    return user


def _origin(request: Request) -> str:
    return f"{request.url.scheme}://{request.url.netloc}"


def _managed(mailbox_id: str, request: Request) -> tuple[dict, dict]:
    from mailboxes import store
    user = _person(request)
    row = store.get(mailbox_id)
    if row is None:
        raise HTTPException(status_code=404, detail="No such mailbox.")
    if not store.can_manage(row, user, is_real_manager(request)):
        raise HTTPException(status_code=403, detail="Only its owner or a company admin manages this mailbox.")
    return row, user


@router.get("/api/mailbox")
def mailbox_status(request: Request) -> dict:
    from mailboxes import oauth, store
    user = current_user(request)
    admin = is_real_manager(request)
    return {"providers": {p: {"configured": oauth.configured(p)} for p in ("gmail", "outlook")},
            "redirect_uri": oauth.redirect_uri(_origin(request)), "admin": admin,
            **store.visible(user, admin)}


class ConnectBody(BaseModel):
    model_config = {"extra": "forbid"}
    provider: str = Field(pattern="^(gmail|outlook)$")
    shared: bool = False


@router.post("/api/mailbox/connect")
def mailbox_connect(body: ConnectBody, request: Request) -> dict:
    """The provider's consent page for this person (the browser goes there, then comes back to the callback)."""
    from mailboxes import http, oauth, store
    user = _person(request)
    if body.shared and not is_real_manager(request):
        raise HTTPException(status_code=403, detail="Only a company admin connects the shared mailbox.")
    if not oauth.configured(body.provider):
        raise HTTPException(status_code=501, detail=f"{'Google' if body.provider == 'gmail' else 'Microsoft'} sign-in is not set up "
                                                    "for this workspace yet. An admin adds the OAuth app (see the setup guide).")
    try:
        url = oauth.start(body.provider, owner=store.owner_key(user), owner_name=str(user.get("name") or ""),
                          shared=body.shared, redirect=oauth.redirect_uri(_origin(request)))
    except http.ProviderError as e:
        raise HTTPException(status_code=e.status or 502, detail=str(e)) from None
    return {"url": url}


@router.get("/api/mailbox/oauth/callback")
def mailbox_callback(request: Request, code: str = Query(""), state: str = Query(""), error: str = Query("")):
    """Where the provider returns the person. Always lands back on Settings with the outcome in the URL."""
    from mailboxes import http, oauth, store, sync
    user = _person(request)
    if error or not code:
        return RedirectResponse(f"/settings?mailbox=declined#account", status_code=303)
    try:
        row = oauth.finish(state, code, owner=store.owner_key(user))
    except http.ProviderError as e:
        return RedirectResponse(f"/settings?mailbox=error&why={quote(str(e)[:160])}#account", status_code=303)
    except httpx.HTTPError:   # the provider could not be reached to finish the sign-in: the page says so, never a raw error
        return RedirectResponse(f"/settings?mailbox=error&why={quote('The mail provider could not be reached. Try Connect again in a minute.')}#account",
                                status_code=303)
    import threading
    threading.Thread(target=sync.first_sync, args=(row["id"],), name=f"mailbox-first-sync-{row['id']}", daemon=True).start()
    return RedirectResponse(f"/settings?mailbox=connected#{'company' if row['shared'] else 'account'}", status_code=303)


class MailboxPatch(BaseModel):
    model_config = {"extra": "forbid"}
    filter_mode: str | None = Field(None, pattern="^(job|label)$")
    filter_label: str | None = Field(None, max_length=200)
    filter_label_name: str | None = Field(None, max_length=200)


@router.patch("/api/mailbox/{mailbox_id}")
def mailbox_update(mailbox_id: str, body: MailboxPatch, request: Request) -> dict:
    """Which mail comes in: job signals (default) or only one label/folder. Changing the label/folder restarts the
    sync position (a folder's delta belongs to that folder); already-stored mail is never stored twice."""
    from mailboxes import store
    row, _user = _managed(mailbox_id, request)
    fields = {k: v for k, v in body.model_dump().items() if v is not None}
    if fields.get("filter_mode") == "label" and not (fields.get("filter_label") or row["filter_label"]):
        raise HTTPException(status_code=422, detail="Pick the label or folder first.")
    if "filter_label" in fields and fields["filter_label"] != row["filter_label"] or \
            ("filter_mode" in fields and fields["filter_mode"] != row["filter_mode"]):
        fields["cursor"] = ""
    return store.public(store.update(row["id"], **fields))


@router.get("/api/mailbox/{mailbox_id}/labels")
def mailbox_labels(mailbox_id: str, request: Request) -> dict:
    from mailboxes import gmail, http, oauth, outlook
    row, _user = _managed(mailbox_id, request)
    try:
        token = oauth.access_token(row)
        return {"labels": (gmail if row["provider"] == "gmail" else outlook).labels(token)}
    except http.ProviderError as e:
        raise HTTPException(status_code=409 if e.reconnect else 502, detail=str(e)) from None
    except httpx.HTTPError:
        raise HTTPException(status_code=502, detail="The mail provider could not be reached; try again in a minute.") from None


@router.post("/api/mailbox/{mailbox_id}/sync")
def mailbox_sync_now(mailbox_id: str, request: Request) -> dict:
    from mailboxes import store, sync
    row, _user = _managed(mailbox_id, request)
    out = sync.sync_mailbox(row["id"])
    return {**out, "mailbox": store.public(store.get(row["id"]))}


@router.delete("/api/mailbox/{mailbox_id}")
def mailbox_disconnect(mailbox_id: str, request: Request) -> dict:
    """Revoke the grant where the provider allows it, delete the stored tokens and the record. Mail already in the
    Inbox stays: it is the company's job mail."""
    from mailboxes import oauth, store, tokens
    row, _user = _managed(mailbox_id, request)
    revoked = oauth.revoke(row)
    tokens.delete(row["id"])
    store.remove(row["id"])
    return {"disconnected": True, "revoked_at_provider": revoked, "provider": row["provider"]}
