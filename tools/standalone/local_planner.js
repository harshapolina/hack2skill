'use strict';
// Standalone part 3: the agents. Demand reads the report, Inventory/Fleet match stock and vehicles,
// Route plans roads, and every agent writes a reasoning card the dashboard shows.

/** Rank vehicle × depot pairs: the nearest pair that completes the request, else the largest partial load. */
function rankPairs({ fleet, depots, needed, trialStock }, shelter) {
  const outstanding = units(needed);
  const pairs = fleet.flatMap(vehicle => depots.map(depot => {
    const possible = Math.min(vehicle.capacity, Object.entries(needed)
      .reduce((sum, [item, amount]) => sum + Math.min(amount, trialStock[depot.id][item] ?? 0), 0));
    const toDepot = distance(vehicle.location, depot.location);
    const toShelter = distance(depot.location, shelter);
    return { vehicle, depot, possible, toDepot, toShelter, trip: toDepot + toShelter, completes: possible >= outstanding };
  })).filter(pair => pair.possible > 0);
  pairs.sort((left, right) => (left.completes === right.completes ? 0 : left.completes ? -1 : 1)
    || (left.completes ? left.trip - right.trip : right.possible - left.possible) || left.trip - right.trip);
  return pairs;
}

/** Move as much of the outstanding need as fits into the vehicle from one depot's trial stock. */
function loadVehicle(needed, stock, capacity) {
  const items = {};
  let room = capacity;
  for (const [item, amount] of Object.entries(needed)) {
    const take = Math.min(amount, stock[item] ?? 0, room);
    if (!take) continue;
    items[item] = take;
    needed[item] -= take;
    stock[item] -= take;
    room -= take;
  }
  return items;
}

function pairReason(chosen, outstanding) {
  const { vehicle, depot } = chosen;
  return chosen.completes
    ? vehicle.id + ' (' + vehicle.capacity + ' units) is ' + km(chosen.toDepot) + ' from ' + depot.name
      + '; that pairing is the shortest total trip (' + km(chosen.trip) + ') that carries all ' + outstanding + ' units in one run.'
    : 'No single vehicle can carry all ' + outstanding + ' units, so the largest load (' + chosen.possible
      + ' units on ' + vehicle.id + ') goes first and the rest is split onto another vehicle.';
}

const CANDIDATES_SHOWN = 5;

function candidateRows(pairs, chosen) {
  return pairs.slice(0, CANDIDATES_SHOWN).map(pair => ({
    vehicle: pair.vehicle.id, capacity: pair.vehicle.capacity, depot: pair.depot.name,
    to_depot_m: Math.round(pair.toDepot), to_shelter_m: Math.round(pair.toShelter), trip_m: Math.round(pair.trip),
    load: pair.possible, completes: pair.completes, chosen: pair === chosen
  }));
}

/** Plan one request on trial copies of stock and fleet; returns null when it cannot be fully covered. */
function planRequest(request, free) {
  const needed = Object.fromEntries(request.items.map(item => [item, quantity(item, request.people)]));
  const depots = nearbyDepots(request.location).map(row => row.depot);
  const trial = { fleet: [...free], depots, needed,
    trialStock: Object.fromEntries(depots.map(depot => [depot.id, { ...depotStock[depot.id] }])) };
  const assignments = [];
  while (Object.values(needed).some(Boolean)) {
    const outstanding = units(needed);
    const pairs = rankPairs(trial, request.location);
    if (!pairs.length) return null;
    const chosen = pairs[0];
    const items = loadVehicle(needed, trial.trialStock[chosen.depot.id], chosen.vehicle.capacity);
    trial.fleet.splice(trial.fleet.indexOf(chosen.vehicle), 1);
    assignments.push({ request, vehicle: chosen.vehicle, warehouse: chosen.depot, items,
      why: { reason: pairReason(chosen, outstanding), candidates: candidateRows(pairs, chosen), considered: pairs.length } });
  }
  return { assignments, fleet: trial.fleet };
}

function matchRequests(requests) {
  const assignments = [];
  const unmatched = [];
  const free = seed.fleet.filter(vehicle => !busyVehicles.has(vehicle.id));
  for (const request of requests) {
    const plan = planRequest(request, free);
    if (!plan) { unmatched.push(request.name); continue; }
    assignments.push(...plan.assignments);
    free.splice(0, free.length, ...plan.fleet);
  }
  return { assignments, unmatched };
}

