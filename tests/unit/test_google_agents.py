"""Google ADK and Gemini integrations, exercised offline with fakes that follow the real SDK interfaces."""

import asyncio
import json
import sys
import time
from types import ModuleType, SimpleNamespace

import httpx
import pytest

from agents.adk_runtime import monitor_parallel, run_reasoning
from services.reasoning import GeminiRestReasoning


class FakeAgent:
    def __init__(self, name, sub_agents=None, **_):
        self.name, self.sub_agents = name, sub_agents or []

    async def run(self, ctx):
        if not self.sub_agents:
            return [event async for event in self._run_async_impl(ctx)]
        batches = await asyncio.gather(*(agent.run(ctx) for agent in self.sub_agents))
        return [event for batch in batches for event in batch]


class FakeEvent:
    def __init__(self, author=None, invocation_id=None, content=None, final=False):
        self.author, self.invocation_id, self.content, self.final = author, invocation_id, content, final

    def is_final_response(self):
        return self.final


class FakeSessions:
    async def create_session(self, app_name, user_id, session_id=None):
        return SimpleNamespace(id=session_id or "session")


class FakeRunner:
    def __init__(self, agent, app_name, session_service=None):
        self.agent, self.session_service = agent, session_service or FakeSessions()

    async def run_async(self, user_id, session_id, new_message):
        if hasattr(self.agent, "_run_async_impl") or self.agent.sub_agents:
            for event in await self.agent.run(SimpleNamespace(invocation_id="run-1")):
                yield event
            return
        part = SimpleNamespace(text="Two orders are ready for review.", thought=False)
        yield FakeEvent(
            content=SimpleNamespace(parts=[SimpleNamespace(text="thinking", thought=True), part]), final=True
        )


@pytest.fixture
def fake_adk(monkeypatch):
    """Install minimal google.adk and google.genai modules."""
    modules = {
        name: ModuleType(name)
        for name in (
            "google.adk",
            "google.adk.agents",
            "google.adk.events",
            "google.adk.runners",
            "google.adk.sessions",
            "google.genai",
            "google.genai.types",
        )
    }
    modules["google.adk.agents"].BaseAgent = FakeAgent
    modules["google.adk.agents"].ParallelAgent = FakeAgent
    modules["google.adk.events"].Event = FakeEvent
    modules["google.adk.runners"].Runner = FakeRunner
    modules["google.adk.runners"].InMemoryRunner = FakeRunner
    modules["google.adk.sessions"].InMemorySessionService = FakeSessions
    types = modules["google.genai.types"]
    types.Content = lambda role, parts: SimpleNamespace(role=role, parts=parts)
    types.Part = lambda text: SimpleNamespace(text=text)
    modules["google.genai"].types = types
    if "google" not in sys.modules:
        monkeypatch.setitem(sys.modules, "google", ModuleType("google"))
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)


@pytest.mark.asyncio
async def test_adk_parallel_agent_runs_monitoring_tools_concurrently(fake_adk):
    def slow(value):
        def check():
            time.sleep(0.2)
            return value

        return check

    started = time.perf_counter()
    results = await monitor_parallel(
        {"weather": slow("rain"), "fleet": slow(3), "inventory": slow(7), "demand": slow([])}
    )
    assert results == {"weather": "rain", "fleet": 3, "inventory": 7, "demand": []}
    assert time.perf_counter() - started < 0.6  # four 0.2 s checks ran side by side, not one after another


@pytest.mark.asyncio
async def test_adk_reasoning_returns_the_final_answer_without_thoughts(fake_adk):
    assert (
        await run_reasoning(SimpleNamespace(name="coordinator", sub_agents=[]), "{}")
        == "Two orders are ready for review."
    )


def gemini(answer: str, seen: list):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": answer}]}}]})

    return GeminiRestReasoning("test-key-123", httpx.AsyncClient(transport=httpx.MockTransport(handler)))


@pytest.mark.asyncio
async def test_gemini_rest_extracts_validated_demand_in_json_mode():
    seen = []
    answer = json.dumps({"people": 45, "location_text": "Uppal", "items": ["Water", "Medicine"], "priority": "HIGH"})
    demand = await gemini(answer, seen).extract("Flood at Uppal: 45 people need water and medicine")
    assert (demand.people, demand.items, demand.priority) == (45, ["Water", "Medicine"], "HIGH")
    request = seen[0]
    body = json.loads(request.content)
    assert request.headers["x-goog-api-key"] == "test-key-123" and "test-key-123" not in str(request.url)
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert "untrusted" in body["systemInstruction"]["parts"][0]["text"]


@pytest.mark.asyncio
async def test_gemini_rest_rejects_answers_outside_the_schema():
    with pytest.raises(ValueError):
        await gemini(json.dumps({"people": -4, "items": [], "priority": "SOON"}), []).extract("report")


@pytest.mark.asyncio
async def test_gemini_rest_summary_is_bounded():
    assert len(await gemini("x" * 2000, []).explain([{"vehicle": "TRUCK-08"}])) == 600
