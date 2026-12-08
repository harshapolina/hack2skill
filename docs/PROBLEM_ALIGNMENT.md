# Problem alignment

ReliefNet is built for one job: getting the right relief supplies to the right shelter on a safe road, quickly, with a person accountable for every dispatch. This page maps each part of that challenge to the code that does it, the API and dashboard page where you can see it, and the test that fails if it breaks. `tests/unit/test_alignment_docs.py` checks that every file and test named here exists.

## The challenge, clause by clause

### 1. Understand unstructured field reports

- **What happens:** a report such as `Flood in Ward 4. Govt School shelter has 120 people. Need water, food, medicine.` becomes a typed `ReliefRequest`: headcount, items, priority and location. Quantities follow published daily defaults (3 L water and 2 food packs per person, 1 blanket per person, 1 hygiene kit per 4 people, 1 medicine kit per 10 people).
- **Agent:** Demand (`agents/demand_agent.py`). Gemini (`gemini-2.5-flash` by default) reads the report through Google ADK or the Gemini REST API in JSON mode. Its answer must pass the same Pydantic schema as the rule-based parser; if Gemini errors, times out or answers outside the schema, `services/reasoning.py` falls back to rules and the card says so.
- **Where to see it:** `POST /api/requests`; dashboard **Plan request**, then the Demand card on **AI agents**.
- **Tests:** `tests/unit/test_google_agents.py::test_gemini_rest_extracts_validated_demand_in_json_mode`, `tests/unit/test_google_agents.py::test_gemini_rest_rejects_answers_outside_the_schema`, `tests/unit/test_planning_updates.py::test_daily_defaults_and_partial_families`, `tests/eval/test_demand.py::test_offline_eval_cases`, `tests/integration/test_auth_and_reasoning.py::test_gemini_failures_fall_back_to_rules`, `tests/unit/test_agents.py::test_rule_based_parser_reads_people_items_and_priority` (including a prompt-injection report).

### 2. Monitor conditions

- **What happens:** live weather is read for every shelter. Heavy rain or thunderstorms become advisory zones that routes are screened against; operators record verified hazards (for example a flooded bridge) as polygons.
- **Agent:** Weather & Hazard (`agents/weather_agent.py`), using `services/maps.py` (Google Weather) or `services/demo_live.py` (Open-Meteo), cached for 300 s.
- **Where to see it:** `POST /api/missions/{key}/hazards`, `POST /api/simulate/flood`, `POST /api/tick`; red zones on the **Overview** map.
- **Tests:** `tests/unit/test_planning_updates.py::test_advisory_does_not_block_handoff_but_still_screens_through_routes`, `tests/integration/test_pipeline.py::test_confirmed_global_hazard_applies_to_new_unique_requests`, `tests/integration/test_device_location.py::test_live_weather_falls_back_and_geocoder_stays_in_hyderabad`, `tests/unit/test_agents.py::test_only_severe_weather_creates_an_advisory_zone`.

### 3. Check available supplies

- **What happens:** only depots with stock are considered, nearest first, within 20 km of the shelter (all depots if none is that close).
- **Agent:** Inventory (`agents/inventory_agent.py`).
- **Where to see it:** Inventory card on **AI agents**; **Field setup** in live mode to enter verified stock.
- **Tests:** `tests/integration/test_device_location.py::test_service_area_and_nearest_depots`, `tests/integration/test_device_location.py::test_device_location_request_uses_nearest_depot`, `tests/contract/test_stores.py::test_warehouses_are_created_once`, `tests/unit/test_rules.py::test_nearby_depots_rank_by_distance_and_fall_back_to_all`.

### 4. Check available vehicles

- **What happens:** vehicles already on a delivery are excluded; in live mode a vehicle joins the fleet only after its first GPS fix and drops out when the fix is older than 15 minutes.
- **Agent:** Fleet (`agents/fleet_agent.py`), with the freshness rule in `core/limits.py`.
- **Where to see it:** Fleet card on **AI agents**; driver links on **Field setup**.
- **Tests:** `tests/contract/test_stores.py::test_vehicles_join_the_fleet_only_after_their_first_gps_fix`, `tests/contract/test_stores.py::test_older_gps_readings_are_ignored`, `tests/unit/test_rules.py::test_gps_freshness_boundaries`, `tests/unit/test_agents.py::test_fleet_agent_drops_busy_vehicles_and_stale_positions_in_live_mode`.

### 5. Match supply to demand

- **What happens:** for each request, highest priority first, the nearest vehicle and depot pair that carries the whole load wins. If no single vehicle can, the largest load goes first and the rest is split. Planning runs on trial copies, so a request that cannot be fully covered leaves stock untouched for the next one. Every assignment records why it won and the top five alternatives.
- **Code:** `core/matching.py`, called by the Coordinator (`agents/coordinator.py`).
- **Where to see it:** **Assignments** shows the comparison table for each order.
- **Tests:** `tests/unit/test_core.py::test_split_and_exact_fit`, `tests/unit/test_core.py::test_failed_matching_leaves_stock_for_other_requests`, `tests/unit/test_planning_updates.py::test_priority_is_ranked_once_and_legacy_labels_rejected`, `tests/unit/test_rules.py::test_matching_never_hands_one_vehicle_to_two_requests`. The in-browser demo planner gives the same result: `tests/frontend/standalone.test.mjs`.

### 6. Plan safe routes

