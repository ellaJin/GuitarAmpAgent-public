# app/service/chat_service.py
import logging
from typing import List, Optional, Tuple

from app.llm.tool_factory import ToolFactory
from app.llm.agents.deep_agent import build_deep_agent
from app.schemas.chat import ChatQueryRequest, ChatQueryContext

from app.service.chat_router import (
    route_query,
    ROUTE_INVENTORY,
    ROUTE_MANUAL_QA,
    ROUTE_TONE_RECIPE,
    ROUTE_OTHER,
)
from app.db import get_db_con

from app.service.chat_handlers.inventory_handler import handle_inventory
from app.service.chat_handlers.manual_qa_handler import handle_manual_qa
from app.service.chat_handlers.tone_recipe_handler import handle_tone_recipe

logger = logging.getLogger(__name__)


class ChatServiceError(Exception):
    """Raised when the chat service can't produce an answer (e.g. the AI call failed)."""


# Memory management: only send the most recent messages to the AI.
# Long chats made every request slower and cost more tokens.
MAX_HISTORY_MESSAGES = 10


def _history_to_messages(req: ChatQueryRequest) -> List[Tuple[str, str]]:
    messages: List[Tuple[str, str]] = []
    if not req.chat_history:
        return messages

    for m in req.chat_history[-MAX_HISTORY_MESSAGES:]:
        if m.role == "user":
            messages.append(("human", m.content))
        else:
            messages.append(("ai", m.content))
    return messages


def _dedupe_preserve_order(items: List[str]) -> List[str]:
    seen = set()
    out = []
    for x in items:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


async def _run_deep_agent(
    req: ChatQueryRequest,
    ctx: ChatQueryContext,
    system_prompt: Optional[str] = None,
    task: str = "default",
) -> str:
    """
    你原来的 deep_agent 流程抽出来，方便 manual_qa handler 复用/将来扩展。
    """
    # tools = ToolFactory.get_tools(ctx.user_id, ctx.kb_source_id)
    tools = ToolFactory.get_tools(ctx.user_id, ctx.active_device)
    graph = build_deep_agent(tools, task=task)

    logger.info("tools=%s", [getattr(t, "name", str(t)) for t in tools])

    context_system = (
        "Current User Context:\n"
        f"- User Name: {ctx.user_name}\n"
        f"- Active Device: {ctx.active_device}\n\n"
        f"Prioritize using tools for device: {ctx.active_device}."
    )

    messages = _history_to_messages(req)
    system_messages = [("system", context_system)]
    if system_prompt:
        # Extra task-specific rules, e.g. the manual Q&A prompt from manual_qa.py
        system_messages.append(("system", system_prompt))
    messages = system_messages + messages
    messages.append(("human", req.user_input))

    result_state = await graph.ainvoke({"messages": messages})
    msgs = result_state.get("messages", [])

    tool_names: List[str] = []
    for m in msgs:
        tc = getattr(m, "tool_calls", None)
        if tc:
            for c in tc:
                name = c.get("name") if isinstance(c, dict) else getattr(c, "name", None)
                if name:
                    tool_names.append(name)

        name2 = getattr(m, "name", None)
        if name2:
            tool_names.append(name2)

    tool_names = _dedupe_preserve_order(tool_names)
    logger.info("tools_used=%s", tool_names or "none")

    if not msgs:
        return "Sorry, I couldn't understand your question. Could you rephrase it?"

    last_msg = msgs[-1]
    return getattr(last_msg, "content", None) or str(last_msg)


async def get_chat_response(
    req: ChatQueryRequest,
    ctx: ChatQueryContext,
    route: Optional[str] = None,
) -> str:
    """
    Send the question to the right handler.
    `route` is decided once in routers/chat.py and passed in, so the router
    (and its LLM fallback) doesn't run twice for the same question.
    """
    try:
        if route is None:
            route = route_query(req.user_input)
        logger.info("route=%s", route)

        # ---- INVENTORY (DB only) ----
        if route == ROUTE_INVENTORY:
            conn = get_db_con()
            try:
                return handle_inventory(conn, ctx)
            finally:
                try:
                    conn.close()
                except Exception:
                    pass

        # ---- MANUAL_QA ----
        if route == ROUTE_MANUAL_QA:
            # 先走你现有 deep_agent 流程（下一步我们会把它挪进 manual_qa_handler）
            return await handle_manual_qa(req, ctx, _run_deep_agent)

        # ---- TONE_RECIPE ----
        if route == ROUTE_TONE_RECIPE:
            return await handle_tone_recipe(req, ctx)

        # ---- OTHER (fallback) ----
        # 这里你可以直接 deep_agent，也可以简单闲聊
        if route == ROUTE_OTHER:
            # 在这里手动给 req 注入一个基础指令，防止它完全变成无脑闲聊
            # 这样即使是 OTHER，Agent 发现不会答时也会去调用 search_manual_chunks
            req.user_input = f"(Technical Context: User is using {ctx.active_device.model}) {req.user_input}"
            return await _run_deep_agent(req, ctx)
        # return await _run_deep_agent(req, ctx)

    except Exception as e:
        # Log the full error for developers, but don't send internal details to users
        # or save them as an AI answer. routers/chat.py turns this into a clean error.
        logger.exception("Chat service failed")
        raise ChatServiceError("The chat service could not produce an answer") from e

    # Should not be reached (every route returns above)
    raise ChatServiceError(f"Unknown route: {route}")
