"""PERSON 2 PLACEHOLDER: Optional LLM Client wrapper.

Responsibilities (Person 2):
- Provide a provider-agnostic interface for optional LLM calls.
- Respect config.LLM_PROVIDER, config.LLM_API_KEY, and config.LLM_MODEL.
- Never log or expose API keys.
"""

from __future__ import annotations

from typing import Any

import config


class LLMClient:
    """Placeholder LLM client for Person 2."""

    def __init__(
        self,
        provider: str = config.LLM_PROVIDER,
        model: str = config.LLM_MODEL,
    ) -> None:
        self.provider = provider
        self.model = model

    def is_configured(self) -> bool:
        """Return True if an LLM provider and API key are configured."""
        return self.provider != "none" and bool(config.LLM_API_KEY)

    def generate(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        """Send a prompt to the configured LLM provider.

        TODO (Person 2): Implement optional LLM API integration.
        """
        raise NotImplementedError("Person 2 TODO: LLMClient.generate() is not implemented yet.")
