# app/service/chat_service.py
import json
import logging
from typing import Any, AsyncIterator, List, Optional, Tuple, Union

from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage

from app.llm.tool_factory import ToolFactory
from app.llm.agents.deep_agent import build_deep_agent
from app.schemas.chat import ChatQueryRequest, ChatQueryContext
from app.utils.quality import compute_quality_flags

from app.service.chat_router import (
    route_query,
    ROUTE_INVENTORY,
    ROUTE_MANUAL_QA,
    ROUTE_TONE_RECIPE,
    ROUTE_OTHER,
)
from app.db import get_db_con

from app.service.chat_handlers.inventory_handler import handle_inventory
from app.service.chat_handlers.manual_qa_handler import handle_manual_qa, build_manual_qa_inputs
from app.service.chat_handlers.tone_recipe_handler import handle_tone_recipe

logger = logging.getLogger(__name__)
quality_logger = logging.getLogger("quality")

# Streaming gives back three kinds of items:
# - str: a piece of the answer text
# - {"status": "..."}: what the AI is doing now (shown while the user waits)
# - {"tokens": n}: tokens used, sent once at the end (for the usage quota, not shown)
StreamItem = Union[str, dict]


class ChatServiceError(Exception):
    """Raised when the chat service can't produce an answer (e.g. the AI call failed).
    The router turns it into a clean 502 and refunds the user's query quota."""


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


def _sum_usage_tokens(msgs: List[Any]) -> int:
    """Total tokens of all AI messages in a finished agent run (for the usage quota)."""
    total = 0
    for m in msgs:
        if not isinstance(m, AIMessage):
            continue
        usage = getattr(m, "usage_metadata", None)
        if usage:
            total += usage.get("total_tokens") or 0
        else:
            quality_logger.warning(json.dumps({"event": "token_usage_missing", "handler": "deep_agent"}))
    return total


def _log_quality(response_text: str, source_count: int) -> None:
    # grounded = the answer used manual search results; flags uncertain wording
    quality = compute_quality_flags(response_text, source_count)
    quality_logger.info(json.dumps({"event": "quality_flag", **quality}))


def _build_agent_messages(
    req: ChatQueryRequest,
    ctx: ChatQueryContext,
    system_prompt: Optional[str] = None,
) -> list:
    """System context + recent history + the new question, ready for the agent."""
    context_system = (
        "Current User Context:\n"
        f"- User Name: {ctx.user_name}\n"
        f"- Active Device: {ctx.active_device}\n\n"
        f"Prioritize using tools for device: {ctx.active_device}."
    )
    if ctx.is_guest:
        # Without this, "can I save this?" was answered as "how to save a preset
        # on the device", because the AI didn't know the user was a guest.
        context_system += (
            "\n\nThe user is in guest mode: this chat is NOT saved, and there is a message limit. "
            "If the user asks about saving, keeping or storing this chat, your answers or "
            "your instructions, reply ONLY with this and nothing else: "
            "\"Guest chats can't be saved. If you want to save them, please log in or sign up. Thank you!\" "
            "Only explain how to save a preset on the device if the user clearly asks about the device "
            "(for example \"how do I save a preset on my Helix?\")."
        )

    messages = _history_to_messages(req)
    system_messages = [("system", context_system)]
    if system_prompt:
        # Extra task-specific rules, e.g. the manual Q&A prompt from manual_qa.py
        system_messages.append(("system", system_prompt))
    messages = system_messages + messages
    messages.append(("human", req.user_input))
    return messages


async def _run_deep_agent(
    req: ChatQueryRequest,
    ctx: ChatQueryContext,
    system_prompt: Optional[str] = None,
    task: str = "default",
) -> Tuple[str, int]:
    """Run the agent and return (full answer, tokens_used)."""
    accumulator = {"source_count": 0}   # tools add how many sources they found
    tools = ToolFactory.get_tools(ctx.user_id, ctx.active_device, accumulator)
    graph = build_deep_agent(tools, task=task)

    logger.info("tools=%s", [getattr(t, "name", str(t)) for t in tools])

    messages = _build_agent_messages(req, ctx, system_prompt)
    result_state = await graph.ainvoke({"messages": messages})
    msgs = result_state.get("messages", [])
    tokens_used = _sum_usage_tokens(msgs)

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
        return "Sorry, I couldn't understand your question. Could you rephrase it?", tokens_used

    last_msg = msgs[-1]
    response_text = getattr(last_msg, "content", None) or str(last_msg)
    _log_quality(response_text, accumulator["source_count"])
    return response_text, tokens_used


