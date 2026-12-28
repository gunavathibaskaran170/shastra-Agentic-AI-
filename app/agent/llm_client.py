from __future__ import annotations

import json
import os
from typing import Any
from urllib.request import Request, urlopen

import config


def _build_usage(
    provider: str,
    model: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
    total_tokens: int | None = None,
    llm_calls: int = 0,
    external_services_used: list[str] | None = None,
) -> dict[str, Any]:
    computed_total = total_tokens if total_tokens is not None else (input_tokens + output_tokens)
    return {
        "provider": provider,
        "model": model,
        "input_tokens": max(0, int(input_tokens)),
        "output_tokens": max(0, int(output_tokens)),
        "total_tokens": max(0, int(computed_total)),
        "llm_calls": max(0, int(llm_calls)),
        "external_services_used": list(external_services_used or []),
    }


def _extract_gemini_usage(payload: dict[str, Any], default_model: str) -> tuple[str, dict[str, Any]]:
    model_version = str(payload.get("modelVersion") or default_model)
    meta = payload.get("usageMetadata")
    if not isinstance(meta, dict):
        meta = {}
    input_tokens = int(meta.get("promptTokenCount") or 0)
    output_tokens = int(meta.get("candidatesTokenCount") or 0)
    raw_total = meta.get("totalTokenCount")
    total_tokens = int(raw_total) if raw_total is not None else (input_tokens + output_tokens)
    usage = _build_usage(
        provider="gemini",
        model=model_version,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        llm_calls=1,
        external_services_used=[f"gemini:{model_version}"],
    )
    return model_version, usage


class LLMClient:
    def __init__(self, provider: str | None = None, model: str | None = None) -> None:
        self._api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or os.getenv("LLM_API_KEY") or config.LLM_API_KEY
        self.provider = (provider or os.getenv("LLM_PROVIDER") or ("gemini" if self._api_key else "none")).lower()
        self.model = model or os.getenv("GEMINI_MODEL") or os.getenv("LLM_MODEL") or "gemini-2.5-flash"

    def is_configured(self) -> bool:
        return self.provider == "gemini" and bool(self._api_key)

    def generate(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        if not self.is_configured():
            return {
                "mode": "offline",
                "provider": self.provider,
                "model": self.model,
                "usage": _build_usage(provider=self.provider, model=self.model),
            }
        try:
            system_prompt = system_prompt.replace(self._api_key, "[REDACTED]")
            user_prompt = user_prompt.replace(self._api_key, "[REDACTED]")
            if not self.model.replace("-", "").replace(".", "").isalnum():
                return {
                    "mode": "offline",
                    "error": "Invalid model name",
                    "provider": self.provider,
                    "model": self.model,
                    "usage": _build_usage(provider=self.provider, model=self.model),
                }
            request = Request(
                f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
                data=json.dumps({
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"parts": [{"text": user_prompt}]}],
                    "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
                }).encode("utf-8"),
                headers={"Content-Type": "application/json", "x-goog-api-key": self._api_key},
                method="POST",
            )
            with urlopen(request, timeout=15) as response:
                payload = json.load(response)
            model_version, usage = _extract_gemini_usage(payload, self.model)
            result = json.loads(payload["candidates"][0]["content"]["parts"][0]["text"].replace(self._api_key, "[REDACTED]"))
            if isinstance(result, dict) and "preferred_hypothesis_id" in result:
                preferred = result["preferred_hypothesis_id"]
                if preferred is None or isinstance(preferred, str):
                    return {
                        "mode": "gemini",
                        "preferred_hypothesis_id": preferred,
                        "provider": "gemini",
                        "model": model_version,
                        "usage": usage,
                    }
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            pass
        return {
            "mode": "offline",
            "error": "Gemini response unavailable",
            "provider": self.provider,
            "model": self.model,
            "usage": _build_usage(provider=self.provider, model=self.model),
        }
