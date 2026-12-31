# app/service/chat_router.py
import logging
import re
from typing import Iterable, Optional
from app.llm.llm_factory import LLMConfig, LLMFactory

logger = logging.getLogger(__name__)

ROUTE_INVENTORY   = "INVENTORY"    # 問「我有哪些設備」
ROUTE_MANUAL_QA   = "MANUAL_QA"    # 問說明書的操作問題
ROUTE_TONE_RECIPE = "TONE_RECIPE"  # 問某首歌的音色怎麼調
ROUTE_OTHER       = "OTHER"        # 其他問題

VALID_ROUTES = {ROUTE_INVENTORY, ROUTE_MANUAL_QA, ROUTE_TONE_RECIPE, ROUTE_OTHER}


def _has_any(text: str, keywords: Iterable[str]) -> bool:
    """
    True if any keyword appears in the text.
    - English keywords must match WHOLE words, so "gain" doesn't match "again",
      "eq" doesn't match "request", and "tone" doesn't match "stone".
    - Chinese keywords match anywhere, because Chinese has no spaces between words.
    """
    for k in keywords:
        if k.isascii():
            if re.search(r"(?<![a-z0-9])" + re.escape(k) + r"(?![a-z0-9])", text):
                return True
        elif k in text:
            return True
    return False


def has_song_reference(text: str) -> bool:
    """
    True if the (lowercased) input plausibly names a specific song/artist,
    as opposed to a bare topic word like "settings" or "preset". Single
    source of truth for "is there a song here": route_query uses it to
    decide whether to route to TONE_RECIPE at all, and handle_tone_recipe
    (tone_recipe_handler.py) uses it again, independently, right before it
    would generate a recipe.
    """
    return any(k in text for k in [
        " by ",        # e.g. "hotel california by eagles"
        "song", "track",
        "cover", "solo tone", "rhythm tone",
        "want to play",  # e.g. "i want to play AC/DC TNT"
        "sound like",    # e.g. "i want to sound like david gilmour"
        "《", "》", "“", "”", "\"", "'",
        # Chinese: "我想彈加州旅館", "這首歌的音色", "彈 Nirvana 前奏"
        "想彈", "想弹", "彈奏", "弹奏", "這首", "这首", "那首", "前奏", "solo",
    ])


# Operating the device (reset, save, import/export) is a manual question,
# even when the text has "settings" or "preset" (which would otherwise look like tone).
_OPERATION_CUES = [
    "factory reset", "reset", "default settings", "factory default", "restore default",
    "how do i save", "how to save", "save my preset", "save a preset",
    "恢复出厂", "恢復出廠", "恢复默认", "恢復預設", "重设", "重設", "初始化",
    "怎么保存", "怎麼保存", "怎么储存", "怎麼儲存",
]


