"""The assistant's status (login required): on/off, reachable, models, last latency."""

from fastapi import APIRouter

from app.llm_gateway.status import LlmStatus, get_status

router = APIRouter(tags=["llm"])


@router.get("/llm/status", response_model=LlmStatus)
async def llm_status() -> LlmStatus:
    """Answered from memory at once (TASK-018): a background probe (`GET {base}/models`,
    1.5 s timeout) runs every 60 s and after a failed call; `checking` until the first one."""
    return get_status()