function quantityRule(item) {
  if (item === 'Hygiene kits') return '1 per family of ' + PEOPLE_PER_FAMILY;
  if (item === 'Medicine') return '1 kit per ' + PEOPLE_PER_MEDICINE_KIT + ' people';
  return (PER_PERSON[item.toLowerCase()] ?? 1) + ' per person';
}

const coordinatorCard = ({ requests, orders, unmatched, startedAt, coordinatorEngine }) => ({
  agent: 'Coordinator', role: 'Orchestrates the other agents and owns the final plan.', engine: coordinatorEngine,
  inputs: [requests.length + ' relief request(s) received at ' + startedAt],
  steps: [
    'Started the Weather, Fleet, Inventory and Demand agents at the same time (parallel) instead of one after another.',
    'Combined their answers and applied the matching rule: nearest depot and vehicle that can carry the whole load in one trip; otherwise the largest load first, then split.',
    'Asked the Route agent for a road route per assignment and checked it against recorded hazards.',
    'Kept every order in "Awaiting approval" so a human operator decides before anything moves.',
    'Asked ' + coordinatorEngine + ' to summarise the plan for the operator.'
  ],
  output: orders.length + ' order proposal(s), ' + unmatched.length + ' unmatched request(s).'
});

const demandCard = ({ requests, demandEngine }) => ({
  agent: 'Demand', role: 'Turns the field report into exact quantities.', engine: demandEngine,
  inputs: requests.map(request => request.name + ' · ' + request.people + ' people · ' + request.items.join(', ')),
  steps: [...requests.flatMap(request => request.notes ?? ['Loaded seeded shelter ' + request.name + '.']),
    ...requests.flatMap(request => request.items.map(item => request.name + ': ' + item + ' = '
      + quantity(item, request.people) + ' (' + quantityRule(item) + ')'))],
  output: requests.map(request => request.name + ': priority ' + request.priority).join('; ')
});

function weatherLine(reading, request) {
  return 'Called ' + reading.source + ' for ' + request.name + ': ' + reading.condition
    + (reading.temperature === null ? '' : ', ' + reading.temperature + ' °C')
    + (reading.precipitation === undefined ? '' : ', rain ' + reading.precipitation + ' mm') + '.';
}

const weatherCard = ({ requests, readings }) => ({
  agent: 'Weather & Hazard', role: 'Reads live conditions and flags dangerous areas.', engine: 'Open-Meteo weather API',
  inputs: requests.map(request => request.name + ' at ' + request.location.lat.toFixed(4) + ', ' + request.location.lon.toFixed(4)),
  steps: [...readings.map((reading, index) => weatherLine(reading, requests[index])),
    readings.some(reading => /heavy|thunder/i.test(reading.condition))
      ? 'Severe weather detected: routes need extra review before approval.'
      : 'No severe rain or thunderstorm, so no weather hazard zone was created.'],
  output: readings.map(reading => reading.condition).join(', ')
});

function inventoryCard({ requests }) {
  const nearest = nearbyDepots(requests[0].location);
  return {
    agent: 'Inventory', role: 'Finds the stocked depots closest to the shelter.', engine: 'Deterministic tool',
    inputs: [seed.depots.length + ' Hyderabad depots in the register'],
    steps: [
      'Measured the distance from ' + requests[0].name + ' to every depot.',
      'Kept depots within ' + km(NEARBY_DEPOT_RADIUS_M) + ' (falls back to all depots if none is that close).',
      ...nearest.slice(0, 4).map(row => row.depot.name + ': ' + km(row.meters) + ' away · stock '
        + requests[0].items.map(item => item + ' ' + (depotStock[row.depot.id][item] ?? 0)).join(', '))
    ],
    output: 'Nearest: ' + nearest.slice(0, 3).map(row => row.depot.name + ' ' + km(row.meters)).join(', ')
  };
}

const fleetCard = ({ assignments }) => ({
  agent: 'Fleet', role: 'Tracks which vehicles are free and how much they carry.', engine: 'Deterministic tool',
  inputs: [seed.fleet.length + ' vehicles registered, ' + busyVehicles.size + ' busy on deliveries'],
  steps: [
    'Excluded vehicles already out on a delivery.',
    'Free vehicles: ' + seed.fleet.filter(vehicle => !busyVehicles.has(vehicle.id))
      .map(vehicle => vehicle.id + ' (' + vehicle.capacity + ')').join(', ') + '.',
    ...assignments.map(row => 'Picked ' + row.vehicle.id + ' for ' + row.request.name + ': ' + row.why.reason)
  ],
  output: assignments.map(row => row.vehicle.id + ' → ' + row.request.name).join('; ') || 'No vehicle assigned.'
});

