import ast
import json
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import ValidationError

from agents.demand_agent import request_priority
from agents.weather_agent import advisory_zones
from core.hazards import intersects, select_route
from core.matching import match
from core.models import ReliefRequest, Route
from core.quantities import supply_quantities
from core.seed import DEPOT, A, B, DemoProviders, scenario
from services.reasoning import RealReasoning


def test_daily_defaults_and_partial_families():
    items = ["Water", "Food packs", "Blankets", "Hygiene kits", "Medicine"]
    assert supply_quantities(11, items) == dict(zip(items, [33, 22, 11, 3, 2], strict=True))
    assert supply_quantities(4, ["Hygiene kits"]) == {"Hygiene kits": 1}
    assert supply_quantities(10, ["Medicine"]) == {"Medicine": 1}


def test_advisory_does_not_block_handoff_but_still_screens_through_routes():
    demand = scenario()[0]
    (advisory,) = advisory_zones([demand], {demand.id: {"type": "HEAVY_RAIN"}})
    route = Route(path=[DEPOT, A], meters=4900, seconds=840, source="Test")
    assert intersects(route.path, advisory)
    assert select_route([route], [advisory], A) == route
    assert select_route([route], [advisory], B) is None
    assert select_route([route], [advisory.model_copy(update={"weather_advisory": False})], A) is None


def test_only_consecutive_route_points_are_removed():
    route = Route(path=[DEPOT, DEPOT, A, A, DEPOT], seconds=60, meters=1000, source="Test")
    assert route.path == [DEPOT, A, DEPOT]
    assert Route(path=[DEPOT, DEPOT], seconds=0, meters=0, source="Same location").path == [DEPOT]
    with pytest.raises(ValidationError):
        Route(path=[DEPOT, DEPOT], seconds=1, meters=100, source="Test")


def test_priority_is_ranked_once_and_legacy_labels_rejected():
    seed = scenario()[0]
    requests = [
        seed.model_copy(update={"priority": priority, "id": str(i)})
        for i, priority in enumerate(("LOW", "HIGH", "CRITICAL", "MEDIUM", "HIGH"))
    ]
    ordered = request_priority(requests)
    assert [row.id for row in ordered] == ["2", "1", "4", "3", "0"]
    provider = DemoProviders()
    assigned, _ = match(ordered, provider.inventory(), provider.fleet())
    assert assigned[0].request.priority == "CRITICAL"
    with pytest.raises(ValidationError):
        ReliefRequest.model_validate({**seed.model_dump(), "priority": "urgent"})


@pytest.mark.asyncio
async def test_coordinator_uses_json_reasoning_payload(monkeypatch):
    from services import reasoning

    complete = AsyncMock(return_value="Checked the proposal.")
    monkeypatch.setattr(reasoning, "run_reasoning", complete)
    monkeypatch.setattr(reasoning.coordinator, "build_agent", Mock(return_value=object()))
    facts = [
        {
            "destination": "Ward 4",
            "items": {"Food packs": 20},
            "vehicle": "VAN",
            "route_minutes": 14,
            "hazards_avoided": ["closed-bridge"],
            "status": "awaiting_approval",
        }
    ]
    assert await RealReasoning().explain(facts) == "Checked the proposal."
    assert json.loads(complete.call_args.args[1]) == {"orders": facts}


def test_cloud_configuration_and_browser_contract():
    root = Path(__file__).resolve().parents[2]
    docker = (root / "Dockerfile").read_text(encoding="utf8")
    build = (root / "cloudbuild.yaml").read_text(encoding="utf8")
    js = "\n".join(path.read_text(encoding="utf8") for path in sorted((root / "web" / "js").glob("*.js")))
    assert "--proxy-headers" in docker and "--forwarded-allow-ips=" in docker
    assert "--set-secrets=" in build and "--min-instances=1" in build
    assert all(
        f"{key}={key}:latest" in build
        for key in ("GOOGLE_API_KEY", "GOOGLE_MAPS_API_KEY", "OPERATOR_KEY", "SCHEDULER_KEY")
    )
    assert "Agent 25" not in js and "reliefnet-demo" not in js
    assert "AdvancedMarkerElement" in js and "libraries=marker" in js and "mapId:" in js
    assert "document.hidden" in js


def test_public_functions_documented_and_typed():
    root = Path(__file__).resolve().parents[2]
    missing = []
    for directory in ("agents", "api", "services"):
        for file in (root / directory).glob("*.py"):
            tree = ast.parse(file.read_text(encoding="utf-8-sig"))
            public = list(tree.body)
            public.extend(item for node in tree.body if isinstance(node, ast.ClassDef) for item in node.body)
            for function in public:
                if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)) or function.name.startswith("_"):
                    continue
                args = function.args.posonlyargs + function.args.args + function.args.kwonlyargs
                if (
                    not ast.get_docstring(function)
                    or function.returns is None
                    or any(arg.annotation is None for arg in args if arg.arg not in {"self", "cls"})
                ):
                    missing.append(f"{file.name}:{function.name}")
    assert not missing, missing


def test_reliefnet_agent_labels_and_reviewer_documentation():
    root = Path(__file__).resolve().parents[2]
    for source, name in (("demand_agent.py", "reliefnet_demand"), ("coordinator.py", "reliefnet_coordinator")):
        assert f'name="{name}"' in (root / "agents" / source).read_text(encoding="utf8")
    readme = (root / "README.md").read_text(encoding="utf8")
    assert "LLM agents for reasoning and tool agents for facts" in readme
    assert "HTTP-referrer restricted" in readme
