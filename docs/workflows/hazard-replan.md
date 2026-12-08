# Hazard re-planning

`POST /api/missions/{key}/hazards` (verified hazard, live), `POST /api/simulate/flood` (drill). Code: `api/missions.py` (`record_hazard`), `agents/coordinator.py` (`replan`), `core/hazards.py`.

```mermaid
sequenceDiagram
    actor Operator
    participant API as api/routes.py
    participant Mission as api/missions.py
    participant Coord as Coordinator
    participant Hazards as core/hazards.py
    participant Route as Route agent

    Operator->>API: hazard polygon (e.g. flooded bridge)
    API->>Mission: record hazard, share with new plans
    Mission->>Coord: active orders + new zone
    loop each awaiting or dispatched order
        Coord->>Hazards: does its route cross the zone?
        alt crosses
            Coord->>Route: re-route from the vehicle's current position
            Route-->>Coord: detour clear of all hazards, or none (held for review)
        else clear
            Note over Coord: route and state unchanged
        end
    end
    Coord-->>Operator: affected orders marked (dashed amber), alert + reasoning step
```

Tests: `tests/integration/test_pipeline.py::test_flood_replans_only_active_intersection`, `tests/integration/test_pipeline.py::test_confirmed_global_hazard_applies_to_new_unique_requests`.
