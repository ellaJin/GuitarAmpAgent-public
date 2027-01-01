# app/service/chat_handlers/manual_qa_handler.py
import logging
from typing import Awaitable, Callable, Tuple

from app.schemas.chat import ChatQueryRequest, ChatQueryContext
from app.llm.prompts.manual_qa import (
    ManualQaPromptParams,
    build_manual_qa_system_prompt,
    build_manual_qa_query_extension,
)

logger = logging.getLogger(__name__)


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
    # No try/except fallback here: if the extension breaks, we want to see the error,
    # not silently answer with a weaker search query.
    extended_query = (build_manual_qa_query_extension(raw_query, device_name) or raw_query).strip()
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
    req1 = req.model_copy(update={"user_input": augmented_input})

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