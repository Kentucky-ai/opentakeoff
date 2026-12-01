"""Which of the company's Kentucky AI models runs the app's AI. The app takes no AI key and no other provider."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from agent_runtime import provider_settings
from deps import current_user, require_auth

router = APIRouter()


class ProviderBody(BaseModel):
    model_config = ConfigDict(extra="allow")
    provider: Literal["kentucky"] | str
    model: str | None = None


def admin(request):
    if current_user(request).get("role") != "precon_manager":
        raise HTTPException(403, "Only a signed-in account admin can configure the assistant provider")


@router.get("/api/settings/assistant-provider")
def provider_status(_: None = Depends(require_auth)):
    return provider_settings.status()


@router.put("/api/settings/assistant-provider")
def configure_provider(body: ProviderBody, request: Request, _: None = Depends(require_auth)):
    admin(request)
    extra = set((body.model_extra or {}).keys())
    if body.provider != "kentucky" or extra & {"key", "api_key", "token"}:
        raise HTTPException(409, "The app takes no AI key: AI runs through Kentucky AI, billed to your company. "
                                 "Sign in under Settings → Account & AI.")
    provider_settings.set_provider("kentucky", model=body.model)
    return provider_settings.status()
