# app/service/effects/llm_effect_extractor.py
import json
import logging
import re
import time
from typing import Any, Dict, List, Optional, Tuple, Union

from app.service.effects.extractor_base import EffectExtractor

logger = logging.getLogger(__name__)


def _extract_json_obj_or_array(text: str) -> Optional[str]:
    """
    Accept:
    - {"modules":[...]}
    - [...]
    Also handles ```json ...``` fenced blocks.
    """
    if not text:
        return None
    t = text.strip()

    # fenced first
    m = re.search(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", t, re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1)

    # try object
    m = re.search(r"(\{.*\})", t, re.DOTALL)
    if m:
        return m.group(1)

    # try array
    m = re.search(r"(\[\s*\{.*?\}\s*\])", t, re.DOTALL)
    if m:
        return m.group(1)

    if (t.startswith("{") and t.endswith("}")) or (t.startswith("[") and t.endswith("]")):
        return t

    return None


def _parse_json_strict(raw_text: str) -> Tuple[Optional[Union[Dict[str, Any], List[Any]]], Optional[str]]:
    """
    嘗試抽取並解析 JSON。
    回傳 (data, error_message)；成功時 error_message 為 None。
    """
    json_str = _extract_json_obj_or_array(raw_text)
    if not json_str:
        return None, "No JSON object or array found in response."

    try:
        data = json.loads(json_str)
        return data, None
    except json.JSONDecodeError as e:
        return None, f"Invalid JSON syntax: {e}"


class LLMEffectExtractor(EffectExtractor):
    """
    Page-mode extractor with:
    - Self-correction retry (把具體 JSON 解析錯誤回饋給 LLM 修正)
    - Lightweight observability metrics (latency_ms, retry_count, parse_ok)
    """

    def __init__(
        self,
        llm,
        device_name: str = "Device",
        max_retries: int = 1,
        **kwargs,
    ):
        self.llm = llm
        self.device_name = device_name
        self.max_retries = max_retries
        # 方便 Evaluation 腳本直接讀取最近一次呼叫的效能指標
        self.last_metrics: Dict[str, Any] = {}

    def extract(self, text: str, *, mode: str = "page", output_key: str = "modules") -> Dict[str, Any]:
        """
        Page mode: treat `text` as FULL prompt, returns Dict {output_key: [...]}
        output_key defaults to "modules" (effect pipeline).
        Pass output_key="midi_mappings" for the MIDI pipeline.
        """
        if not text or len(text.strip()) < 50:
            self.last_metrics = {
                "device": self.device_name,
                "output_key": output_key,
                "skipped": True,
                "ok": True,
                "retries": 0,
                "latency_ms": 0.0,
                "item_count": 0,
            }
            return {output_key: []}

        t0 = time.perf_counter()
        prompt = text
        data: Optional[Union[Dict[str, Any], List[Any]]] = None
        last_error: Optional[str] = None
        retries = 0

        for attempt in range(self.max_retries + 1):
            msg = self.llm.invoke(prompt)
            resp = getattr(msg, "content", None) or str(msg)

            data, last_error = _parse_json_strict(resp)
            if last_error is None:
                break

            retries = attempt + 1
            if attempt < self.max_retries:
                # Self-Correction：把具體錯誤訊息餵回給 LLM 讓它自己修
                prompt = (
                    text
                    + f"\n\nYour previous output failed JSON parsing ({last_error}).\n"
                    + f"Rewrite and output VALID JSON ONLY matching the schema under key \"{output_key}\". No markdown, no extra text."
                )

        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        items = self._normalize_items(data, output_key)
        ok = last_error is None

        self.last_metrics = {
            "device": self.device_name,
            "output_key": output_key,
            "skipped": False,
            "ok": ok,
            "retries": retries if not ok else max(0, retries),
            "latency_ms": latency_ms,
            "item_count": len(items),
            "error": last_error,
        }
        logger.info("LLMEffectExtractor metrics: %s", self.last_metrics)

        return {output_key: items}

    @staticmethod
    def _normalize_items(
        data: Optional[Union[Dict[str, Any], List[Any]]],
        output_key: str,
    ) -> List[Dict[str, Any]]:
        if isinstance(data, dict):
            mods = data.get(output_key, [])
            if isinstance(mods, list):
                return [m for m in mods if isinstance(m, dict)]
            return []

        if isinstance(data, list):
            return [m for m in data if isinstance(m, dict)]

        return []

    def invoke_prompt(self, prompt: str) -> str:
        msg = self.llm.invoke(prompt)
        return getattr(msg, "content", None) or str(msg)