"""Google ADK runtime: LLM reasoning runs and the ParallelAgent that runs the monitoring tools side by side."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any, Callable
from uuid import uuid4


async def run_reasoning(agent: Any, text: str) -> str:
    """Run an ADK reasoning agent and return its final text."""
    from google.adk.runners import Runner
    from google.adk.sessions import InMemorySessionService
    from google.genai import types

    sessions = InMemorySessionService()
    session = await sessions.create_session(app_name="reliefnet", user_id="operator", session_id=uuid4().hex)
    runner = Runner(agent=agent, app_name="reliefnet", session_service=sessions)
    message = types.Content(role="user", parts=[types.Part(text=text)])
    async for event in runner.run_async(user_id="operator", session_id=session.id, new_message=message):
        if event.is_final_response() and event.content:
            answer = "".join(part.text or "" for part in event.content.parts or [] if not part.thought)
            if answer.strip():
                return answer
    raise ValueError("Gemini returned no usable response.")


async def monitor_parallel(operations: dict[str, Callable[[], Any]]) -> dict[str, Any]:
    """Run deterministic tools inside ADK's parallel agent lifecycle."""
    from google.adk.agents import BaseAgent, ParallelAgent
    from google.adk.events import Event
    from google.adk.runners import InMemoryRunner
    from google.genai import types

    results = {}

    class Monitor(BaseAgent):
        async def _run_async_impl(self, ctx: Any) -> AsyncIterator[Any]:
            results[self.name] = await asyncio.to_thread(operations[self.name])
            yield Event(author=self.name, invocation_id=ctx.invocation_id)

    root = ParallelAgent(name="reliefnet_monitor", sub_agents=[Monitor(name=name) for name in operations])
    runner = InMemoryRunner(agent=root, app_name="reliefnet_monitor")
    session = await runner.session_service.create_session(app_name="reliefnet_monitor", user_id="operator")
    message = types.Content(role="user", parts=[types.Part(text="Refresh operational data.")])
    async for _ in runner.run_async(user_id="operator", session_id=session.id, new_message=message):
        pass
    return results
