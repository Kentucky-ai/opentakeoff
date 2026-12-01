"""Whether the model answering a turn reads images. Kentucky AI's /v1/models states it per model
(capabilities.vision); without that answer a short local list names the text-only models. Live 2026-11-21: the assistant
called get_candidates_image on deepseek-chat, the platform refused the turn ("This model does not take images.") and the
estimator read "the model provider did not complete this response"."""
from __future__ import annotations

import logging

log = logging.getLogger("spline")

TEXT_ONLY = ("deepseek-chat", "deepseek-reasoner", "gpt-oss-120b")


def _platform_models() -> dict:
    """{model id: {"vision": bool}} as the company's model list states it: the one reader of the platform's
    capabilities.vision (llm._kentucky_vision, over kentucky_link's /v1/models rows, which the provider gate uses too);
    {} when it cannot say."""
    try:
        import llm
        return {k: {"vision": v} for k, v in llm._kentucky_vision().items()}
    except Exception:   # noqa: BLE001 - no answer: the local list decides
        log.debug("model capabilities not read", exc_info=True)
        return {}


def sees_images(model: str) -> bool:
    """False when the platform says this model takes no images, or (platform silent) it is a known text-only model."""
    name = str(model or "").strip()
    if not name:
        return True
    caps = _platform_models().get(name)
    if isinstance(caps, dict) and "vision" in caps:
        return bool(caps["vision"])
    return not any(name == t or name.startswith(t + "-") for t in TEXT_ONLY)


TEXT_ONLY_NOTE = ("This model reads text only, so image tools are off this turn. Use the text tools instead (candidate "
                  "quantity previews, room_facts, sheet text), or ask the person to look at the sheet.")
