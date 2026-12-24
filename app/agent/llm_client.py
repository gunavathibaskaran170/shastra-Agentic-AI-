from __future__ import annotations

import json
import os
from typing import Any
from urllib.request import Request, urlopen

import config


class LLMClient:
    def __init__(self, provider: str | None = None, model: str | None = None) -> None:
        self._api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or os.getenv("LLM_API_KEY") or config.LLM_API_KEY
        self.provider = (provider or os.getenv("LLM_PROVIDER") or ("gemini" if self._api_key else "none")).lower()
        self.model = model or os.getenv("GEMINI_MODEL") or os.getenv("LLM_MODEL") or "gemini-2.5-flash"

    def is_configured(self) -> bool:
        return self.provider == "gemini" and bool(self._api_key)

    def generate(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        if not self.is_configured():
            return {"mode": "offline"}
        try:
            system_prompt = system_prompt.replace(self._api_key, "[REDACTED]")
            user_prompt = user_prompt.replace(self._api_key, "[REDACTED]")
            if not self.model.replace("-", "").replace(".", "").isalnum():
                return {"mode": "offline", "error": "Invalid model name"}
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
            result = json.loads(payload["candidates"][0]["content"]["parts"][0]["text"].replace(self._api_key, "[REDACTED]"))
            if isinstance(result, dict) and "preferred_hypothesis_id" in result:
                preferred = result["preferred_hypothesis_id"]
                if preferred is None or isinstance(preferred, str):
                    return {"mode": "gemini", "preferred_hypothesis_id": preferred}
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            pass
        return {"mode": "offline", "error": "Gemini response unavailable"}
