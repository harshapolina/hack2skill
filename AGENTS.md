# ReliefNet agent map

| Agent | File | Verifiable output |
|---|---|---|
| Coordinator | `agents/coordinator.py` | Parallel read results, order proposals, and selective replans |
| Weather & Hazard | `agents/weather_agent.py` | Per-site conditions and advisory polygons |
| Fleet | `agents/fleet_agent.py` | Available vehicles with fresh positions and capacities |
| Inventory | `agents/inventory_agent.py` | Warehouse and stock snapshots |
| Demand | `agents/demand_agent.py` | Typed demand extracted from an untrusted field report |
| Route | `agents/route_agent.py` | Fastest returned route that passes recorded hazard checks |
| Dispatch | `agents/dispatch_agent.py` | Approved order, stock reservation, and outbox entry |

Review `core/` for pure constraints, `services/` for provider interfaces, and `tests/integration/test_pipeline.py` for the complete mock workflow. Gemini cannot invoke the approval or stock mutation endpoints.
