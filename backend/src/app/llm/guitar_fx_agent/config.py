# app/llm/guitar_fx_agent/config.py
from app.core.config import settings
from app.llm.llm_factory import LLMFactory, LLMConfig

_llm_instance = None


def get_llm_config() -> LLMConfig:
    """
    The one place that decides which chat model the app uses.
    The router's LLM fallback and the eval script use this too,
    so every part of the app (and every test) runs on the same model.
    """
    return LLMConfig(
        # --- Old DeepSeek setup (to switch back, uncomment these and remove the Qwen lines) ---
        # provider="deepseek",
        # model="deepseek-v4.1-flash",
        # api_key=settings.DEEPSEEK_API_KEY,
        # base_url=settings.DEEPSEEK_BASE_URL,

        # --- Qwen (Alibaba Cloud Model Studio) ---
        provider="qwen",
        model="qwen3.8-flash",  # must match the model name on the platform's API page
        api_key=settings.ALIBABA_API_KEY,
        base_url=settings.ALIBABA_API_BASE,
        temperature=0.7,
    )


def get_llm():
    """Create the chat model once and reuse it (singleton)."""
    global _llm_instance
    if _llm_instance is None:
        _llm_instance = LLMFactory.create(get_llm_config())
    return _llm_instance
