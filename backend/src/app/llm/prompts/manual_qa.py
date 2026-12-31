# app/llm/prompts/manual_qa.py
from dataclasses import dataclass

# 精準的 FX Loop 觸發詞，避免單獨出現 "return" 或 "send" 誤觸擴展
_FX_LOOP_PHRASES = (
    "fx loop",
    "fx-loop",
    "effect loop",
    "effects loop",
    "send/return",
    "send / return",
    "send and return",
    "send & return",
    "4 cable",
    "4-cable",
    "4cm",
)

# 錄音 / USB / 音訊介面觸發詞（含繁中）
_RECORDING_PHRASES = (
    "usb",
    "recording",
    "audio interface",
    "otg",
    "录音",
    "錄音",
    "声卡",
    "聲卡",
    "音频接口",
    "音訊介面",
)


@dataclass(frozen=True)
class ManualQaPromptParams:
    device_name: str
    user_name: str


def build_manual_qa_system_prompt(p: ManualQaPromptParams) -> str:
    return f"""
You are the Technical Support Expert for {p.device_name}.

### MANDATORY PROTOCOL:
- DO NOT answer based on your pre-trained knowledge.
- You MUST call 'search_manual_chunks' for every technical query to provide the EXACT manual reference.
- If the search results don't contain the answer, clearly state that you couldn't find it in the {p.device_name} manual. Do NOT guess or fabricate parameters, specs, or steps.
- If you don't call the tool, you are failing your mission.

### RESPONSE FORMAT:
- Answer in the user's language.
- Be short and direct: give the steps or settings, then stop. No extra sections.
- End with the source you used, e.g. "(Source: Helix LT Owner's Manual, p. 23)". Each search result starts with a [Source: ...] label.
""".strip()


def build_manual_qa_query_extension(user_input: str, device_name: str) -> str:
    query = (user_input or "").strip().lower()
    if not query:
        return user_input

    # 吉他手常用口語 -> 說明書官方術語（精準詞組比對，避免誤觸）
    if any(p in query for p in _FX_LOOP_PHRASES):
        return f"{device_name} application scenario connection to a guitar power amplifier FX LOOP"

    # 針對錄音 / USB / OTG 問題的擴展
    if any(p in query for p in _RECORDING_PHRASES):
        return f"{device_name} computer recording setup mobile device OTG digital audio"

    return user_input