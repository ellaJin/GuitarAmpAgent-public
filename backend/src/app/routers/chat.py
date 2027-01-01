# backend/src/app/routers/chat.py
import json
import logging

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import List, Optional

from app.core.auth import get_current_user_id
from app.service.auth_service import get_current_user_info
from app.service import chat_service
from app.service import conversation_service
from app.service import guest_service
from app.service import quota_service
from app.adapters.chat_adapter import to_chat_query_request, to_chat_query_context
from app.service.chat_router import route_query, ROUTE_TONE_RECIPE
from app.llm.guitar_fx_agent.config import get_llm_config

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["Chat"])


class Message(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    # 1 to 2000 characters: blocks empty messages and very long ones that cost a lot
    message: str = Field(..., min_length=1, max_length=2000)
    history: List[Message] = Field(default_factory=list)
    conversation_id: Optional[str] = None


def _prepare_chat(request: ChatRequest, user_id: str):
    """Shared steps for /query and /stream:
    check the user and device, save the user message, build req/ctx, pick the route."""
    # 1) Look up user info (active device + display name)
    user_info = get_current_user_info(user_id)
    if not user_info:
        raise HTTPException(status_code=404, detail="User not found.")

    active_device = user_info.get("active_device")
    if not active_device:
        raise HTTPException(status_code=403, detail="Before you start to talk to AI, please add your device.")

    logger.info("user_id=%s kb_source_id=%s", user_id, (active_device or {}).get("kb_source_id"))

    # Guests: limited number of messages, and chats are not saved
    guest_left = None
    if guest_service.is_guest(user_info):
        guest_left = guest_service.use_guest_message(user_id)
        if guest_left < 0:
            raise HTTPException(
                status_code=429,
                detail=(
                    f"Guest limit reached ({guest_service.MAX_GUEST_MESSAGES} messages). "
                    "Please sign up to keep chatting."
                ),
            )

    # Daily usage limit (queries + tokens) for every user: reserves one query slot
    # now, or raises 429. Done after the device check, so "please activate a device"
    # doesn't use up a slot. If the AI call fails later, the slot is refunded.
    quota_service.enforce_and_consume_query_quota(user_id, is_guest=guest_left is not None)

    # 2) Persist user message and resolve conversation_id (before LLM call)
    #    Skipped for guests (conv_id stays None, so the AI answer isn't saved either)
    device_model_id = (active_device or {}).get("device_model_id")
    conv_id = None if guest_left is not None else request.conversation_id
    if guest_left is None:
        try:
            conv_id, _ = conversation_service.start_or_continue(
                user_id, request.conversation_id, request.message, device_model_id
            )
        except Exception:
            logger.exception("Could not save the user message")

    # 3) Adapter: API -> internal standard req/ctx
    req = to_chat_query_request(request.message, request.history)
    ctx = to_chat_query_context(
        user_id=user_id,
        user_name=user_info.get("display_name") or user_info.get("email") or "User",
        active_device=active_device,
        is_guest=guest_left is not None,
    )

    # 4) Decide the question type ONCE (rules first, LLM fallback if rules can't tell)
    route = route_query(request.message, llm_cfg=get_llm_config())
    return active_device, conv_id, req, ctx, route, guest_left


def _save_ai_answer(conv_id: Optional[str], answer: str):
    if not conv_id or not answer:
        return None
    try:
        return conversation_service.save_ai_response(conv_id, answer)
    except Exception:
        logger.exception("Could not save the AI response")
        return None


AI_UNAVAILABLE = "The AI service isn't available right now. Please try again."


@router.post("/query")
async def chat_query(
    request: ChatRequest,
    user_id: str = Depends(get_current_user_id),
):
    """Old way: wait for the full answer, then return it at once."""
    active_device, conv_id, req, ctx, route, guest_left = _prepare_chat(request, user_id)

    try:
        answer, tokens_used = await chat_service.get_chat_response(req, ctx, route=route)
    except chat_service.ChatServiceError:
        # Give the query slot back, so a backend error doesn't use up the user's daily limit.
        # Don't save an error as an AI answer, and don't show internal details.
        quota_service.refund_query(user_id)
        raise HTTPException(status_code=502, detail=AI_UNAVAILABLE)
    quota_service.record_token_usage(user_id, tokens_used)

    ai_msg_id = _save_ai_answer(conv_id, answer)

    return {
        "answer": answer,
        "device": active_device,
        "status": "success",
        "conversation_id": conv_id,
        "ai_message_id": ai_msg_id,
        "is_tone_recipe": route == ROUTE_TONE_RECIPE,
        "guest_messages_left": guest_left,  # None for normal users
    }


def _event(data: dict) -> str:
    # One JSON object per line (NDJSON). The frontend reads it line by line.
    return json.dumps(data, ensure_ascii=False, default=str) + "\n"


@router.post("/stream")
async def chat_stream(
    request: ChatRequest,
    user_id: str = Depends(get_current_user_id),
):
    """New way: send the answer piece by piece while the AI writes it (like ChatGPT).
    Events: start -> status / token, token, ... -> done   (or error)"""
    _device, conv_id, req, ctx, route, guest_left = _prepare_chat(request, user_id)

    async def events():
        yield _event({
            "type": "start",
            "conversation_id": conv_id,
            "is_tone_recipe": route == ROUTE_TONE_RECIPE,
            "guest_messages_left": guest_left,  # None for normal users
        })

        parts = []
        tokens_used = 0
        try:
            async for item in chat_service.stream_chat_response(req, ctx, route=route):
                if isinstance(item, dict):
                    if "tokens" in item:
                        # Token count for the usage limit, not shown to the user
                        tokens_used += item["tokens"] or 0
                        continue
                    # Progress message, e.g. "Searching the manual..." (not part of the answer)
                    yield _event({"type": "status", "text": item.get("status", "")})
                    continue
                parts.append(item)
                yield _event({"type": "token", "text": item})
        except chat_service.ChatServiceError:
            quota_service.refund_query(user_id)   # failed: give the query slot back
            quota_service.record_token_usage(user_id, tokens_used)
            yield _event({"type": "error", "message": AI_UNAVAILABLE})
            return

        quota_service.record_token_usage(user_id, tokens_used)

        # Save the full answer only after streaming is finished
        ai_msg_id = _save_ai_answer(conv_id, "".join(parts))
        yield _event({"type": "done", "ai_message_id": ai_msg_id})

    return StreamingResponse(
        events(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