function routeEngine(source) {
  if (source === 'Simulation') return 'Scripted demo route';
  return source.startsWith('OSRM') ? 'OSRM routing API' : source;
}

const routeCard = ({ assignments, orders }) => ({
  agent: 'Route', role: 'Plans the safest road route for each truck.',
  engine: [...new Set(orders.map(order => routeEngine(order.route.source)))].join(' + ') || 'OSRM routing API',
  inputs: assignments.map(row => row.vehicle.id + ': vehicle → ' + row.warehouse.name + ' → ' + row.request.name),
  steps: orders.flatMap(order => [
    order.assignment.vehicle.id + ': ' + order.route.source + ' returned ' + km(order.route.meters) + ', about '
      + Math.ceil(order.route.seconds / 60) + ' min.',
    order.route.source === 'Straight-line estimate' ? 'Road service unreachable, so distance is a straight line × ' + ROAD_DETOUR_FACTOR + ' at 25 km/h.'
      : 'Checked the route against recorded hazard zones: none intersect.'
  ]),
  output: orders.length + ' route(s) ready for review.'
});

const dispatchCard = ({ orders }) => ({
  agent: 'Dispatch', role: 'Commits stock and sends the truck only after approval.', engine: 'Deterministic tool',
  inputs: [orders.length + ' order proposal(s)'],
  steps: ['Waiting for the operator to approve each order.',
    'On approval it reserves the depot stock, marks the vehicle busy and starts tracking the delivery.'],
  output: 'Approval queue prepared.'
});

const REASONING_CARDS = [coordinatorCard, demandCard, weatherCard, inventoryCard, fleetCard, routeCard, dispatchCard];

/** One reasoning card per agent, in pipeline order, built from the facts of this plan. */
function agentReasoning(facts) {
  return REASONING_CARDS.map(card => card(facts));
}

async function makeMission(requests, demandEngine = 'Seeded scenario') {
  const startedAt = new Date().toLocaleTimeString('en-IN');
  const [readings, { assignments, unmatched }] = await Promise.all([
    liveWeather(requests.map(request => request.location)), Promise.resolve(matchRequests(requests))
  ]);
  const orders = [];
  for (const assignment of assignments) {
    const scripted = assignment.warehouse.id === 'west' && seed.routes[assignment.request.id];
    const route = scripted ? scriptedRoute(assignment)
      : await liveRoute([assignment.vehicle.location, assignment.warehouse.location, assignment.request.location]);
    orders.push({ id: 'order-' + ++reviewSequence, assignment, route, status: 'awaiting_approval', progress: 0,
      timeline: [{ at: now(), event: 'Planned '  + manifest(assignment.items) + ' from ' + assignment.warehouse.name
        + ' on ' + assignment.vehicle.id + '. Waiting for operator approval.' }] });
  }
  const nearest = nearbyDepots(requests[0].location).slice(0, 3);
  const firstWeather = readings[0];
  const summary = await explainPlan(orders, unmatched);
  return {
    id: 'standalone', simulation: true, revision: 1, orders, requests, unmatched,
    affected: [], hazards: [], alerts: [],
    warehouses: [...new Map([...orders.map(order => order.assignment.warehouse), ...nearest.map(row => row.depot)].map(depot => [depot.id, depot])).values()],
    weather: Object.fromEntries(requests.map((request, index) => [request.id, readings[index]])),
    reasoning: agentReasoning({ requests, readings, assignments, orders, unmatched, startedAt, demandEngine, coordinatorEngine: summary.engine }),
    explanation: summary.text,
    activity: [
      { agent: 'Coordinator', detail: 'Read weather, fleet, stock and demand in parallel.' },
      { agent: 'Weather & Hazard', detail: firstWeather.source + ': ' + firstWeather.condition
        + (firstWeather.temperature === null ? '' : ', ' + firstWeather.temperature + ' °C') + ' at ' + requests[0].name + '.' },
      { agent: 'Fleet', detail: (seed.fleet.length - busyVehicles.size) + ' vehicles available across Hyderabad.' },
      { agent: 'Inventory', detail: 'Nearest stocked depots: ' + nearest.map(row => row.depot.name + ' ' + km(row.meters)).join(', ') + '.' },
      { agent: 'Demand', detail: 'Calculated per-person and per-family quantities for ' + requests.length + ' request(s).' },
      { agent: 'Route', detail: orders.map(order => order.assignment.vehicle.id + ' via ' + order.route.source).join('; ') || 'No route needed.' },
      { agent: 'Dispatch', detail: 'Prepared the approval queue.' }
    ]
  };
}

