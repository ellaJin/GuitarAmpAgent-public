# app/service/chat_handlers/manual_qa_handler.py
import logging
from typing import Awaitable, Callable, Optional, Tuple

from app.schemas.chat import ChatQueryRequest, ChatQueryContext
from app.llm.prompts.manual_qa import (
    ManualQaPromptParams,
    build_manual_qa_system_prompt,
    build_manual_qa_query_extension,
)

logger = logging.getLogger(__name__)


def _copy_req(req: ChatQueryRequest, update: dict) -> ChatQueryRequest:
    if hasattr(req, "model_copy"):
        return req.model_copy(update=update)
    if hasattr(req, "copy"):
        return req.copy(update=update)
    for k, v in update.items():
        setattr(req, k, v)
    return req


def _inject_guard_into_req(req: ChatQueryRequest, custom_guard: str) -> ChatQueryRequest:
    """
    注入動態 system guard，不修改原始 req 物件。
    """
    # 1) messages-based
    if hasattr(req, "messages") and isinstance(getattr(req, "messages"), list):
        msgs = list(getattr(req, "messages"))
        guard_msg = {"role": "system", "content": custom_guard}
        return _copy_req(req, {"messages": [guard_msg] + msgs})

    # 2) system_prompt field
    if hasattr(req, "system_prompt") and isinstance(getattr(req, "system_prompt"), str):
        old = getattr(req, "system_prompt") or ""
        merged = (custom_guard + "\n\n" + old).strip()
        return _copy_req(req, {"system_prompt": merged})

    # 3) prompt field
    if hasattr(req, "prompt") and isinstance(getattr(req, "prompt"), str):
        old = getattr(req, "prompt") or ""
        merged = (custom_guard + "\n\n" + old).strip()
        return _copy_req(req, {"prompt": merged})

    # 4) query/text field (fallback)
    for key in ("query", "text", "question", "input"):
        if hasattr(req, key) and isinstance(getattr(req, key), str):
            old = getattr(req, key) or ""
            merged = f"{custom_guard}\n\nUser question:\n{old}"
            return _copy_req(req, {key: merged})

    return req


def _safe_extend_query(raw_query: str, device_name: str) -> str:
    """
    安全呼叫 build_manual_qa_query_extension，相容不同參數簽名。
    """
    try:
        extended = build_manual_qa_query_extension(raw_query, device_name)
    except TypeError:
        try:
            extended = build_manual_qa_query_extension(raw_query)
        except Exception as e:
            logger.warning("Query extension failed, falling back to raw query: %s", e)
            return raw_query
    except Exception as e:
        logger.warning("Query extension failed, falling back to raw query: %s", e)
        return raw_query

    return (extended or raw_query).strip()


def build_manual_qa_inputs(
    req: ChatQueryRequest,
    ctx: ChatQueryContext,
) -> Tuple[ChatQueryRequest, str]:
    """Build the question and the system prompt for a manual question.
    Used by both the normal answer and the streaming answer."""
    if ctx.active_device:
        device_name = f"{ctx.active_device.brand} {ctx.active_device.model}"
    else:
        device_name = "Guitar Effects Device"

    user_name = ctx.user_name
    raw_query = (req.user_input or "").strip()

    # 1. 真正呼叫查詢詞擴展（把吉他手口語轉成說明書術語）
    extended_query = _safe_extend_query(raw_query, device_name)
    logger.info(
        "Manual QA query extended | device=%s | raw=%r | extended=%r",
        device_name,
        raw_query,
        extended_query,
    )

    # 2. 組合指令：強制搜尋 + 找不到資料不准亂編（Anti-Hallucination）
    instruction = (
        f"[INSTRUCTION:\n"
        f"1. You MUST use 'search_manual_chunks' to verify the manual's exact wording "
        f"for {device_name} before answering.\n"
        f"2. If the search results do not contain the answer, clearly state that you "
        f"couldn't find it in the manual. Do NOT guess or fabricate parameters/steps.]\n"
    )
    if extended_query and extended_query != raw_query:
        augmented_input = (
            f"{instruction}"
            f"Suggested Search Query: {extended_query}\n"
            f"User Question: {raw_query}"
        )
    else:
        augmented_input = f"{instruction}User Question: {raw_query}"

    # 複製一份新 req，不直接覆寫原始 req.user_input
    req1 = _copy_req(req, {"user_input": augmented_input})

    # 3. 準備 Prompt 參數並生成動態 Guard 提示詞
    params = ManualQaPromptParams(
        device_name=device_name,
        user_name=user_name,
    )
    dynamic_guard = build_manual_qa_system_prompt(params)

    return req1, dynamic_guard


async def handle_manual_qa(
    req: ChatQueryRequest,
    ctx: ChatQueryContext,
    run_deep_agent: Callable[..., Awaitable[Tuple[str, int]]],
) -> Tuple[str, int]:
    """Returns (answer, tokens_used)."""
    req1, dynamic_guard = build_manual_qa_inputs(req, ctx)

    # 4. Send the device-specific prompt as a real system message.
    # (Before: _inject_guard_into_req looked for fields ChatQueryRequest doesn't have,
    #  so the prompt was silently dropped and never reached the AI.)
    # task="qa": low temperature, so manual answers are accurate and consistent
    return await run_deep_agent(req1, ctx, system_prompt=dynamic_guard, task="qa")  