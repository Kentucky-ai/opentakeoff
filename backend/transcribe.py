"""Local speech-to-text + walk structuring.

Audio (field recorder files, phone recordings, voice notes) is transcribed ON the
host with mlx-whisper — it never leaves the box and no API key is involved, ours
or the customer's. Transcription is OFF unless the operator points
``SPLINE_MLX_WHISPER`` at an installed binary: a hosted tenant without it says so
(503), and the assistant's mic falls back to the browser's own speech recognition. The transcript is then
structured into Division-9 site-walk findings (RFIs / notes) that flow into the
estimate as ``site_walk_finding`` decisions, so they survive a reparse and
materialize as RFIs once the planset is parsed.

This module is provider-agnostic at the edges: ``transcribe()`` shells to the
mlx-whisper CLI (SPLINE_MLX_WHISPER); ``structure_walk()`` uses the shared
``llm.complete`` routing. Both degrade gracefully when unconfigured.
"""
from __future__ import annotations


import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import config

# Anti-loop transcription settings. The whisper defaults collapse a long, quiet
# jobsite walk into a repeated phrase (verified: a 30-min walk became ~1000×
# "VCT uneven floor"); disabling condition-on-previous-text + silence-aware
# hallucination cutoff recovers the real narration.
_PRIME_GENERAL = (
    "Commercial construction jobsite walk. The estimator describes the work of their trade: rooms, areas, "
    "quantities, materials, tags like P-1, E-101 or RF-1, schedules and specifications, existing conditions, "
    "demo, by others and exclusions, and who performs each part of the work."
)
# A flooring company's walk (it bids flooring): its vocabulary primes the transcription.
_PRIME = (
    "Commercial Division 9 flooring jobsite walk. The estimator describes terrazzo, "
    "tile, VCT, LVT, LVP, carpet, hardwood, resilient base, substrate, slab, and finish "
    "tags like LVT-1, CPT-1, RB-1. Floor-prep vocabulary: grind, shot-blast, self-leveler "
    "(SLU), skim coat, moisture mitigation, demo, remove existing, prepare the slab to "
    "receive finishes, by others, exclusion. The estimator calls out room numbers, areas, "
    "transitions, and existing conditions, and states who performs the floor prep."
)


def _prime() -> str:
    """The flooring vocabulary only for a company that bids flooring (owner 2026-10-31); every other walk is neutral."""
    try:
        import suites
        return _PRIME if suites.company_bids("flooring") else _PRIME_GENERAL
    except Exception:  # noqa: BLE001 - transcription never fails for the prompt
        return _PRIME_GENERAL


def _whisper_bin() -> str:
    """The mlx-whisper binary — only when the operator configured one explicitly.
    config.WHISPER_BIN carries a developer-machine default that must never switch
    transcription on for a hosted tenant by accident."""
    return os.getenv("SPLINE_MLX_WHISPER", "").strip()


def is_available() -> bool:
    """True when an explicitly configured mlx-whisper binary is present on this host."""
    b = _whisper_bin()
    return bool(b) and Path(b).exists()


def transcribe(audio_path: str | Path, *, timeout: float | None = None) -> str:
    """Transcribe one audio file locally and return the plain-text transcript.

    Raises RuntimeError if mlx-whisper isn't installed on this host (so the API
    can return a clear 503 rather than a stack trace)."""
    audio_path = Path(audio_path)
    if not audio_path.exists():
        raise RuntimeError(f"audio file not found: {audio_path}")
    if not is_available():
        raise RuntimeError(
            "speech-to-text is not installed on this host (set SPLINE_MLX_WHISPER to an "
            "mlx-whisper binary to turn it on)"
        )
    with tempfile.TemporaryDirectory() as td:
        name = "out"
        cmd = [
            _whisper_bin(), str(audio_path),
            "--model", config.WHISPER_MODEL,
            "--language", "en",
            "--initial-prompt", _prime(),
            "--condition-on-previous-text", "False",
            "--hallucination-silence-threshold", "2.0",
            "--no-speech-threshold", "0.5",
            "--word-timestamps", "True",
            "--output-dir", td,
            "--output-name", name,
            "--output-format", "txt",
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("transcription timed out; try a shorter recording or type your message") from exc
        if proc.returncode != 0:
            raise RuntimeError(f"transcription failed: {proc.stderr.strip()[:400]}")
        txt = Path(td) / f"{name}.txt"
        if not txt.exists():
            # mlx-whisper occasionally names by the input stem — fall back to any .txt
            cands = list(Path(td).glob("*.txt"))
            if not cands:
                raise RuntimeError("transcription produced no text output")
            txt = cands[0]
        return txt.read_text().strip()


# ── Structuring the transcript into estimate findings ────────────────────────

_WALK_TOOL = {
    "name": "submit_walk_findings",
    "description": "Return the structured Division-9 findings from a jobsite-walk transcript.",
    "input_schema": {
        "type": "object",
        "properties": {
            "summary": {"type": "string", "description": "2-3 sentence plain-language summary of the walk."},
            "findings": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "room": {"type": "string", "description": "Room number/name exactly as spoken (e.g. '214', 'Corridor C1'). Empty string if none was stated."},
                        "area": {"type": "string", "description": "Zone/area descriptor when it is not a numbered room (e.g. 'main lobby', 'east wing restrooms'). Empty string if a room number covers it."},
                        "product": {"type": "string", "description": "Finish tag or product called out (e.g. 'LVT-1', 'polished concrete', 'RB-1'). Empty string if none. Do NOT bury the product in rationale."},
                        "title": {"type": "string", "description": "Short, specific finding title (do not repeat the room number here — it is captured in 'room')."},
                        "rationale": {"type": "string", "description": "What was observed/said and why it matters for pricing or scope."},
                        "priority": {"type": "string", "enum": ["blocking", "high", "medium", "low"]},
                        "kind": {"type": "string", "enum": ["rfi", "note", "exclusion", "prep"],
                                 "description": "rfi=needs clarification before pricing; note=observed condition; exclusion=by-others / out of our scope; prep=a floor-prep scope/responsibility observation (set prep_responsibility)."},
                        "prep_responsibility": {"type": "string", "enum": ["sfg_prep", "by_others_prep", "others_prep_structure_then_sfg", "unknown"],
                                 "description": "Who performs the floor prep. sfg_prep=we (the bidder) prep the floor to receive finishes (in scope); by_others_prep=floor prep done by others (exclusion); others_prep_structure_then_sfg=others prepare the structure/substrate then we prep the floor; unknown=not stated. Use 'unknown' for non-prep findings."},
                    },
                    "required": ["title", "rationale", "kind"],
                },
            },
        },
        "required": ["findings"],
    },
}

