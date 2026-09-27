from __future__ import annotations

import asyncio
import json
import ssl
from typing import Any

import httpx

from rimplayer.config import Settings
from rimplayer.logging import get_logger
from rimplayer.planner.prompts import CLOUD_SYSTEM
from rimplayer.planner.providers import BrainProvider
from rimplayer.planner.state import (
    PlannerDecision,
    PlannerObservation,
    SemanticProposal,
    ToolDefinition,
)

log = get_logger(__name__)

CLOUD_TIMEOUT_SECONDS = 20.0


def _http_client() -> httpx.AsyncClient:
    # Windows/AV MITM certs live in the OS store; certifi-only verify fails live.
    return httpx.AsyncClient(
        verify=ssl.create_default_context(),
        timeout=httpx.Timeout(max(1.0, CLOUD_TIMEOUT_SECONDS - 1.0), connect=5.0),
    )


class CloudPlanner:
    def __init__(self, provider: BrainProvider | None) -> None:
        self.provider = provider

    async def decide(
        self,
        observation: PlannerObservation,
        tools: list[ToolDefinition],
    ) -> PlannerDecision:
        if self.provider is None:
            return PlannerDecision(
                proposals=[],
                escalate=False,
                escalation_reason="cloud_unavailable",
                source="cloud",
            )
        try:
            return await asyncio.wait_for(
                self.provider.decide(observation, tools),
                timeout=CLOUD_TIMEOUT_SECONDS,
            )
        except Exception as exc:
            log.info("cloud planner failed: %s: %s", type(exc).__name__, str(exc)[:240])
            return PlannerDecision(
                proposals=[],
                source="cloud",
                escalation_reason="cloud_unavailable",
            )


def has_cloud_credentials(settings: Settings) -> bool:
    return bool((settings.openrouter_api_key or "").strip())


def cloud_planner_for(settings: Settings) -> CloudPlanner:
    if not settings.cloud_enabled or not has_cloud_credentials(settings):
        return CloudPlanner(None)
    return CloudPlanner(OpenRouterProvider(settings))


class OpenRouterProvider:
    """Cloud brain via OpenRouter (OpenAI-compatible HTTP SDK)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def decide(
        self,
        observation: PlannerObservation,
        tools: list[ToolDefinition],
    ) -> PlannerDecision:
        if not (self.settings.openrouter_api_key or "").strip():
            raise RuntimeError("openrouter_api_key missing")
        try:
            from openai import AsyncOpenAI
        except ImportError as exc:
            raise RuntimeError("openai extra is not installed") from exc
        kwargs: dict[str, Any] = {
            "api_key": self.settings.openrouter_api_key or None,
            "max_retries": 1,
        }
        if self.settings.openrouter_base_url:
            kwargs["base_url"] = self.settings.openrouter_base_url
        http_client = _http_client()
        kwargs["http_client"] = http_client
        client = AsyncOpenAI(**kwargs)
        model = self.settings.openrouter_model
        payload = {
            "observation": observation.model_dump(),
            "tools": [tool.model_dump() for tool in tools],
        }
        extra_body = {"reasoning": {"effort": self.settings.llm_reasoning_effort}}
        mode = self.settings.llm_api_mode.value
        try:
            if mode in {"auto", "responses"}:
                try:
                    response = await client.responses.create(
                        model=model,
                        input=[
                            {"role": "system", "content": CLOUD_SYSTEM},
                            {"role": "user", "content": json.dumps(payload)},
                        ],
                        extra_body=extra_body,
                    )
                    text = getattr(response, "output_text", None) or "{}"
                    return _parse(text, raw={"mode": "responses"})
                except Exception:
                    if mode == "responses":
                        raise
            chat = await client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": CLOUD_SYSTEM},
                    {"role": "user", "content": json.dumps(payload)},
                ],
                response_format={"type": "json_object"},
                extra_body=extra_body,
            )
            text = chat.choices[0].message.content or "{}"
            return _parse(text, raw={"mode": "chat_completions"})
        finally:
            await client.close()
            await http_client.aclose()


def _parse(text: str, raw: dict[str, Any]) -> PlannerDecision:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        data = json.loads(text[start : end + 1]) if start >= 0 and end > start else {}
    proposals = []
    for item in data.get("proposals") or data.get("tools") or []:
        if isinstance(item, dict) and "tool" in item:
            proposals.append(
                SemanticProposal(
                    tool=str(item["tool"]),
                    args=dict(item.get("args") or {}),
                    rationale=str(item.get("rationale") or ""),
                )
            )
    return PlannerDecision(
        proposals=proposals,
        confidence=data.get("confidence"),
        source="cloud",
        raw=raw,
    )
