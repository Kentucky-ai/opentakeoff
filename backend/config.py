"""Runtime configuration, loaded from environment / .env."""
from __future__ import annotations

import os
from pathlib import Path


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        os.environ.setdefault(key.strip(), val.strip())


BACKEND_DIR = Path(__file__).resolve().parent
APP_DIR = BACKEND_DIR.parent

_load_dotenv(BACKEND_DIR / ".env")

# NO AI PROVIDER KEYS. Every in-app model call runs on Kentucky AI hosted models through the Kentucky AI account
# (kentucky_ai.py). A provider key in the environment (Anthropic, Gemini, OpenAI, Cerebras) is never read. Names present are
# reported (never their values) so a misplaced key is visible at startup and on /diag.
SERVER_AI_KEY_VARS = ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "CEREBRAS_API_KEY")
ANTHROPIC_API_KEY = ""


def server_ai_keys_present() -> list[str]:
    """Names of provider-key variables set in this process's environment (all ignored)."""
    return [n for n in SERVER_AI_KEY_VARS if os.getenv(n, "").strip()]


AUTH_TOKEN = os.getenv("SPLINE_AUTH_TOKEN", "").strip()

# Agent (MCP) access — a separate shared secret for machine callers that act ON
# BEHALF of an AI agent (the MCP stdio server), sent as
# X-Spline-Agent-Token. Distinct from AUTH_TOKEN (the service bridge) so
# either credential can be rotated/revoked alone and the actor stamped on
# capture/corrections stays truthful ("agent:mcp", never "service"). Unset =
# the agent path is OFF: any request presenting the header gets 401.
AGENT_TOKEN = os.getenv("SPLINE_AGENT_TOKEN", "").strip()

# SAM2 click-to-room. Points at a directory holding the
# sam2_room_{encoder,decoder}.onnx pair (never in git). Unset = the sam2 engine is OFF and
# agent-trace-room engine="sam2" answers 503; the flood path is untouched
# either way, so rollback is unsetting one env var.
SAM_MODELS_DIR = os.getenv("SPLINE_SAM_MODELS", "").strip()

# Fragment gate (2026-08-08 autopsy): a sam2 proposal whose decoder self-
# reports IoU below this threshold is withheld and the click falls through to
# the flood tier — on the v5 holdout, 0.55 catches 19 of 40 unusable rooms at
# the cost of 1 usable one. Unset/0 = gate OFF (every proposal shows). Canvas-
# side only: explicit engine="sam2" agent calls are never gated, so the trace
# ruler keeps measuring the raw model.
try:
    SAM_MIN_IOU = float(os.getenv("SPLINE_SAM_MIN_IOU", "0") or 0)
except ValueError:
    SAM_MIN_IOU = 0.0

# The RETRY threshold is a separate, higher bar than the accept gate above, and
# the split is the whole point: below it a point proposal is not rejected, it is
# re-prompted as a box off the flood enclosure (the path that took large-room
# fragmentation 10/270 -> 0/270). A trigger that routes to a retry costs one
# decode; a trigger that routes to a rejection costs a wrong ring — so the two
# numbers must not share a constant. Threshold sweep on the 270-room val split
# (predicted-IoU head vs true fragments, area_ratio<0.5): 0.55 catches 2/10 at
# 0.8% false-trigger, 0.65 -> 6/10 at 11.2%, 0.70 -> 9/10 at 21.2%, and 0.72 /
# 0.75 buy no additional fragment for +2.3 / +3.0pt of wasted retries. 0.70 is
# the knee; the 10th fragment self-reports 0.824 and is not worth 0.85's 29.2%.
# Unset = 0.70 whenever the accept gate is armed, so arming SPLINE_SAM_MIN_IOU
# alone still gets the retry behavior; never below the accept gate.
try:
    _retry_env = os.getenv("SPLINE_SAM_RETRY_IOU", "")
    SAM_RETRY_IOU = float(_retry_env) if _retry_env else (0.70 if SAM_MIN_IOU > 0 else 0.0)
except ValueError:
    SAM_RETRY_IOU = 0.70 if SAM_MIN_IOU > 0 else 0.0
SAM_RETRY_IOU = max(SAM_RETRY_IOU, SAM_MIN_IOU)

# ── Auth / roles ─────────────────────────────────────────────────────────────
# Every seat signs in by email + password (otp_users.py); anonymous callers are refused.
SESSION_SECRET = os.getenv("SPLINE_SESSION_SECRET", "").strip() or AUTH_TOKEN or "spline-dev-secret-change-me"

# Mark the session cookie Secure (HTTPS-only). Keep OFF for plain-HTTP access
# in local dev); turn ON (SPLINE_SECURE_COOKIES=1) whenever the app is served over
# HTTPS — a Secure cookie is silently dropped by browsers over HTTP.
SECURE_COOKIES = os.getenv("SPLINE_SECURE_COOKIES", "").strip().lower() in ("1", "true", "yes")