_WALK_SYSTEM = (
    "You are an estimator for a commercial Division-9 finishes subcontractor (the bidder). Turn a raw, conversational jobsite-walk transcript into "
    "structured findings the estimator can act on. The estimator walks the space room by "
    "room, calls out finishes/products, and states WHO performs the floor prep.\n\n"
    "ORGANIZE BY LOCATION. Attach every finding to the room (or area) it belongs to. Put "
    "the room number/name in 'room' (or 'area' when it is not a numbered room) — never leave "
    "both blank when a location was stated. Put the finish tag / product in 'product', not in "
    "the title or rationale.\n\n"
    "FLOOR-PREP RESPONSIBILITY is the core of this walk. For any statement about preparing the "
    "floor to receive finishes, set kind='prep' and prep_responsibility:\n"
    "- 'sfg_prep' — the bidder preps the floor/substrate to receive finishes (IN SCOPE; kind='prep').\n"
    "- 'by_others_prep' — the floor prep is done by others → this is an EXCLUSION (kind='exclusion').\n"
    "- 'others_prep_structure_then_sfg' — others prepare the structure/substrate first, THEN the bidder "
    "preps the floor to receive finish. Keep kind='prep' and note that a handoff RFI is warranted "
    "to confirm the boundary.\n"
    "Use prep_responsibility='unknown' for findings that are not about floor prep.\n\n"
    "ROUTING:\n"
    "- kind='rfi' — genuine unknowns that affect pricing/scope and need an answer before bid.\n"
    "- kind='exclusion' — by-others / out-of-scope items (incl. by_others_prep).\n"
    "- kind='prep' — floor-prep scope/responsibility observations (set prep_responsibility).\n"
    "- kind='note' — observed conditions worth recording that need no action.\n\n"
    "STANDING RULES (honor verbatim):\n"
    "- Asbestos / hazardous material: never assert presence or absence — note suspect existing "
    "material neutrally and treat testing/abatement as by-others (kind='exclusion').\n"
    "- Moisture / slab vapor: raise as an RFI framed as a clarification/alternate, NOT a blocker.\n"
    "- Substrate: capture exactly what was observed; never auto-assume.\n"
    "- Wall cladding / wall finishes: out of scope (kind='exclusion').\n\n"
    "DISCIPLINE:\n"
    "- Resolve corrections in favor of the LATEST statement ('scratch that, actually…').\n"
    "- Do NOT invent measurements, products, or scope that were not spoken.\n"
    "- RELEVANCE GUARD: omit anything that does not affect scope, pricing, prep, or a "
    "clarification — no logistics chatter, filler, small talk, or repeated phrases.\n"
    "Be specific and concise."
)


def structure_walk(transcript: str, project_name: str = "") -> dict[str, Any]:
    """Structure a transcript into {summary, findings[]} via the shared LLM routing.

    findings[].kind ∈ {rfi, note, exclusion}. Returns {} on an empty transcript."""
    import llm

    text = (transcript or "").strip()
    if not text:
        return {"summary": "", "findings": []}
    head = f"Project: {project_name}\n\n" if project_name else ""
    resp = llm.complete(
        llm.Task.REASON,
        system=_WALK_SYSTEM,
        messages=[{"role": "user", "content": f"{head}Walk transcript:\n\n{text}"}],
        max_tokens=4096,
        tools=[_WALK_TOOL],
        tool_choice={"type": "tool", "name": "submit_walk_findings"},
        log_kind="walk_structure",
    )
    for block in resp.content:
        if getattr(block, "type", "") == "tool_use" and block.name == "submit_walk_findings":
            data = block.input or {}
            return {"summary": data.get("summary", ""), "findings": data.get("findings", []) or []}
    return {"summary": "", "findings": []}


