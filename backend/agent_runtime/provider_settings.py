"""Which of the company's Kentucky AI models runs the app's AI; no other provider and no key.

Every in-app AI task (the Assistant, extraction, page reads, parsing, everything in llm.py and every
claude.get_client() caller) runs through Kentucky AI and is billed to the company. The credential is the signed-in
account (kentucky_link.credential); the app takes no API key. The only setting is which of the company's Marketplace LLMs to
use. The app accepts no AI provider key; files an older version saved (an Anthropic or Cerebras key, a provider
choice) are removed at start (``clear_legacy_ai_keys``). A person's own AI subscription is not an app setting: they
connect their own agent (Claude Code, Codex, Cursor, ChatGPT) to the OpenTakeoff MCP server.
"""
import json
import durable
import os
from pathlib import Path
import tempfile

import config

PROVIDER = "kentucky"
KENTUCKY_DEFAULT_MODEL = os.getenv("KENTUCKY_AI_ASSISTANT_MODEL", "claude-sonnet-5-5")
LEGACY_FILES = ("anthropic_key.enc", "cerebras_key.enc", "kentucky_marketplace_key.enc", "kentucky_key.enc")
LABEL = "Kentucky AI"


def _path():
    return Path(config.WORKSPACE_DIR) / "assistant_provider.json"


def _record():
    try:
        record = json.loads(_path().read_text())
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) and record.get("provider") == PROVIDER else None


def _kentucky_model(record):
    chosen = (record or {}).get("model")
    if chosen:
        return chosen
    try:
        import kentucky_link
        for row in kentucky_link.rows():
            if row.get("kind") in ("llm", "model", "chat") and row.get("id") and "floor" not in str(row["id"]):
                return str(row["id"])
    except Exception:  # noqa: BLE001
        pass
    return KENTUCKY_DEFAULT_MODEL


def kentucky_credential():
    """(token, source) for Kentucky AI: the signed-in account."""
    try:
        import kentucky_link
        return kentucky_link.credential()
    except Exception:  # noqa: BLE001
        return "", ""


def selection():
    return {"provider": PROVIDER, "model": _kentucky_model(_record())}


def set_provider(provider, *, model=None):
    if provider != PROVIDER:
        raise ValueError("unsupported provider")
    record = {"version": 3, "provider": PROVIDER}
    if model:
        record["model"] = str(model).strip()[:200]
    path = _path(); path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, tmp = tempfile.mkstemp(prefix="assistant-provider-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w") as stream:
            json.dump(record, stream)
            stream.flush(); os.fsync(stream.fileno())
        durable.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def configured(selected=None):
    token, source = kentucky_credential()
    return bool(token) or source == "account_offline"


def supports_images(selected=None):
    return True


def clear_legacy_ai_keys():
    """AI keys an older version saved (Anthropic, Cerebras) are never used: remove them, and an old provider choice
    with them. Returns what was removed (names only)."""
    removed = []
    secrets = Path(config.WORKSPACE_DIR) / "secrets"
    for name in LEGACY_FILES:
        path = secrets / name
        if path.exists():
            try:
                from collab.workspace import delete_document
                delete_document(path)
            except Exception:  # noqa: BLE001
                path.unlink(missing_ok=True)
            removed.append(name.removesuffix("_key.enc"))
    try:
        raw = json.loads(_path().read_text())
    except (OSError, ValueError):
        raw = {"provider": "unreadable"} if _path().exists() else None
    if raw is not None and (not isinstance(raw, dict) or raw.get("provider") != PROVIDER):
        _path().unlink(missing_ok=True)
        removed.append("provider_choice")
    return removed


def status():
    selected = selection()
    _, source = kentucky_credential()
    return {**selected, "label": LABEL, "configured": configured(selected), "supports_images": True, "local": True,
            "kentucky": {"source": "account" if source == "account_offline" else source, "model": selected["model"]}}
