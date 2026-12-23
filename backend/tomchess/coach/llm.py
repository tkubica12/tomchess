"""Azure OpenAI (Foundry) access with managed identity.

``main`` serves explanations, ``review`` writes the post-game review (``main`` unless
AZURE_OPENAI_REVIEW_DEPLOYMENT names another deployment), ``ask`` reads and answers the player's own questions in the
review (``main`` unless AZURE_OPENAI_ASK_DEPLOYMENT names another deployment), ``fast`` serves short training comments.
The optional ``deep`` deployment remains available for compatibility with the deployment self-test.
Every call logs its token usage and duration by purpose (comment, review, explain, ask; "-retry" when the
validator sent the text back), so the cost of each function can be read from the logs.
"""

from __future__ import annotations

import logging
import time

log = logging.getLogger(__name__)

SCOPE = "https://cognitiveservices.azure.com/.default"
TIERS = ("main", "fast", "deep", "review", "ask")


class LLMUnavailable(Exception):
    pass


class LLM:
    def __init__(self, settings, credential=None):
        self.settings = settings
        self._credential = credential
        self._client = None

    @property
    def enabled(self) -> bool:
        return bool(self.settings.azure_openai_endpoint)

    def deployment(self, tier: str = "main") -> str:
        s = self.settings
        if tier == "fast" and s.azure_openai_fast_deployment:
            return s.azure_openai_fast_deployment
        if tier == "deep" and s.azure_openai_deep_deployment:
            return s.azure_openai_deep_deployment
        if tier == "review" and getattr(s, "azure_openai_review_deployment", ""):
            return s.azure_openai_review_deployment
        if tier == "ask" and getattr(s, "azure_openai_ask_deployment", ""):
            return s.azure_openai_ask_deployment
        return s.azure_openai_deployment

    def _base_url(self) -> str:
        endpoint = self.settings.azure_openai_endpoint.rstrip("/")
        return endpoint if endpoint.endswith("/openai/v1") else f"{endpoint}/openai/v1"

    def _get_client(self):
        if not self.enabled:
            raise LLMUnavailable("AZURE_OPENAI_ENDPOINT is not set")
        if self._client is None:
            from azure.identity.aio import DefaultAzureCredential, get_bearer_token_provider
            from openai import AsyncOpenAI

            if self._credential is None:
                self._credential = DefaultAzureCredential()
            token_provider = get_bearer_token_provider(self._credential, SCOPE)
            self._client = AsyncOpenAI(base_url=self._base_url() + "/", api_key=token_provider, timeout=90, max_retries=2)
        return self._client

    async def complete(self, instructions: str, prompt: str, tier: str = "main", max_output_tokens: int = 1500,
                       effort: str | None = "low", purpose: str = "other", schema: dict | None = None) -> str:
        """Return the model's text answer; reasoning tokens count toward ``max_output_tokens``. With ``schema``
        (``{"name": ..., "schema": <JSON Schema>}``) the answer is JSON that follows it (structured output)."""
        import openai

        started = time.monotonic()
        client = self._get_client()
        model = self.deployment(tier)
        kwargs: dict = {"model": model, "instructions": instructions, "input": prompt,
                        "max_output_tokens": max_output_tokens}
        if effort:
            kwargs["reasoning"] = {"effort": effort}
        if schema:
            kwargs["text"] = {"format": {"type": "json_schema", "name": schema["name"], "schema": schema["schema"],
                                         "strict": True}}
        try:
            response = await client.responses.create(**kwargs)
        except openai.BadRequestError as exc:
            if not effort or "reasoning" not in str(exc).lower():
                raise
            kwargs.pop("reasoning")
            response = await client.responses.create(**kwargs)
        usage = getattr(response, "usage", None)
        log.info("llm usage purpose=%s tier=%s model=%s input_tokens=%s output_tokens=%s seconds=%.2f", purpose, tier,
                 model, getattr(usage, "input_tokens", None), getattr(usage, "output_tokens", None),
                 time.monotonic() - started)
        return (response.output_text or "").strip()

    async def close(self) -> None:
        if self._client is not None:
            await self._client.close()
            self._client = None
        if self._credential is not None:
            await self._credential.close()
            self._credential = None
