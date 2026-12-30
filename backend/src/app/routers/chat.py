# backend/src/app/routers/chat.py
import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from typing import List, Optional

from app.core.auth import get_current_user_id
from app.service.auth_service import get_current_user_info
from app.service import chat_service
from app.service import conversation_service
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


@router.post("/query")
async def chat_query(
    request: ChatRequest,
    user_id: str = Depends(get_current_user_id),
):
    # 1) Look up user info (active device + display name)
    user_info = get_current_user_info(user_id)
    if not user_info:
        raise HTTPException(status_code=404, detail="User not found.")

    active_device = user_info.get("active_device")
    if not active_device:
        raise HTTPException(status_code=403, detail="Please activate a device first.")

    logger.info("user_id=%s kb_source_id=%s", user_id, (active_device or {}).get("kb_source_id"))

    # 2) Persist user message and resolve conversation_id (before LLM call)
    device_model_id = (active_device or {}).get("device_model_id")
    conv_id = request.conversation_id
    try:
        conv_id, _ = conversation_service.start_or_continue(
            user_id, request.conversation_id, request.message, device_model_id
        )
    except Exception as e:
        logger.exception("Could not save the user message")

    # 3) Adapter: API → internal standard req/ctx
    req = to_chat_query_request(request.message, request.history)
    ctx = to_chat_query_context(
        user_id=user_id,
        user_name=user_info.get("display_name") or user_info.get("email") or "User",
        active_device=active_device,
    )

    # 4) Decide the question type ONCE (rules first, LLM fallback if rules can't tell)
    route = route_query(request.message, llm_cfg=get_llm_config())

    # 5) Call chat service with that route
    try:
        answer = await chat_service.get_chat_response(req, ctx, route=route)
    except chat_service.ChatServiceError:
        # Don't save an error as an AI answer, and don't show internal details
        raise HTTPException(
            status_code=502,
            detail="The AI service isn't available right now. Please try again.",
        )

    # 6) Persist AI response
    ai_msg_id = None
    if conv_id:
        try:
            ai_msg_id = conversation_service.save_ai_response(conv_id, answer)
        except Exception as e:
            logger.exception("Could not save the AI response")

    return {
        "answer": answer,
        "device": active_device,
        "status": "success",
        "conversation_id": conv_id,
        "ai_message_id": ai_msg_id,
        "is_tone_recipe": route == ROUTE_TONE_RECIPE,
    }