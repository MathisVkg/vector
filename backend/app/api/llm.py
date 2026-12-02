"""The assistant's status (login required): on/off, reachable, models, last latency."""

from fastapi import APIRouter

from app.llm_gateway.status import LlmStatus, get_status

router = APIRouter(tags=["llm"])


@router.get("/llm/status", response_model=LlmStatus)
async def llm_status() -> LlmStatus:
    """Cached for 30 s; the server is probed with `GET {base}/models` (3 s timeout)."""
    return await get_status()