def _route_by_rules(text: str) -> Optional[str]:
    """
    第一層：高速規則路由（0ms 延遲、0 Token 成本）
    命中明確關鍵字就直接回傳，沒命中回傳 None 交給 LLM Fallback。
    """
    # ================= INVENTORY =================
    zh_inventory = _has_any(text, [
        "几种", "几个设备", "几台", "多少台", "多少个设备", "哪些设备", "我的设备", "哪个设备",
        "绑定了", "绑定的设备", "设备列表",
        "激活设备", "当前设备",
        # 繁體
        "幾種", "幾個設備", "幾台", "多少台", "哪些設備", "我的設備", "哪個設備", "哪一台",
        "綁定了", "綁定的設備", "設備列表",
        "啟用的", "目前的設備", "目前啟用"
    ])
    en_inventory = _has_any(text, [
        "how many devices", "how many pedals", "what devices", "which devices", "which device",
        "my devices", "currently active",
        "device list", "list devices",
        "active device", "current device",
        "linked devices", "bound devices"
    ])
    if zh_inventory or en_inventory:
        return ROUTE_INVENTORY

    # ================= OPERATING THE DEVICE -> MANUAL_QA =================
    if _has_any(text, _OPERATION_CUES):
        return ROUTE_MANUAL_QA

    # ================= TONE_RECIPE =================
    zh_tone = _has_any(text, [
        "这首歌", "那首歌", "歌曲", "曲子",
        "音色", "音色链", "效果链",
        "怎么调音色", "给参数", "参数", "数值",
        "预设", "复刻", "还原",
        "要不要失真", "失真多少", "增益多少",
        "延迟多少", "混响多少",
        # 繁體
        "這首歌", "音色鏈", "效果鏈", "怎麼調音色",
        "給參數", "參數", "數值", "預設", "復刻", "還原",
        "延遲多少", "混響多少"
    ])
    en_tone = _has_any(text, [
        "tone", "sound like", "get the tone", "dial in",
        "settings", "values", "exact values",
        "preset", "patch", "signal chain",
        "gain", "drive", "distortion", "overdrive",
        "delay", "reverb", "chorus", "compressor", "eq",
        "effect", "effects",
    ])
    song_cue = has_song_reference(text)

    # TONE_RECIPE requires an actual song/artist reference. zh_tone/en_tone
    # alone are ordinary manual vocabulary ("settings", "preset", "参数") --
    # they used to be able to fire this route standalone via a confirmer
    # clause, which is what mis-routed things like "what is preset?" and
    # "...settings for a ... effect?" here. A bare topic noun with no song
    # now falls through to MANUAL_QA below, where it belongs.
    if song_cue and (zh_tone or en_tone):
        return ROUTE_TONE_RECIPE

    # ================= MANUAL_QA =================
    hardware_cues = [
        "midi", "battery", "电池", "power", "电源", "9v", "adapter", "适配器",
        "otg", "usb", "recording", "录音", "calibration", "校准", "calibrate",
        "headphones", "耳机", "output", "input", "interface", "接口",
        "update", "firmware", "固件", "升级", "factory reset", "恢复出厂",
        # 繁體
        "電池", "電源", "變壓器", "錄音", "校準",
        "耳機", "介面", "韌體", "升級", "恢復出廠"
    ]

    zh_manual = _has_any(text, [
        # "如何" alone was too broad ("如何練習換和弦" is not a device question),
        # so only "如何 + device action" counts
        "怎么用", "如何连接", "如何设置", "如何保存", "如何使用", "如何更新", "在哪里", "在哪",
        "怎么连接", "插哪里", "怎么插",
        "怎么保存", "怎么导入", "怎么导出",
        "模块", "接口", "说明书", "手册",
        "fx loop", "fx-loop", "effects loop", "send/return", "send and return",
        # 繁體
        "怎麼用", "如何連接", "如何設定", "如何儲存", "如何使用", "如何更新", "在哪裡", "怎麼連接", "插哪裡", "怎麼插",
        "怎麼保存", "怎麼匯入", "怎麼匯出",
        "模組", "說明書", "手冊", "怎麼重設"
    ]) or _has_any(text, hardware_cues)

    en_manual = _has_any(text, [
        "how do i", "how to", "help me with",
        "where is", "where can i find",
        "how to connect", "how to save",
        "import", "export", "setup",
        "module", "interface", "manual",
        "fx loop", "fx-loop", "effects loop", "send/return", "send and return"
    ]) or _has_any(text, hardware_cues)

    if zh_manual or en_manual:
        return ROUTE_MANUAL_QA

    return None


def _route_by_llm(user_input: str, llm_cfg: LLMConfig) -> str:
    """
    第二層：LLM Fallback（只處理規則沒命中的模糊問法）
    使用 task="router"（temperature=0.0, max_tokens=128）確保穩定且低成本。
    """
    prompt = f"""Classify the user's guitar amp / multi-effects query into EXACTLY ONE of the following labels:
- INVENTORY: asking what devices/gear they own, have linked to their account, or which one is active.
- TONE_RECIPE: wanting a sound. This includes: wanting to play a specific song (even if they only name the song),
  sounding like an artist or band, a tone or preset for a style or genre (rock, blues, metal...),
  or amp/effect settings and values for a sound.
- MANUAL_QA: operating the hardware: connecting, settings menus, saving, updating, resetting,
  specs (power, inputs, how many presets it stores), or troubleshooting (no sound, frozen screen).
- OTHER: greetings, small talk, general guitar learning or practice that is not about a device or a sound,
  or anything off-topic.

User query: {user_input}
Respond with ONLY the label name (INVENTORY, TONE_RECIPE, MANUAL_QA, or OTHER)."""

    try:
        llm = LLMFactory.create_for_task("router", llm_cfg)
        resp = llm.invoke(prompt)
        label = (resp.content or "").strip().upper()
        for route in VALID_ROUTES:
            if route in label:
                return route
    except Exception:
        # Any LLM error falls back to OTHER so chat keeps working, but we log it
        logger.exception("Router LLM fallback failed; using OTHER")

    return ROUTE_OTHER


def route_query(user_input: str, llm_cfg: Optional[LLMConfig] = None) -> str:
    """
    Hybrid Router：規則優先（快、省錢）→ 沒命中且有提供 llm_cfg 才呼叫 LLM（準）
    """
    text = (user_input or "").strip().lower()
    if not text:
        return ROUTE_OTHER

    rule_hit = _route_by_rules(text)
    if rule_hit is not None:
        return rule_hit

    if llm_cfg is not None:
        return _route_by_llm(user_input, llm_cfg)

    return ROUTE_OTHER