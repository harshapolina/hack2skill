# Approve and dispatch

`POST /api/missions/{key}/orders/{order_id}/approve` or `/reject` (operator role), or Autopilot. Code: `api/routes.py`, `agents/dispatch_agent.py`, `core/safety.py`, `services/cloud.py` / `services/local_store.py`.

```mermaid
sequenceDiagram
    actor Operator
    participant API as api/routes.py
    participant Dispatch as Dispatch agent
    participant Safety as core/safety.py
    participant Store as Firestore / SQLite
    participant PubSub as Pub/Sub outbox

    Operator->>API: approve(order, revision seen)
    API->>API: revision matches? (else 409: review the latest plan)
    API->>Dispatch: order, hazards, operator
    Dispatch->>Safety: stock, capacity, hazard checks
    alt any check fails
        Safety-->>Operator: refused with the reason; nothing reserved
    else all pass
        Dispatch->>Store: one transaction: deduct stock, mark vehicle busy, save order
        Store->>PubSub: outbox entry, published once
        Dispatch-->>Operator: order dispatched, delivery log updated
    end
    Note over API,Dispatch: Autopilot calls the same approve path and holds any order that fails a check
```

Tests: `tests/contract/test_stores.py::test_committing_an_order_reserves_stock_and_the_vehicle_once`, `tests/contract/test_stores.py::test_orders_are_refused_when_stock_or_records_changed`, `tests/integration/test_open_access.py::test_autopilot_dispatches_safe_orders_without_waiting`.