# Public base URL of THIS app (e.g. https://acme.example.com, or
# http://localhost:5173 in dev). Used to build absolute links such as the read-only
# share report. Blank = links are relative.
PUBLIC_URL = os.getenv("SPLINE_PUBLIC_URL", "").strip()


def _names(env_key: str, default: str) -> list[str]:
    return [s.strip() for s in os.getenv(env_key, default).split(",") if s.strip()]


# Role lists from the environment. The tenant's real roster is its email seats
# (otp_users.roster(), loaded below); these stay empty unless a deployment names
# people explicitly.
MANAGERS = _names("SPLINE_MANAGERS", "")
ESTIMATORS = _names("SPLINE_ESTIMATORS", "")
# Owner = read-only company view. The order below makes ``owner`` win over any other
# list a name also appears in. Owner gets full read visibility but no write/admin
# surfaces (those gate on is_real_manager).
OWNERS = _names("SPLINE_OWNERS", "")
# Lead = an estimator who works across the whole board: sees, edits and archives
# every project, but gets none of the manager surfaces (department dashboard, AI
# spend, bid-source filters, key fingerprints, agent-correction sign-off) and can
# permanently delete only projects that are their own.
LEADS = _names("SPLINE_LEADS", "")
# Precedence (last write wins): estimator → lead → manager → owner.
ROSTER: dict[str, str] = {n: "estimator" for n in ESTIMATORS}
ROSTER.update({n: "lead" for n in LEADS})
ROSTER.update({n: "precon_manager" for n in MANAGERS})
ROSTER.update({n: "owner" for n in OWNERS})

# Risk engine — shelved until it is built out properly. One kill switch, deliberately
# NOT a per-project toggle: both run_risk call sites gate on this, so no stored
# ai_settings.risk on any project keeps spending tokens, and un-shelving is this one
# env var. The engine code, model fields, and old models' risk registers all stay intact.
RISK_ENGINE = os.getenv("SPLINE_RISK_ENGINE", "").strip().lower() in ("1", "true", "yes")

WORKSPACE_DIR = Path(
    os.getenv("SPLINE_WORKSPACE", "").strip() or (APP_DIR / "workspace")
).resolve()
PROJECTS_DIR = WORKSPACE_DIR / "projects"

# The roster is the tenant's own email seats, and login is always required. Filled IN
# PLACE so every `from config import ROSTER` holder (users.py) sees the same dict.
import otp_users as _otp_users  # noqa: E402

LOGIN_REQUIRED = True
# OTP_LOCAL=1: single-user local server (local_mode.py) — loopback only, one implicit seat, hosted integrations off.
import local_mode as _local_mode  # noqa: E402
LOCAL_MODE = _local_mode.enabled()
ROSTER.clear()
if os.getenv("OTP_MULTI_REPLICA", "0") != "1":
    ROSTER.update(_otp_users.roster())

STATIC_DIR = BACKEND_DIR / "static"
RULES_DIR = APP_DIR / "rules"

# ── AI cost guardrails ───────────────────────────────────────────────────────
# Generous defaults so normal generation never blocks; tighten via env if needed.
# Reads ai_calls.jsonl (written by backend/ai_log.py); cost = tokens × posted price.
def _float_env(key: str, default: float) -> float:
    try:
        v = os.getenv(key, "").strip()
        return float(v) if v else default
    except ValueError:
        return default


AI_PROJECT_USD_CAP = _float_env("SPLINE_AI_PROJECT_USD_CAP", 50.0)   # per-project, rolling 24h
AI_DAILY_USD_CAP   = _float_env("SPLINE_AI_DAILY_USD_CAP",   200.0)  # whole app, rolling 24h



# ── Local speech-to-text (mlx-whisper) ───────────────────────────────────────
# Audio (field recorder files, phone recordings) is transcribed ON the host via
# mlx-whisper — it never leaves the box. SPLINE_MLX_WHISPER points at the mlx_whisper
# binary; transcription reports itself unavailable when the binary is missing.
WHISPER_BIN   = os.getenv("SPLINE_MLX_WHISPER", "").strip() or str(Path.home() / ".local/bin/mlx_whisper")
WHISPER_MODEL = os.getenv("SPLINE_WHISPER_MODEL", "").strip() or "mlx-community/whisper-large-v3-turbo"


# the release version, from the desktop shell (OTP_APP_VERSION); a dev server or the cloud keeps the placeholder
VERSION = (os.getenv("OTP_APP_VERSION", "").strip() or "0.1.0")
APP_NAME = "OpenTakeoff"
