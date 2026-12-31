#frontend/src/pages/Login/llm_factory.ts
from dataclasses import dataclass
from typing import Optional, Literal

from langchain_openai import ChatOpenAI
from langchain_deepseek import ChatDeepSeek

# 支持的 LLM 提供方
Provider = Literal["openai", "deepseek", "qwen", "local"]


@dataclass
class LLMConfig:
    """统一的 Chat LLM 配置"""
    provider: Provider
    model: str

    api_key: Optional[str] = None
    base_url: Optional[str] = None

    temperature: float = 0.7
    max_tokens: int = 1024
    timeout_s: int = 60
    max_retries: int = 2

    # Qwen only: None = model default, False = turn off thinking (faster, fewer tokens)
    enable_thinking: Optional[bool] = None


class LLMFactory:
    """
    Chat LLM 工厂
    - 只负责创建「对话模型」
    - 屏蔽不同 provider 的参数差异
    - 支持按任务类型分流（Model Routing）
    """

    @staticmethod
    def create(cfg: LLMConfig):
        if cfg.provider == "openai":
            return ChatOpenAI(
                model=cfg.model,
                api_key=cfg.api_key,
                base_url=cfg.base_url,
                temperature=cfg.temperature,
                max_tokens=cfg.max_tokens,
                timeout=cfg.timeout_s,
                max_retries=cfg.max_retries,
            )

        if cfg.provider == "deepseek":
            return ChatDeepSeek(
                model_name=cfg.model,
                api_key=cfg.api_key,
                api_base=cfg.base_url,
                temperature=cfg.temperature,
            )

        # Qwen（兼容 DashScope OpenAI-compatible endpoint）
        if cfg.provider == "qwen":
            return ChatOpenAI(
                model=cfg.model,
                api_key=cfg.api_key,
                base_url=cfg.base_url or "https://dashscope.aliyuncs.com/compatible-mode/v1",
                temperature=cfg.temperature,
                max_tokens=cfg.max_tokens,
                timeout=cfg.timeout_s,
                max_retries=cfg.max_retries,
                # Send token usage with streamed answers too (needed for the usage quota)
                stream_usage=True,
                # DashScope option: turn the model's hidden "thinking" on or off
                extra_body=(
                    {"enable_thinking": cfg.enable_thinking}
                    if cfg.enable_thinking is not None
                    else None
                ),
            )

        # Local / Fine-tuned 模型（兼容 vLLM、Ollama、LM Studio）
        if cfg.provider == "local":
            return ChatOpenAI(
                model=cfg.model,
                api_key=cfg.api_key or "not-needed",  # 本地服务通常不校验 key
                base_url=cfg.base_url or "http://localhost:11434/v1",  # Ollama 默认端口
                temperature=cfg.temperature,
                max_tokens=cfg.max_tokens,
                timeout=cfg.timeout_s,
                max_retries=cfg.max_retries,
            )

        raise ValueError(f"Unsupported provider: {cfg.provider}")

    @staticmethod
    def create_for_task(
        task: Literal["router", "extractor", "qa", "creative"],
        cfg: LLMConfig,
    ):
        """
        依任務特性自動調整參數（成本 / 穩定度 / 速度優化）
        - router / extractor：低溫度，確保分類與 JSON 結構穩定
        - qa：偏低溫度，減少 RAG 幻覺
        - creative：較高溫度，適合音色配方發想
        """
        presets = {
            "router": {"temperature": 0.0, "max_tokens": 128},
            "extractor": {"temperature": 0.0, "max_tokens": 512},
            "qa": {"temperature": 0.2, "max_tokens": 1024},
            "creative": {"temperature": 0.7, "max_tokens": 1536},
        }
        preset = presets[task]
        tuned_cfg = LLMConfig(
            provider=cfg.provider,
            model=cfg.model,
            api_key=cfg.api_key,
            base_url=cfg.base_url,
            temperature=preset["temperature"],
            max_tokens=preset["max_tokens"],
            timeout_s=cfg.timeout_s,
            max_retries=cfg.max_retries,
        )
        return LLMFactory.create(tuned_cfg)