- **What happens:** the Route agent asks for road alternatives (Google Routes API, or OSRM in keyless mode) and keeps the fastest one that does not cross a hazard polygon or come within its radius. If none is safe, the order is held for review instead of dispatched.
- **Agent:** Route (`agents/route_agent.py`), with geometry in `core/hazards.py`.
- **Where to see it:** routes on the **Overview** map; Route card on **AI agents**.
- **Tests:** `tests/unit/test_core.py::test_polygon_circle_and_route_preference`, `tests/unit/test_planning_updates.py::test_only_consecutive_route_points_are_removed`, `tests/unit/test_rules.py::test_a_leg_crossing_a_polygon_is_caught_even_with_no_point_inside`, `tests/unit/test_rules.py::test_select_route_takes_the_fastest_safe_alternative_or_none`.

### 7. React to changing hazards

- **What happens:** when a hazard is recorded, only active orders whose route crosses it are re-routed (dashed amber on the map); the others keep their route and state. In live mode affected orders go back to review.
- **Code:** `agents/coordinator.py` (`replan`), `api/missions.py` (`record_hazard`).
- **Where to see it:** **Simulate flood** on the **Overview**.
- **Tests:** `tests/integration/test_pipeline.py::test_flood_replans_only_active_intersection`, `tests/integration/test_public_mode.py::test_live_flood_drill_is_key_protected_and_isolated`, `tests/unit/test_agents.py::test_replan_touches_only_orders_whose_route_crosses_the_new_hazard`.

### 8. Coordinate deliveries with people in control

- **What happens:** every order starts as *Awaiting approval*. Approving re-checks the mission revision (so nobody approves a plan they have not seen), stock, vehicle capacity and hazards, then reserves stock and the vehicle in one transaction. Rejecting uses no stock.
- **Agent:** Dispatch (`agents/dispatch_agent.py`), checks in `core/safety.py` (`check` before approval, `confirm_unchanged` inside the store transaction), transaction in `services/cloud.py` (Firestore) or `services/local_store.py` (SQLite).
- **Where to see it:** **Approvals**; `POST /api/missions/{key}/orders/{order_id}/approve` and `/reject`.
- **Tests:** `tests/integration/test_pipeline.py::test_manual_request_approval_stock_and_delivery`, `tests/unit/test_core.py::test_safety_and_stock_invariants`, `tests/contract/test_stores.py::test_committing_an_order_reserves_stock_and_the_vehicle_once`, `tests/contract/test_stores.py::test_orders_are_refused_when_stock_or_records_changed`, `tests/unit/test_rules.py::test_confirm_unchanged_refuses_records_that_moved_on`, `tests/unit/test_agents.py::test_dispatch_refuses_an_order_whose_route_now_crosses_a_hazard`.

### 9. Coordinate autonomously when the team allows it

- **What happens:** with **Autopilot** on, the Dispatch agent approves new orders itself, but only those that pass exactly the checks a human approval runs; anything else is held with the reason in the delivery log. Autopilot is off by default.
- **Code:** `api/missions.py` (`autopilot`), `api/routes.py` (`POST /api/autopilot`).
- **Tests:** `tests/integration/test_open_access.py::test_autopilot_dispatches_safe_orders_without_waiting`.

### 10. Track each delivery to handoff

- **What happens:** the driver opens a signed, eight-hour link on the phone in the vehicle and shares GPS; the dashboard shows progress and whether the fix is stale. The operator confirms the handoff once the shelter receives it, which frees the vehicle exactly once. Approved orders are published once through the Firestore outbox to Pub/Sub.
- **Code:** `api/field.py`, `web/driver.js`, `services/local_store.py`, `services/cloud.py`.
- **Where to see it:** **Assignments** delivery log; **Field setup**.
- **Tests:** `tests/integration/test_live_field.py::test_operator_handoff_records_delivery_once`, `tests/integration/test_public_mode.py::test_keyless_live_request_to_handoff`, `tests/contract/test_stores.py::test_handoff_releases_the_vehicle_and_is_idempotent`, `tests/contract/test_stores.py::test_firestore_outbox_publishes_each_approved_order_once`.

### 11. A multi-agent workflow you can audit

- **What happens:** the Coordinator runs Weather, Fleet, Inventory and Demand concurrently (ADK `ParallelAgent` in live mode), then Route and Dispatch. Every plan carries one reasoning card per agent (inputs, numbered steps, output, engine) and every order a timestamped delivery log, so an operator can see why each decision was made. LLMs explain and extract; they never approve dispatch or change stock.
- **Code:** `agents/coordinator.py`, `agents/adk_runtime.py`, `agents/explain.py`.
- **Where to see it:** **AI agents** and the agent network on the **Overview**.
- **Tests:** `tests/integration/test_auth_and_reasoning.py::test_every_agent_explains_its_work_and_orders_keep_a_delivery_log`, `tests/unit/test_google_agents.py::test_adk_parallel_agent_runs_monitoring_tools_concurrently`, `tests/unit/test_planning_updates.py::test_coordinator_uses_json_reasoning_payload`.

## What ReliefNet deliberately does not claim

- A map route is not proof that a road is passable; operators confirm hazards on the ground.
- Browser GPS is a device-reported reading, not proof of a driver's identity or of delivery; handoff is confirmed by the operator.
- Gemini never authorises dispatch or chooses stock allocations; it extracts demand and explains plans.