async def _stream_deep_agent(
    req: ChatQueryRequest,
    ctx: ChatQueryContext,
    system_prompt: Optional[str] = None,
    task: str = "default",
) -> AsyncIterator[StreamItem]:
    """Same as _run_deep_agent, but gives back the answer piece by piece
    while the AI is still writing it (streaming). Ends with {"tokens": n}."""
    accumulator = {"source_count": 0}
    tools = ToolFactory.get_tools(ctx.user_id, ctx.active_device, accumulator)
    graph = build_deep_agent(tools, task=task)
    messages = _build_agent_messages(req, ctx, system_prompt)

    tokens_used = 0
    answer_parts: List[str] = []

    # stream_mode="messages": LangGraph sends each small piece (token) of AI text
    async for chunk, _meta in graph.astream({"messages": messages}, stream_mode="messages"):
        # A tool result came back -> the AI will now write the answer
        if isinstance(chunk, ToolMessage):
            yield {"status": "Writing the answer..."}
            continue
        # Only AI text from here. Skip anything else.
        if not isinstance(chunk, AIMessageChunk):
            continue
        # Token usage arrives on the last chunk of each AI message (stream_usage=True)
        usage = getattr(chunk, "usage_metadata", None)
        if usage:
            tokens_used += usage.get("total_tokens") or 0
        # The AI asked to use a tool -> tell the user what is happening
        if getattr(chunk, "tool_call_chunks", None):
            for tc in chunk.tool_call_chunks:
                name = tc.get("name") if isinstance(tc, dict) else None
                if name == "search_manual_chunks":
                    yield {"status": "Searching the manual..."}
                elif name:
                    yield {"status": "Looking up effects..."}
            continue
        text = chunk.content if isinstance(chunk.content, str) else ""
        if text:
            answer_parts.append(text)
            yield text

    _log_quality("".join(answer_parts), accumulator["source_count"])
    yield {"tokens": tokens_used}


async def stream_chat_response(
    req: ChatQueryRequest,
    ctx: ChatQueryContext,
    route: str,
) -> AsyncIterator[StreamItem]:
    """Streaming version of get_chat_response.
    Manual and general questions stream word by word.
    Inventory and tone recipes are built in one piece, so they are sent whole."""
    try:
        logger.info("route=%s (stream)", route)

        if route == ROUTE_MANUAL_QA:
            req1, guard = build_manual_qa_inputs(req, ctx)
            async for item in _stream_deep_agent(req1, ctx, system_prompt=guard, task="qa"):
                yield item
            return

        if route == ROUTE_OTHER:
            req.user_input = f"(Technical Context: User is using {ctx.active_device.model}) {req.user_input}"
            async for item in _stream_deep_agent(req, ctx):
                yield item
            return

        # INVENTORY / TONE_RECIPE: not streamed, send the whole answer
        if route == ROUTE_TONE_RECIPE:
            yield {"status": "Building your tone recipe..."}
        answer, tokens_used = await get_chat_response(req, ctx, route=route)
        yield answer
        yield {"tokens": tokens_used}

    except ChatServiceError:
        raise
    except Exception as e:
        logger.exception("Chat stream failed")
        raise ChatServiceError("The chat service could not produce an answer") from e


async def get_chat_response(
    req: ChatQueryRequest,
    ctx: ChatQueryContext,
    route: Optional[str] = None,
) -> Tuple[str, int]:
    """
    Send the question to the right handler. Returns (answer, tokens_used).
    `route` is decided once in routers/chat.py and passed in, so the router
    (and its LLM fallback) doesn't run twice for the same question.
    Raises ChatServiceError if it fails, so the router can refund the quota.
    """
    try:
        if route is None:
            route = route_query(req.user_input)
        logger.info("route=%s", route)

        # ---- INVENTORY (DB only, no LLM tokens) ----
        if route == ROUTE_INVENTORY:
            conn = get_db_con()
            try:
                return handle_inventory(conn, ctx), 0
            finally:
                try:
                    conn.close()
                except Exception:
                    pass

        # ---- MANUAL_QA ----
        if route == ROUTE_MANUAL_QA:
            return await handle_manual_qa(req, ctx, _run_deep_agent)

        # ---- TONE_RECIPE ----
        if route == ROUTE_TONE_RECIPE:
            # ok=False means the handler gave a "couldn't make a recipe" message.
            # That is still a real answer for the user, so it isn't an error here.
            answer, tokens_used, _ok = await handle_tone_recipe(req, ctx)
            return answer, tokens_used

        # ---- OTHER (fallback) ----
        if route == ROUTE_OTHER:
            # Add the device to the question, so if the agent can't answer from
            # general knowledge it still calls search_manual_chunks
            req.user_input = f"(Technical Context: User is using {ctx.active_device.model}) {req.user_input}"
            return await _run_deep_agent(req, ctx)

    except Exception as e:
        # Log the full error for developers, but don't send internal details to users
        # or save them as an AI answer. routers/chat.py turns this into a clean error.
        logger.exception("Chat service failed")
        raise ChatServiceError("The chat service could not produce an answer") from e

    # Should not be reached (every route returns above)
    raise ChatServiceError(f"Unknown route: {route}")
