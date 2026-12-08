# ReliefNet

## The problem

After a flood or other disaster, relief teams have to decide fast: **which shelter needs what, which depot has it, which vehicle is free, and which road is still safe**. The information is scattered (field reports in free text, changing weather, stock sheets, vehicle positions), and a wrong dispatch wastes scarce supplies or sends a truck into a flooded road. The challenge is an AI multi-agent system that **monitors conditions, checks supplies and vehicles, plans safe routes, and coordinates deliveries**, without taking control away from the people accountable for it.

## The solution in three sentences

ReliefNet runs seven agents: Demand reads the field report (Gemini, or a rule-based parser as fallback), while Weather & Hazard, Inventory and Fleet observe in parallel. Deterministic matching and the Route agent then turn those facts into hazard-checked delivery proposals. An operator approves each order, or Autopilot approves only orders that pass every safety check; the Dispatch agent then reserves stock and the vehicle in one transaction, and a new hazard re-routes only the orders it touches.

## How each part of the challenge is met

| Challenge clause | How ReliefNet does it | Code | Test that proves it |
|---|---|---|---|
| Understand unstructured field reports | Demand agent extracts headcount, items and priority; Gemini answers are validated against the same schema as the rule parser | `agents/demand_agent.py`, `services/reasoning.py`, `core/quantities.py` | `tests/unit/test_google_agents.py::test_gemini_rest_extracts_validated_demand_in_json_mode`, `tests/eval/test_demand.py::test_offline_eval_cases` |
| Monitor conditions | Weather & Hazard agent reads live weather per shelter and turns severe weather into advisory zones | `agents/weather_agent.py`, `services/maps.py`, `services/demo_live.py` | `tests/unit/test_planning_updates.py::test_advisory_does_not_block_handoff_but_still_screens_through_routes` |
| Check available supplies | Inventory agent lists stocked depots nearest the shelter (20 km first) | `agents/inventory_agent.py` | `tests/integration/test_device_location.py::test_service_area_and_nearest_depots` |
| Check available vehicles | Fleet agent keeps only free vehicles with a fresh GPS position | `agents/fleet_agent.py`, `core/limits.py` | `tests/contract/test_stores.py::test_vehicles_join_the_fleet_only_after_their_first_gps_fix` |
| Match supply to demand | Nearest vehicle and depot that carry the whole load; otherwise largest load first and split, rolled back if the request cannot be covered | `core/matching.py` | `tests/unit/test_core.py::test_split_and_exact_fit`, `tests/unit/test_core.py::test_failed_matching_leaves_stock_for_other_requests` |
| Plan safe routes | Route agent asks for road alternatives and rejects any that cross a hazard polygon | `agents/route_agent.py`, `core/hazards.py` | `tests/unit/test_core.py::test_polygon_circle_and_route_preference` |
| React to changing hazards | A new hazard re-routes only active orders whose route crosses it | `agents/coordinator.py` (`replan`), `api/missions.py` | `tests/integration/test_pipeline.py::test_flood_replans_only_active_intersection` |
| Coordinate deliveries with humans in control | Orders wait for approval; approval re-checks the revision, stock and capacity | `agents/dispatch_agent.py`, `core/safety.py`, `api/routes.py` | `tests/integration/test_pipeline.py::test_manual_request_approval_stock_and_delivery` |
| Autonomous coordination | Autopilot dispatches only orders that pass every safety check and holds the rest | `api/missions.py` (`autopilot`) | `tests/integration/test_open_access.py::test_autopilot_dispatches_safe_orders_without_waiting` |
| Track delivery to handoff | Live GPS from a signed driver link, then an operator-confirmed handoff that frees the vehicle once | `api/field.py`, `services/local_store.py`, `services/cloud.py` | `tests/integration/test_live_field.py::test_operator_handoff_records_delivery_once`, `tests/contract/test_stores.py::test_handoff_releases_the_vehicle_and_is_idempotent` |
| Multi-agent workflow, explained | Every plan carries one reasoning card per agent (inputs, steps, output, engine) and a delivery log per order | `agents/explain.py`, `agents/adk_runtime.py` | `tests/integration/test_auth_and_reasoning.py::test_every_agent_explains_its_work_and_orders_keep_a_delivery_log`, `tests/unit/test_google_agents.py::test_adk_parallel_agent_runs_monitoring_tools_concurrently` |

