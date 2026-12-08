# Live delivery tracking and handoff

Code: `api/field.py`, `web/driver.js`, `services/local_store.py`, `services/cloud.py`.

```mermaid
sequenceDiagram
    actor Operator
    actor Driver
    participant API as api/field.py
    participant Store as Firestore / SQLite
    participant Dashboard

    Operator->>API: register vehicle, create driver link
    API-->>Operator: signed link, valid 8 hours
    Operator-->>Driver: share link
    Driver->>API: POST /api/live/gps (X-Driver-Token)
    API->>Store: keep the newest fix only
    loop every few seconds while the page is visible
        Dashboard->>API: GET /api/missions/{key}
        API-->>Dashboard: vehicle position, stale flag, progress
    end
    Operator->>API: POST /api/missions/{key}/orders/{id}/handoff
    API->>Store: record delivery, free the vehicle (once)
    API-->>Dashboard: order delivered
```

Tests: `tests/integration/test_live_field.py::test_live_setup_requires_operator_and_links_vehicle`, `tests/integration/test_live_field.py::test_operator_handoff_records_delivery_once`, `tests/contract/test_stores.py::test_older_gps_readings_are_ignored`.
