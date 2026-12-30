# app/llm/guitar_fx_agent/config.py
from app.core.config import settings
from app.llm.llm_factory import LLMFactory, LLMConfig

_llm_instances = {}

# Temperature per kind of answer:
# - "qa": manual questions need correct, stable facts -> low temperature
# - "default": tone recipes and chat can be a bit more creative
TEMPERATURES = {"default": 0.7, "qa": 0.2}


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


def get_llm(task: str = "default"):
    """Create one chat model per task and reuse it (singleton per task)."""
    if task not in _llm_instances:
        cfg = get_llm_config()
        cfg.temperature = TEMPERATURES.get(task, cfg.temperature)
        _llm_instances[task] = LLMFactory.create(cfg)
    return _llm_instances[task]
