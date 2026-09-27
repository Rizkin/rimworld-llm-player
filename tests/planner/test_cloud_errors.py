from __future__ import annotations

import pytest

from rimplayer.config import Settings
from rimplayer.planner.cloud import CloudPlanner, cloud_planner_for, has_cloud_credentials
from rimplayer.planner.state import PlannerDecision, PlannerObservation, SemanticProposal
from rimplayer.planner.tools import SEMANTIC_TOOLS


class StatusProvider:
    def __init__(self, exc: Exception) -> None:
        self.exc = exc

    async def decide(self, observation: object, tools: object) -> PlannerDecision:
        raise self.exc


@pytest.mark.asyncio
async def test_cloud_429() -> None:
    planner = CloudPlanner(StatusProvider(RuntimeError("429 Too Many Requests")))
    obs = PlannerObservation(planner_request_id="x", observation_game_tick=1, day=1)
    decision = await planner.decide(obs, SEMANTIC_TOOLS)
    assert decision.escalation_reason == "cloud_unavailable"
    assert decision.proposals == []


@pytest.mark.asyncio
async def test_cloud_500() -> None:
    planner = CloudPlanner(StatusProvider(RuntimeError("500 Internal Server Error")))
    obs = PlannerObservation(planner_request_id="x", observation_game_tick=1, day=1)
    decision = await planner.decide(obs, SEMANTIC_TOOLS)
    assert decision.source == "cloud"
    assert decision.proposals == []


class ScriptedProvider:
    async def decide(self, observation: object, tools: object) -> PlannerDecision:
        return PlannerDecision(
            proposals=[
                SemanticProposal(
                    tool="choose_research_goal",
                    args={"project": "RecurveBow"},
                    rationale="low-risk research",
                )
            ],
            confidence=0.7,
            source="cloud",
        )


@pytest.mark.asyncio
async def test_cloud_valid_output() -> None:
    planner = CloudPlanner(ScriptedProvider())
    obs = PlannerObservation(planner_request_id="x", observation_game_tick=1, day=1)
    decision = await planner.decide(obs, SEMANTIC_TOOLS)
    assert decision.source == "cloud"
    assert decision.proposals[0].tool == "choose_research_goal"
    assert decision.proposals[0].args["project"] == "RecurveBow"
    assert decision.escalation_reason is None


def test_cloud_planner_for_missing_key() -> None:
    settings = Settings(cloud_enabled=True, openrouter_api_key="")
    assert has_cloud_credentials(settings) is False
    planner = cloud_planner_for(settings)
    assert planner.provider is None


class _FakeMessage:
    content = (
        '{"proposals":[{"tool":"choose_research_goal",'
        '"args":{"project":"RecurveBow"},"rationale":"x"}],"confidence":0.7}'
    )


class _FakeChoice:
    message = _FakeMessage()


class _FakeChat:
    choices = [_FakeChoice()]


class _FakeCompletions:
    def __init__(self) -> None:
        self.kwargs: dict[str, object] = {}

    async def create(self, **kwargs: object) -> _FakeChat:
        self.kwargs = kwargs
        return _FakeChat()


class _FakeChatAPI:
    def __init__(self) -> None:
        self.completions = _FakeCompletions()


class _FakeClient:
    last: dict[str, object] = {}

    def __init__(self, **kwargs: object) -> None:
        self.init = kwargs
        self.chat = _FakeChatAPI()
        self.closed = False
        _FakeClient.last = {"init": kwargs, "chat": self.chat}

    async def close(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_openrouter_provider_passes_reasoning_and_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import openai as openai_mod

    import rimplayer.planner.cloud as cloud_mod

    monkeypatch.setattr(openai_mod, "AsyncOpenAI", _FakeClient)

    class _Http:
        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(cloud_mod, "_http_client", lambda: _Http())
    settings = Settings(
        openrouter_api_key="sk-test",
        openrouter_model="~deepseek/deepseek-flash-latest",
        openrouter_base_url="https://openrouter.ai/api/v1",
        llm_api_mode="chat_completions",
        llm_reasoning_effort="low",
    )
    provider = cloud_mod.OpenRouterProvider(settings)
    obs = PlannerObservation(planner_request_id="x", observation_game_tick=1, day=1)
    decision = await provider.decide(obs, SEMANTIC_TOOLS)
    assert decision.proposals[0].tool == "choose_research_goal"
    captured = _FakeClient.last["chat"].completions.kwargs  # type: ignore[union-attr]
    assert captured["response_format"] == {"type": "json_object"}
    assert captured["extra_body"] == {"reasoning": {"effort": "low"}}
    assert captured["model"] == "~deepseek/deepseek-flash-latest"