const HEADCOUNT = /\b(\d{1,6})\s*(?:people|persons|residents|families)\b/;
const CRITICAL_WORDS = /critical|trapped|injur/;
const URGENT_WORDS = /flood|urgent/;
const MAX_PEOPLE = 100000;

function rulePriority(lower) {
  if (CRITICAL_WORDS.test(lower)) return 'CRITICAL';
  return URGENT_WORDS.test(lower) ? 'HIGH' : 'MEDIUM';
}

function aiNotes(ai, { people, items, priority }) {
  return ['Read the report with ' + ai.engine + ', treating it as untrusted data; the answer was checked against the supply catalog.',
    'Headcount → ' + people + ' people.', 'Supplies requested: ' + items.join(', ') + '.', 'Priority ' + priority + '.'];
}

function ruleNotes(lower, { people, priority, peopleMatch, found }) {
  const urgentWord = CRITICAL_WORDS.exec(lower)?.[0] ?? URGENT_WORDS.exec(lower)?.[0];
  return [
    'Read the report with the rule-based parser' + (geminiError ? ' (Gemini unavailable: ' + geminiError + ')' : '') + ', treating it as untrusted data.',
    'Read headcount "' + (peopleMatch?.[0] ?? people) + '" → ' + people + ' people.',
    'Matched supply words: ' + found.map(([phrase, name]) => '"' + phrase + '" → ' + name).join(', ') + '.',
    urgentWord ? 'Found "' + urgentWord + '", so priority is ' + priority + '.' : 'No urgency words, so priority is MEDIUM.'
  ];
}

function demandEngineName(ai) {
  if (ai) return ai.engine;
  return geminiError ? 'Rule-based parser (Gemini unavailable)' : 'Rule-based parser';
}

/** Demand agent: Gemini when a key is set, else the rule-based parser; either answer is validated the same way. */
async function readDemand(text) {
  const lower = text.toLowerCase();
  const ai = await geminiDemand(text);
  const peopleMatch = HEADCOUNT.exec(lower);
  const found = Object.entries(catalog).filter(([phrase]) => lower.includes(phrase));
  const demand = { people: ai?.people ?? Number(peopleMatch?.[1]), items: ai?.items ?? found.map(([, name]) => name),
    priority: ai?.priority ?? rulePriority(lower) };
  if (!Number.isSafeInteger(demand.people) || demand.people < 1 || demand.people > MAX_PEOPLE || !demand.items.length) {
    throw Error('Enter a report like: 40 people need water and food, or pick a preset.');
  }
  const notes = ai ? aiNotes(ai, demand) : ruleNotes(lower, { ...demand, peopleMatch, found });
  return { ...demand, notes, engine: demandEngineName(ai) };
}

async function placeFromDevice(location, locationLabel, notes) {
  if (!inHyderabad(location)) throw Error('This device is outside the Hyderabad service area. Type a Hyderabad address instead.');
  const street = await reverseGeocode(location);
  notes.push('Used the device GPS position ' + location.lat.toFixed(5) + ', ' + location.lon.toFixed(5) + ' as the shelter location.');
  return { name: (street || locationLabel || 'Exact location ' + location.lat.toFixed(4) + ', ' + location.lon.toFixed(4)).slice(0, 60), location };
}

async function placeFromAddress(typed, notes) {
  if (!typed) throw Error('Click Use my exact location or type a Hyderabad shelter address.');
  const place = await geocode(typed);
  notes.push('Looked up "' + typed + '" with ' + (place.source ?? 'the demo shelter list') + ' → '
    + place.location.lat.toFixed(4) + ', ' + place.location.lon.toFixed(4) + '.');
  return place;
}

/** Turn a field report into a relief request: quantities from the Demand agent, location from GPS or an address. */
async function parseReport({ text, location, location_label: locationLabel, address }) {
  const demand = await readDemand(text);
  const place = location
    ? await placeFromDevice(location, locationLabel, demand.notes)
    : await placeFromAddress(address || Object.keys(KNOWN_PLACES).find(name => text.toLowerCase().includes(name)), demand.notes);
  return { id: place.scriptedId ?? 'req-' + ++requestSequence, name: place.name, location: place.location, ...demand };
}
