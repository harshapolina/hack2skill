# Plan a relief request

`POST /api/requests` (operator role). Code: `api/routes.py` → `api/missions.py` → `agents/coordinator.py`.

```mermaid
sequenceDiagram
    actor Operator
    participant API as api/routes.py
    participant Demand as Demand agent
    participant Coord as Coordinator
    participant Weather as Weather & Hazard
    participant Inventory
    participant Fleet
    participant Match as core/matching.py
    participant Route as Route agent

    Operator->>API: report text + GPS or address
    API->>API: validate JSON (extra fields 422, >32 KB 413)
    API->>Demand: untrusted report text
    Demand-->>API: people, items, priority (Gemini, or rules on failure)
    API->>Coord: ReliefRequest
    par observed concurrently
        Coord->>Weather: shelter locations
        Weather-->>Coord: conditions + advisory zones
    and
        Coord->>Inventory: shelter locations
        Inventory-->>Coord: nearest stocked depots
    and
        Coord->>Fleet: live flag
        Fleet-->>Coord: free vehicles with fresh GPS
    end
    Coord->>Match: requests, depots, vehicles
    Match-->>Coord: assignments + why each won (or unmatched)
    loop each assignment
        Coord->>Route: vehicle → depot → shelter, hazards
        Route-->>Coord: fastest route clear of hazards, or none
    end
    Coord-->>API: orders "awaiting approval" + 7 reasoning cards
    API-->>Operator: plan to review (Approvals, AI agents)
```

Tests: `tests/integration/test_pipeline.py::test_manual_request_approval_stock_and_delivery`, `tests/integration/test_device_location.py::test_device_location_request_uses_nearest_depot`.
