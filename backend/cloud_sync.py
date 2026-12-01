"""Google Drive / Microsoft 365 project sync (the open-source app's Drive and OneDrive sync, OpenTakeoff lib/google,
lib/msgraph, lib/sync), as Premium runs it: the browser talks to the person's own Drive or document library with the
person's own sign-in (Google Identity Services token client; MSAL), and nothing goes through this server or Kentucky
AI. Free for every account, like the open-source app.

Like the open-source build, the feature is dark until the deployment names its own OAuth apps — here at run time (so a
packaged desktop app can be configured), never a key in the code:

    OTP_GOOGLE_CLIENT_ID   a Google OAuth web client id (public by design: a browser token client has no secret)
    OTP_GOOGLE_HD          optional: the Google Workspace domain hint for the account chooser
    OTP_MSAL_CLIENT_ID     an Entra (Azure AD) SPA app registration's client id
    OTP_MSAL_TENANT        tenant id or domain (default "organizations")
    OTP_GRAPH_DRIVE_ID     the document library's Microsoft Graph drive id
    OTP_GRAPH_FOLDER_ID    the folder in it (default "root")

When either provider is configured, the CSP lets the browser reach that provider's sign-in and API hosts (and only
those)."""
from __future__ import annotations

import os

GOOGLE_HOSTS = {"script": ["https://accounts.google.com"], "connect": ["https://www.googleapis.com", "https://accounts.google.com"],
                "frame": ["https://accounts.google.com"]}
MS_HOSTS = {"script": [], "connect": ["https://graph.microsoft.com", "https://login.microsoftonline.com"],
            "frame": ["https://login.microsoftonline.com"]}


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def config() -> dict:
    """What the browser needs to sign in and find the library; empty strings when a provider is not configured."""
    google = {"client_id": _env("OTP_GOOGLE_CLIENT_ID"), "hd": _env("OTP_GOOGLE_HD")}
    ms = {"client_id": _env("OTP_MSAL_CLIENT_ID"), "tenant": _env("OTP_MSAL_TENANT") or "organizations",
          "drive_id": _env("OTP_GRAPH_DRIVE_ID"), "folder_id": _env("OTP_GRAPH_FOLDER_ID") or "root"}
    return {"google": google if google["client_id"] else None,
            "microsoft": ms if ms["client_id"] and ms["drive_id"] else None}


def csp_sources() -> dict[str, list[str]]:
    """Extra CSP sources per directive kind ("script", "connect", "frame") for the configured providers."""
    cfg = config()
    out: dict[str, list[str]] = {"script": [], "connect": [], "frame": []}
    for on, hosts in ((cfg["google"], GOOGLE_HOSTS), (cfg["microsoft"], MS_HOSTS)):
        if on:
            for k, v in hosts.items():
                out[k] += [h for h in v if h not in out[k]]
    return out
