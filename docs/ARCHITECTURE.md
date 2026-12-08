# Architecture

This page explains how ReliefNet is put together and why. The step-by-step sequence for each workflow is in [workflows/](workflows/README.md); the agents are described one by one in [AGENTS.md](../AGENTS.md).

## Layers and the one dependency rule

```mermaid
flowchart TB
    web["web/ · dashboard and driver page"] -->|JSON over HTTPS| api
    api["api/ · roles, validation, mission state"] --> agents
    agents["agents/ · seven agents and the Coordinator"] --> core
    agents --> services
    services["services/ · Google, keyless and demo providers"] --> core
    core["core/ · pure rules: models, matching, hazards, safety, limits"]
```

Imports only point down. `core/` imports nothing from the other packages and performs no I/O, so every rule that decides what is dispatched (quantities, matching, hazard geometry, the safety gates) is deterministic and unit-tested without a network, a database or a model. `services/` hides each external system behind a small protocol (`Store`, `FieldStore`, `Weather`, `Routes`, `Geocoder`, `Events`), and `services/providers.py` picks the implementation once per mission: seeded demo data, keyless public services with SQLite, or Google services with Firestore.

## Who decides what

| Decision | Made by | Why there |
|---|---|---|
| What the report asks for | Demand agent: Gemini, validated by the same schema as the rule parser | Free text needs language understanding; the schema keeps the answer bounded |
| Quantities per item | `core/quantities.py` | Published per-person rules, not model guesses |
| Which vehicle and depot | `core/matching.py` | Reproducible and explainable: every assignment records why it won and the alternatives |
| Which road | Route agent: provider alternatives filtered by `core/hazards.py` | Providers know roads; only tested geometry decides what is safe |
| Whether to dispatch | An operator, or Autopilot under the same checks | People stay accountable; Autopilot cannot skip a check a person would run |
| Whether the records still hold | `core/safety.py`, inside the store transaction | The check and the reservation see the same data |
| The plan summary | Coordinator: Gemini, or a rule-based summary | Explanation only; it never changes an order |

## Order lifecycle

```mermaid
stateDiagram-v2
    [*] --> awaiting_approval: route clears every hazard
    [*] --> held: no safe route
    awaiting_approval --> dispatched: approved (operator or Autopilot), stock and vehicle reserved
    awaiting_approval --> rejected: operator rejects, nothing reserved
    awaiting_approval --> awaiting_approval: new hazard, safe detour found
    awaiting_approval --> held: new hazard, no safe detour
    dispatched --> dispatched: new hazard, simulated detour found
    dispatched --> review_required: new hazard in live mode, or no detour
    dispatched --> delivered: handoff confirmed, vehicle released once
    delivered --> [*]
    rejected --> [*]
```

Every transition appends a timestamped entry to the order's delivery log (`agents/explain.py`, `with_event`), and every hazard, approval, rejection and handoff bumps the mission revision, so an approval made on an older view is refused with 409.

## Algorithms and their cost

For R requests, V free vehicles, D depots, I items per request, A route alternatives, H hazards, P points per route and E edges per hazard polygon:

| Step | Method | Cost |
|---|---|---|
| Matching (`core/matching.py`) | Greedy: score every vehicle × depot pair, take the shortest trip that completes the load, else the largest partial load and repeat on trial copies of stock and fleet | O(R · k · V · D · I) for k vehicles per request, plus sorting the pairs |
| Nearby depots (`core/region.py`) | Distance to every depot, nearest first, 20 km radius with fallback to all | O(D log D) |
| Hazard check (`core/hazards.py`) | Local equirectangular projection; ray casting for points inside a polygon, segment intersection for crossings, closest-point distance for circles | O(P · E) per polygon, O(P) per circle |
| Route selection | Fastest alternative that clears every hazard | O(A · H · P · E) |
| Re-plan on a new hazard (`agents/coordinator.py`) | Test only the new hazard against each open order; re-route only those it crosses | O(orders · P · E) plus one routing call per affected order |
| Monitoring | Weather, Fleet, Inventory and Demand run concurrently (threads, or ADK `ParallelAgent` in Google live mode) | Wall time of the slowest check |

Weather is cached for five minutes per position, geocoding results in a bounded LRU cache, and public APIs are cached and rate-limited per service (`services/maps.py`, `services/geocoding.py`, `services/public_data.py`).

## Design decisions

- **Plan on trial copies, commit in one transaction.** Matching works on copies of stock and fleet, so a request that cannot be fully covered leaves nothing half-reserved. Reservation happens only on approval, in one SQLite or Firestore transaction that also writes the order and the outbox entry.
- **Outbox instead of publishing inline.** An approved order is written to a Firestore outbox in the same transaction and published to Pub/Sub afterwards (`services/cloud.py`), so a crash between the two never loses or duplicates a dispatch event. The scheduler tick retries anything pending.
- **Fallback at every external edge.** Gemini falls back to rules, live weather to a labelled simulation, road routing to a labelled straight-line estimate. Each reasoning card names the engine that actually ran.
- **One code path for people and Autopilot.** Autopilot calls the same Dispatch approval as an operator and holds any order that fails, with the reason in the log.

## Extending ReliefNet

- **A new data provider** (for example a different routing service): implement the protocol in `services/routes.py`, `services/weather.py` or `services/geocoding.py` and select it in `services/providers.py`. Agents and rules do not change.
- **A new store**: implement `FieldStore` in `services/store.py` and run `tests/contract/test_stores.py` against it; the contract suite is the specification.
- **A new supply item**: add its per-person rule to `core/quantities.py`; matching, safety and the dashboard handle any catalog item.