The full mapping, with the API endpoints and the dashboard page for each clause, is in [docs/PROBLEM_ALIGNMENT.md](docs/PROBLEM_ALIGNMENT.md). Sequence diagrams for each workflow are in [docs/workflows/](docs/workflows/), and every agent's inputs, outputs, model and tests are in [AGENTS.md](AGENTS.md).

## Agent pipeline

```mermaid
flowchart TD
    Request["Field report or hazard event"] --> Coordinator["Coordinator"]
    Coordinator --> Demand["Demand · Gemini Flash"]
    Coordinator --> Monitor["Parallel observation"]
    Monitor --> Weather["Weather & hazard"]
    Monitor --> Fleet["Fleet positions"]
    Monitor --> Inventory["Warehouse stock"]
    Demand --> Match["Deterministic matching"]
    Weather --> Route["Route & polygon checks"]
    Fleet --> Match
    Inventory --> Match
    Match --> Route
    Route --> Approval["Operator approval"]
    Approval --> Dispatch["Dispatch transaction"]
    Dispatch --> Event["Firestore outbox · Pub/Sub"]
    Request -->|Changed hazard| Route
```

## Run locally

### Keyless live mode

On Windows, install `requirements-offline.txt` once, then run `Start-ReliefNet-Free.cmd`. On the first run it writes private values to `.env.public`: an automation key, a session secret, and a first admin account (`admin@reliefnet.local` with a random `ADMIN_PASSWORD`). Open [localhost:8090](http://127.0.0.1:8090), sign in with that account, and open **Field setup**. Add operator and viewer accounts on the **Users** page. Field records are stored in `.reliefnet-public.sqlite3` and are initially empty.

1. Add a warehouse at a public address and enter verified stock. Use the catalog names Water, Food packs, Blankets, Hygiene kits, and Medicine for the supported request items.
2. Register a vehicle and open its private driver link on the device traveling with the vehicle. To use a separate phone, host the app on an HTTPS origin the phone can reach. Localhost on a phone refers to the phone itself.
3. Look up the shelter address and weather. Enter a public shelter address in the request form and a report like `30 people need food and water`. The system uses a local parser for intent, Open-Meteo for weather, OpenStreetMap Nominatim for geocoding and FOSSGIS OSRM for road geometry. Review the proposed delivery and confirm the handoff when received.

This mode is for light non-commercial testing. Public services have usage limits and availability can vary. Do not send confidential addresses to public geocoders. SQLite keeps stock, vehicle positions and orders on this machine. The dashboard uses a local route diagram and does not call Google Maps JavaScript. The Google mode remains available for Gemini and managed Google services.

### Offline demo

From the extracted `reliefnet` folder with Python 3.11:

```powershell
python -m pip install -r requirements-offline.txt
$env:USE_MOCKS = "true"
python -m uvicorn api.main:app --host 127.0.0.1 --port 8090 --no-access-log
```

Open [localhost:8090](http://127.0.0.1:8090) and the dashboard opens directly. With `REQUIRE_SIGN_IN=true`, pick a demo account on the sign-in page instead; all three use the password `ReliefNet-2026` (override it with `DEMO_PASSWORD`). Demo accounts exist only in mock mode. After installing dependencies, Windows users can also double-click `Start-ReliefNet.cmd`.

| Demo account | Role | Can do |
|---|---|---|
| `admin@reliefnet.demo` | Admin | Everything, plus create accounts, change roles and delete accounts |
| `operator@reliefnet.demo` | Operator | Plan requests, approve or reject orders, simulate floods, manage field records |
| `viewer@reliefnet.demo` | Viewer | Read the live mission, map, assignments and agent reasoning |

## Sign-in and roles

Sign-in is **off by default**: the dashboard opens straight in and everyone acts as the shared operations team. Set `REQUIRE_SIGN_IN=true` to turn on accounts and roles for a shared or public deployment. The rest of this section describes that mode.

- Accounts live on the server (`services/accounts.py`). Passwords are stored only as salted scrypt hashes, need 10+ characters mixing letters and numbers, and five wrong attempts lock the account for five minutes. Failed sign-ins give one generic message, so they do not reveal which emails exist.
- A successful sign-in sets an HMAC-signed session cookie (`api/security.py`): `HttpOnly`, `SameSite=Strict`, `Secure` on HTTPS, eight-hour expiry. Signing out revokes the token on the server. Each request re-reads the account, so role changes and deletions apply immediately.
- Roles rank Viewer and Driver (read only) < Operator (plan, approve, field records) < Admin (user management). The server enforces every check. The dashboard also hides controls a role cannot use. Admins cannot demote or delete themselves.
- `X-Operator-Key` still works for automation, and Cloud Scheduler keeps its own `SCHEDULER_KEY` for `POST /api/tick`.
- In live mode, set `SESSION_SECRET`, `ADMIN_EMAIL` and `ADMIN_PASSWORD` (see `.env.example`). The first admin is created when the account store is empty.

## Gemini with automatic fallback

Set `GOOGLE_API_KEY` and the Demand agent reads field reports with Gemini (`GEMINI_DEMAND_MODEL`, default `gemini-2.5-flash`) through Google ADK, or the Gemini REST API in JSON mode when ADK is not installed. The Coordinator asks Gemini to summarise the plan. Gemini output is validated against the same Pydantic schema as the rule-based parser. If Gemini times out, errors or returns invalid JSON, `FallbackReasoning` in `services/reasoning.py` switches to the rule-based agents for that request. The agent card then shows `Rule-based parser (Gemini unavailable)`, so the engine is always labelled honestly. The sidebar shows which engine is active. Admins can also click **Connect Gemini** under *AI engine* (`POST /api/ai/gemini`): the server checks the key with Google first, keeps it in memory only (never stored, logged or returned), and an empty key switches back to the rule-based agents.

## Autopilot

The **Autopilot** switch on the Overview (`POST /api/autopilot`, operator role) lets the Dispatch agent approve new orders by itself. It approves an order only when the same stock, vehicle capacity and hazard checks a human approval runs all pass; anything else is held for an operator with the reason in the delivery log. Autopilot is off by default, so a human approves every dispatch unless the team turns it on.

### Single-file demo

`python tools/build_standalone.py` writes `dist/ReliefNet-Standalone.html`: the same dashboard with the agents running in the browser, so it opens without a server and without sign-in. It uses live Open-Meteo weather, OSRM roads and Nominatim addresses, and **Connect Gemini** in the sidebar lets the Demand and Coordinator agents use Gemini with a key kept only in that tab.

## Demo walkthrough

0. Open the dashboard. The sidebar has Overview, Plan request, Approvals, Assignments and AI agents. With `REQUIRE_SIGN_IN=true`, admins also see Users and viewers watch the same mission read-only.
1. The dashboard loads two shelters and 30 people. Defaults are 3 litres of water and 2 food packs per person per day, 1 blanket per person, and 1 hygiene kit per four people, rounded up. An order with medicine includes one kit per ten people, rounded up. The sample manifests allocate 63 item units to A and 125 to B.
2. Approve Location A. The mock dispatcher dedicates the vehicle, deducts stock, emits a mock event, and updates the map position every six seconds until handoff.
3. Click **Simulate flood** while A is in transit. The flood polygon intersects the bridge route. A receives a detour. B keeps its original route and state.
4. Use the manual request form with `Flood in Ward 4. Govt School shelter has 120 people. Need water, food, medicine. Bridge road underwater.` The offline extractor finds the supported Ward 4 location, reports the unverified hazard, and assigns multiple vehicles when capacity requires it.
5. On **Plan request**, pick a **Quick report** preset (for example *Elderly care home · 25 people*) or build one with the people count, supply chips and urgency. Click **📍 Use my exact location** (or type any Hyderabad address, such as `Charminar`), then submit a report like `40 people need water and food.` The browser sends the device GPS fix, the server rejects locations outside Greater Hyderabad, the Inventory agent lists the nearest of seven seeded depots (Gachibowli, Miyapur, Kompally, Secunderabad, Uppal, LB Nagar, Shamshabad) within 20 km, and matching picks the nearest depot and vehicle that can fill the request.
6. After planning, **Assignments** shows for each order why that vehicle and depot won, the top five vehicle–depot options compared (vehicle → depot, depot → shelter, total trip, whether it carries the full load) and a timestamped delivery log. **AI agents** shows the agent network and one card per agent with its inputs, numbered reasoning steps, decision and engine (Gemini or rule-based). Approving an order adds the approver's email to the log. The Dispatch card and delivery log update as the truck loads, travels and arrives.
7. Demo mode uses seeded depots and fleet but real external data: Open-Meteo for current weather, OSRM / OpenStreetMap for road geometry, and Nominatim for addresses (`services/demo_live.py`). If a feed is unreachable, the plan falls back to simulated weather or a straight-line estimate and labels the source. Set `RELIEFNET_OFFLINE=1` to stay fully offline (the test suite does this).
8. Review the manifests before approval. In live mode, the operator sends a verified hazard polygon to `POST /api/missions/{id}/hazards`. Affected active orders require route review. Weather observations create conservative advisory areas, and no map output certifies actual road passability.

## How ReliefNet meets each evaluation criterion

### LLM agents for reasoning and tool agents for facts

Demand and Coordinator use LLMs to interpret unstructured reports and explain typed order proposals. They do not authorize dispatch or choose quantities, stock allocations, or safe geometry on their own. Weather, Fleet, Inventory, Route, and Dispatch are tool agents. They read provider records and apply tested rules. This separation keeps routing and inventory reproducible even when explanations vary. The keyless mode uses a local report parser and deterministic summaries.

### Code Quality

`core/models.py` defines Pydantic inputs (`extra="forbid"`) and validated domain data. `core/matching.py`, `core/hazards.py`, `core/safety.py` and `core/limits.py` hold pure calculations and named constants. HTTP handlers (`api/routes.py`) are separate from mission state (`api/missions.py`). The dashboard is split by concern into `web/js/` (core, render, map, actions, session, wire, main). `ruff` runs a strict rule set (docstrings, annotations, complexity ≤ 10, ≤ 6 arguments), `mypy` checks every module, and ESLint enforces complexity, depth and function-size limits on the browser code. `AGENTS.md` maps the seven named roles to their source.

### Security

Every API call except sign-in needs a signed-in account with the right role (see **Sign-in and roles**). `api/security.py` signs sessions with HMAC, revokes tokens on sign-out, uses constant-time key checks and bounded per-client rate limiting. `services/accounts.py` stores scrypt hashes and locks accounts after repeated failures. The strict Content Security Policy (`default-src 'self'`) blocks inline scripts and styles, and the dashboard builds all text with `textContent`. `api/main.py` applies request-size limits and security headers and exposes a same-origin dashboard. Non-JSON POSTs get 415 (a CSRF defence), bodies over 32 KB get 413, and responses carry `X-Frame-Options: DENY`, `Cross-Origin-Opener-Policy`, `Permissions-Policy` and HSTS on HTTPS. A Gemini key entered in the dashboard stays in memory only. Approvals verify the mission revision and run the safety checks before `services/cloud.py` commits stock and vehicle state. `agents/demand_agent.py` treats reports as untrusted and requires a schema. Set unique operator and Scheduler keys in live mode. Mock operations use isolated demo data and seeded demo accounts.

### Efficiency

`agents/coordinator.py` starts independent reads concurrently. `agents/adk_runtime.py` uses ADK ParallelAgent for live monitoring. `services/maps.py` caches weather for 300 seconds and `services/geocoding.py` uses a bounded LRU. A new polygon only revisits intersecting routes. The matcher uses a deterministic greedy allocation and rolls back incomplete assignments in planning. Responses over 1 KB are gzip-compressed, static assets revalidate by ETag instead of re-downloading, and the dashboard pauses polling in hidden tabs.

### Testing

- `tests/unit/`: split allocations, capacity, insufficient stock, polygon intersection, safety checks, quantities, Gemini REST and ADK runners against offline fakes.
- `tests/api/test_every_route.py`: every endpoint for anonymous 401, lower-role 403, unknown fields 422, out-of-range 422, missing records 404, 415, 413, rate limiting, and no leaked secrets or stack traces.
- `tests/contract/test_stores.py`: the same behaviour contract run against SQLite and an in-memory Firestore (stock reserved once, stale GPS ignored, idempotent handoff, outbox published once).
- `tests/integration/`: the full request → approval → delivery pipeline, flood re-routing, sign-in, roles, autopilot, keyless live mode and driver GPS.
- `tests/frontend/dashboard.test.mjs`: the dashboard sends the session cookie and never a stored key, pauses polling in hidden or signed-out tabs, and gates features by role.
- `tests/eval/`: deterministic demand evaluations.

```powershell
python -m pip install -r requirements-offline.txt -r requirements-dev.txt
python -m pytest --cov=core --cov-report=term-missing
python -m ruff check .
python -m mypy
npm install
npm run lint
npm test
```

The optional credentialed ADK evaluation uses `adk eval tests/eval/demand_eval tests/eval/demand.evalset.json` after installing the Google requirements and configuring Gemini. The pytest demand cases run offline.

### Accessibility

`web/index.html` includes landmarks, a skip link, labelled controls (including the sign-in form and the supply chips, which are real checkboxes), `aria-current` on the active page, focus moved to the main region on navigation, a progress bar with ARIA values, an assertive alerts region, a polite activity region, and a delivery table as a text alternative to the map. `web/styles.css` provides visible focus, responsive layout, and reduced-motion styles. Status text and symbols accompany colors.

### Alignment

See **How each part of the challenge is met** at the top and [docs/PROBLEM_ALIGNMENT.md](docs/PROBLEM_ALIGNMENT.md). The request, hazard and tick endpoints in `api/routes.py` show the whole loop. Weather is observed, fresh vehicles and available supplies are checked, route alternatives are filtered by polygons, and delivery orders wait for human authorization before dispatch, or, with **Autopilot** on, the Dispatch agent coordinates them autonomously once every safety check passes. The mock dashboard advances vehicles and confirms handoffs without network access. Live delivery updates depend on operator and GPS integrations.

### Effective use of Google Services

| Service | Purpose and evidence |
|---|---|
| Gemini + ADK | Flash extracts typed demand; Pro explains the coordinator’s proposal; ADK schedules independent monitoring steps. See `agents/`. |
| Maps Weather API | Current site conditions and severe-weather advisory input in `services/maps.py`. |
| Routes API | Alternative road polylines for pickup and delivery legs. Hazard rejection remains in `core/hazards.py`. |
| Geocoding API | Resolve typed shelter addresses with bounded caching in `services/geocoding.py`. |
| Maps JavaScript API | Live overlays in `web/js/map.js`. The offline map uses local geometry. |
| Firestore | Inventory, vehicle snapshots, transactional stock and order commitment, and durable outbox in `services/cloud.py`. |
| Pub/Sub | Emit approved order IDs from the outbox. Subscribers should deduplicate by order ID. |
| Secret Manager | Mount server keys as environment variables on Cloud Run. |
| Cloud Scheduler | Send periodic `POST /api/tick` requests to refresh weather and retry outbox publication. |
| Cloud Logging | Structured runtime messages in `api/main.py`. Request text and keys are excluded. |
| Cloud Run + Cloud Build | Non-root container and optional image build pipeline in `Dockerfile` and `cloudbuild.yaml`. |

## Live Google configuration

### Operator workflow

1. Complete the Google setup below, then start the live service. In Windows, `Start-ReliefNet-Live.cmd` reads `.env`. `Start-ReliefNet.cmd` opens the offline simulation.
2. Open **Live setup**, enter the operator key, and connect to Firestore. Add a real warehouse address and its confirmed stock in `Item: quantity` format.
3. Register a vehicle and share its private, eight-hour driver link with the device traveling with that vehicle. Use the deployed HTTPS origin for remote phones. The driver explicitly starts GPS sharing and keeps the page open. The dashboard shows the server's latest GPS record, including whether it has become stale.
4. Check the shelter address and live weather. Submit a field report that includes the full address, headcount and requested supplies. Enter a verified road closure through the hazard API when applicable. Review the returned route, availability and conditions before approving the order.
5. Once the receiving shelter confirms delivery, click **Confirm handoff**. Firestore records the operator-confirmed handoff and releases the vehicle for reassignment. Browser GPS reports are device-provided readings. They do not independently verify a driver's identity or delivery.

### Cloud setup

1. Install `requirements.txt`. Copy `.env.example` to `.env`, set `USE_MOCKS=false`, configure a private `OPERATOR_KEY` with at least 24 characters, and use `uvicorn api.main:app --env-file .env` for local Google testing. Environment-based Application Default Credentials supply the Firestore and Pub/Sub identity. Missing required Google settings select mock mode.
2. Configure Firestore `fleet` and `warehouses` collections with the shapes in `data/seed.json`; use each record's `id` as its document ID. A live vehicle requires a recent `updated_at` Unix timestamp in seconds. Populate verified field data and connect the fleet telemetry writer.
3. Restrict the server Maps key to the required web-service APIs. The browser key must be HTTP-referrer restricted to your authorized site origins and API-restricted to Maps JavaScript API. Use `GOOGLE_MAPS_MAP_ID` with a JavaScript map ID for deployment and `DEMO_MAP_ID` for local testing. Set a fully qualified Pub/Sub topic. Create a deploy identity with least-privilege access to Firestore, Pub/Sub, and the specific secrets.
4. Mount `GOOGLE_API_KEY`, `GOOGLE_MAPS_API_KEY`, `OPERATOR_KEY`, and `SCHEDULER_KEY` from Secret Manager. Set regular configuration separately. Create a five-minute Scheduler HTTP job targeting `/api/tick` with JSON `{}` and the scheduler access key. Keep the live service authenticated with Cloud Run IAM and configure Scheduler's invoker identity separately.

Deploy an offline evaluation instance from the project root:

```sh
gcloud run deploy reliefnet --source . --region asia-south1 --allow-unauthenticated --max-instances=1 --set-env-vars USE_MOCKS=true
```

Mission views currently reside in one instance and may be lost on restart. Approved live orders, device positions, confirmed hazards and outbox entries persist in Firestore. Live hazard replanning presents affected active orders for review. Simulate flood in a live session requires the operator key and opens an isolated drill with seeded data. Load demo mission remains mock-only. The Cloud Run container trusts the managed proxy's forwarded client headers and should be served behind a trusted ingress. Validate cloud integrations and origin restrictions with your Google project before accepting real sensitive field data.
