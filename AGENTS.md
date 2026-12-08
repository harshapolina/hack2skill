# ReliefNet agents

Seven agents, one job each. LLM agents read and explain; tool agents produce the facts and the only state changes. Gemini cannot call the approval or stock endpoints. The order they run in is drawn in [docs/workflows/plan-request.md](docs/workflows/plan-request.md).

| Agent | Kind and model | Inputs | Output | Code | Tests |
|---|---|---|---|---|---|
| Coordinator | LLM for the summary: `gemini-2.5-pro` (`GEMINI_COORDINATOR_MODEL`), rule-based summary as fallback. Orchestration itself is deterministic | Relief requests, recorded hazards, live flag | Order proposals in *Awaiting approval*, unmatched requests, selective re-plans, plan summary | `agents/coordinator.py`, `agents/adk_runtime.py` | `tests/integration/test_pipeline.py::test_flood_replans_only_active_intersection`, `tests/unit/test_planning_updates.py::test_coordinator_uses_json_reasoning_payload` |
| Demand | LLM: `gemini-2.5-flash` (`GEMINI_DEMAND_MODEL`) via ADK or REST JSON mode; rule-based parser as fallback | Untrusted field-report text | Headcount, items, priority, validated by Pydantic; per-item quantities | `agents/demand_agent.py`, `services/reasoning.py`, `core/quantities.py` | `tests/unit/test_google_agents.py::test_gemini_rest_extracts_validated_demand_in_json_mode`, `tests/eval/test_demand.py::test_offline_eval_cases` |
| Weather & Hazard | Tool: Google Weather API, or Open-Meteo in keyless mode | Shelter locations | Conditions per shelter, advisory zones for severe weather | `agents/weather_agent.py`, `services/maps.py`, `services/demo_live.py` | `tests/unit/test_planning_updates.py::test_advisory_does_not_block_handoff_but_still_screens_through_routes` |
| Inventory | Tool: Firestore, SQLite or seeded data | Shelter locations | Stocked depots, nearest first, within 20 km | `agents/inventory_agent.py` | `tests/integration/test_device_location.py::test_service_area_and_nearest_depots` |
| Fleet | Tool: Firestore, SQLite or seeded data | Live flag | Free vehicles with capacity and a GPS fix under 15 minutes old | `agents/fleet_agent.py`, `core/limits.py` | `tests/contract/test_stores.py::test_vehicles_join_the_fleet_only_after_their_first_gps_fix` |
| Route | Tool: Google Routes API, or OSRM in keyless mode | Vehicle → depot → shelter legs, hazard zones | Fastest route that clears every hazard, or none | `agents/route_agent.py`, `core/hazards.py` | `tests/unit/test_core.py::test_polygon_circle_and_route_preference` |
| Dispatch | Tool: transactional store | Approved order, hazards, approver | Reserved stock and vehicle, dispatched order, outbox entry | `agents/dispatch_agent.py`, `core/safety.py`, `services/cloud.py`, `services/local_store.py` | `tests/contract/test_stores.py::test_committing_an_order_reserves_stock_and_the_vehicle_once`, `tests/unit/test_core.py::test_safety_and_stock_invariants` |

Every plan includes one reasoning card per agent (`agents/explain.py`): inputs, numbered steps, output and the engine that actually ran. Tested by `tests/integration/test_auth_and_reasoning.py::test_every_agent_explains_its_work_and_orders_keep_a_delivery_log`.

The single-file demo runs the same seven agents in the browser (`tools/standalone/local_planner.js`, `tools/standalone/local_actions.js`).

Review `core/` for pure constraints, `services/` for provider interfaces, `api/` for HTTP handlers (`api/routes.py`) and mission state (`api/missions.py`), and `tests/integration/test_pipeline.py` for the complete mock workflow.
