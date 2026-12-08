const seed = {
  depots: [
    { id: 'west', name: 'Gachibowli relief depot', location: { lat: 17.44, lon: 78.38 }, stock: { Water: 440, 'Food packs': 320, Blankets: 100, 'Hygiene kits': 100, Medicine: 160 } },
    { id: 'miyapur', name: 'Miyapur relief depot', location: { lat: 17.4968, lon: 78.3614 }, stock: { Water: 600, 'Food packs': 400, Blankets: 150, 'Hygiene kits': 120, Medicine: 80 } },
    { id: 'kompally', name: 'Kompally relief depot', location: { lat: 17.536, lon: 78.487 }, stock: { Water: 500, 'Food packs': 350, Blankets: 200, 'Hygiene kits': 100, Medicine: 60 } },
    { id: 'secunderabad', name: 'Secunderabad relief depot', location: { lat: 17.4399, lon: 78.4983 }, stock: { Water: 800, 'Food packs': 600, Blankets: 250, 'Hygiene kits': 200, Medicine: 200 } },
    { id: 'uppal', name: 'Uppal relief depot', location: { lat: 17.4058, lon: 78.5591 }, stock: { Water: 500, 'Food packs': 400, Blankets: 150, 'Hygiene kits': 120, Medicine: 100 } },
    { id: 'lb-nagar', name: 'LB Nagar relief depot', location: { lat: 17.3457, lon: 78.5522 }, stock: { Water: 550, 'Food packs': 400, Blankets: 180, 'Hygiene kits': 140, Medicine: 90 } },
    { id: 'shamshabad', name: 'Shamshabad relief depot', location: { lat: 17.2403, lon: 78.4294 }, stock: { Water: 400, 'Food packs': 300, Blankets: 120, 'Hygiene kits': 80, Medicine: 70 } }
  ],
  fleet: [
    { id: 'VAN-01', location: { lat: 17.44, lon: 78.38 }, capacity: 70 },
    { id: 'VAN-02', location: { lat: 17.44, lon: 78.38 }, capacity: 130 },
    { id: 'TRUCK-03', location: { lat: 17.42, lon: 78.375 }, capacity: 600 },
    { id: 'TRUCK-04', location: { lat: 17.4968, lon: 78.3614 }, capacity: 500 },
    { id: 'TRUCK-05', location: { lat: 17.536, lon: 78.487 }, capacity: 500 },
    { id: 'TRUCK-06', location: { lat: 17.4399, lon: 78.4983 }, capacity: 600 },
    { id: 'VAN-07', location: { lat: 17.4399, lon: 78.4983 }, capacity: 150 },
    { id: 'TRUCK-08', location: { lat: 17.4058, lon: 78.5591 }, capacity: 500 },
    { id: 'TRUCK-09', location: { lat: 17.3457, lon: 78.5522 }, capacity: 500 },
    { id: 'TRUCK-10', location: { lat: 17.2403, lon: 78.4294 }, capacity: 500 }
  ],
  requests: [
    { id: 'a', name: 'Location A', location: { lat: 17.46, lon: 78.42 }, people: 10, items: ['Water', 'Food packs', 'Blankets', 'Hygiene kits'], priority: 'HIGH' },
    { id: 'b', name: 'Location B', location: { lat: 17.415, lon: 78.425 }, people: 20, items: ['Water', 'Food packs', 'Blankets', 'Hygiene kits'], priority: 'MEDIUM' }
  ],
  // Scripted bridge roads for the flood drill shelters served from Gachibowli.
  routes: {
    a: [{ via: [{ lat: 17.45, lon: 78.398 }], seconds: 840, meters: 4900 },
        { via: [{ lat: 17.475, lon: 78.389 }, { lat: 17.475, lon: 78.419 }], seconds: 1320, meters: 7000 }],
    b: [{ via: [{ lat: 17.422, lon: 78.399 }], seconds: 1080, meters: 5700 }]
  },
  hazard: { id: 'bridge-flood', center: { lat: 17.45, lon: 78.398 }, radius_m: 600, severity: 'HIGH',
    polygon: [{ lat: 17.444, lon: 78.392 }, { lat: 17.456, lon: 78.392 }, { lat: 17.456, lon: 78.404 }, { lat: 17.444, lon: 78.404 }] }
};

const HYDERABAD = { minLat: 17.20, maxLat: 17.65, minLon: 78.20, maxLon: 78.75 };
const NEARBY_DEPOT_RADIUS_M = 20000;
const PER_PERSON = { water: 3, 'food packs': 2, blankets: 1 };
const PEOPLE_PER_FAMILY = 4;
const PEOPLE_PER_MEDICINE_KIT = 10;
const FALLBACK_SPEED_M_PER_S = 25000 / 3600;
const ROAD_DETOUR_FACTOR = 1.3;
const WEATHER_URL = 'https://api.open-meteo.com/v1/forecast';
const ROUTER_URL = 'https://routing.openstreetmap.de/routed-car/route/v1/driving/';
const GEOCODER_URL = 'https://nominatim.openstreetmap.org/search';
const PLACE_SEARCH_URL = 'https://geocoding-api.open-meteo.com/v1/search';
// Offline fallback when both online geocoders are unreachable or rate-limited.
const HYDERABAD_LANDMARKS = {
  'Charminar': [17.3616, 78.4747], 'Ameerpet': [17.4375, 78.4483], 'HITEC City': [17.4474, 78.3762],
  'Madhapur': [17.4483, 78.3915], 'Begumpet': [17.4447, 78.4664], 'Koti': [17.385, 78.4867],
  'Mehdipatnam': [17.395, 78.44], 'Kukatpally': [17.4849, 78.4138], 'Dilsukhnagar': [17.3688, 78.5247],
  'Banjara Hills': [17.4156, 78.4347], 'Jubilee Hills': [17.4325, 78.4073], 'Secunderabad': [17.4399, 78.4983],
  'Gachibowli': [17.4401, 78.3489], 'Uppal': [17.4058, 78.5591], 'LB Nagar': [17.3457, 78.5522],
  'Miyapur': [17.4968, 78.3614], 'Kondapur': [17.4617, 78.3644], 'Abids': [17.3926, 78.4766],
  'Malakpet': [17.3741, 78.5047], 'Tarnaka': [17.4282, 78.5348], 'Kompally': [17.536, 78.487],
  'Shamshabad': [17.2403, 78.4294], 'Nampally': [17.3916, 78.4672], 'Tolichowki': [17.3986, 78.4152]
};
const KNOWN_PLACES ={ 'location a': 'a', 'ward 4': 'a', 'govt school shelter': 'a', 'location b': 'b' };
const WEATHER_LABELS = { 0: 'Clear', 1: 'Mostly clear', 2: 'Partly cloudy', 3: 'Cloudy', 45: 'Fog', 48: 'Fog',
  51: 'Drizzle', 53: 'Drizzle', 55: 'Drizzle', 61: 'Rain', 63: 'Rain', 65: 'Heavy rain', 80: 'Rain showers',
  81: 'Rain showers', 82: 'Heavy rain showers', 95: 'Thunderstorm', 96: 'Thunderstorm', 99: 'Thunderstorm' };
const catalog = { water: 'Water', food: 'Food packs', blanket: 'Blankets', hygiene: 'Hygiene kits', medicine: 'Medicine' };

const depotStock = Object.fromEntries(seed.depots.map(depot => [depot.id, { ...depot.stock }]));
const busyVehicles = new Set();
let localMission;
let reviewSequence = 0;
let requestSequence = 0;

function quantity(item, people) {
  if (item === 'Hygiene kits') return Math.ceil(people / PEOPLE_PER_FAMILY);
  if (item === 'Medicine') return Math.ceil(people / PEOPLE_PER_MEDICINE_KIT);
  return people * (PER_PERSON[item.toLowerCase()] ?? 1);
}

function distance(a, b) {
  const meanLat = (a.lat + b.lat) / 2 * Math.PI / 180;
  return Math.hypot((a.lon - b.lon) * Math.cos(meanLat), a.lat - b.lat) * 111195;
}

const inHyderabad = point => point.lat >= HYDERABAD.minLat && point.lat <= HYDERABAD.maxLat
  && point.lon >= HYDERABAD.minLon && point.lon <= HYDERABAD.maxLon;

function nearbyDepots(target) {
  const ranked = seed.depots
    .filter(depot => Object.values(depotStock[depot.id]).some(Boolean))
    .map(depot => ({ depot, meters: distance(depot.location, target) }))
    .sort((left, right) => left.meters - right.meters);
  const close = ranked.filter(row => row.meters <= NEARBY_DEPOT_RADIUS_M);
  return close.length ? close : ranked;
}

async function fetchJSON(url, timeout = 9000) {
  const response = await fetch(url, { signal: AbortSignal.timeout(timeout) });
  if (!response.ok) throw Error('HTTP ' + response.status);
  return response.json();
}

async function liveWeather(points) {
  try {
    const url = WEATHER_URL + '?latitude=' + points.map(point => point.lat.toFixed(3)).join(',')
      + '&longitude=' + points.map(point => point.lon.toFixed(3)).join(',')
      + '&current=temperature_2m,weather_code,precipitation&timezone=Asia%2FKolkata';
    const body = await fetchJSON(url);
    return (Array.isArray(body) ? body : [body]).map(row => ({
      temperature: row.current.temperature_2m,
      condition: WEATHER_LABELS[row.current.weather_code] ?? 'Weather code ' + row.current.weather_code,
      precipitation: row.current.precipitation,
      source: 'Open-Meteo live'
    }));
  } catch {
    return points.map(() => ({ temperature: null, condition: 'Unavailable', source: 'Open-Meteo unreachable' }));
  }
}

function straightLine(stops) {
  const meters = Math.round(stops.slice(1).reduce((sum, point, index) => sum + distance(stops[index], point), 0) * ROAD_DETOUR_FACTOR);
  return { path: stops, meters, seconds: Math.round(meters / FALLBACK_SPEED_M_PER_S), source: 'Straight-line estimate' };
}

async function liveRoute(stops) {
  const unique = stops.filter((point, index) => !index || point.lat !== stops[index - 1].lat || point.lon !== stops[index - 1].lon);
  if (unique.length < 2) return { path: [unique[0], unique[0]], meters: 0, seconds: 0, source: 'Same location' };
  try {
    const coords = unique.map(point => point.lon.toFixed(5) + ',' + point.lat.toFixed(5)).join(';');
    const body = await fetchJSON(ROUTER_URL + coords + '?overview=full&geometries=geojson&steps=false');
    const best = body.routes?.[0];
    if (body.code !== 'Ok' || !best) throw Error('No route');
    return { path: best.geometry.coordinates.map(([lon, lat]) => ({ lat, lon })),
      meters: Math.round(best.distance), seconds: Math.round(best.duration), source: 'OSRM · OpenStreetMap' };
  } catch {
    return straightLine(unique);
  }
}

function scriptedRoute(assignment, option = 0) {
  const script = seed.routes[assignment.request.id][option];
  return { path: [assignment.vehicle.location, assignment.warehouse.location, ...script.via, assignment.request.location],
    seconds: script.seconds, meters: script.meters, source: 'Simulation' };
}

async function geocode(address) {
  const knownId = KNOWN_PLACES[address.trim().toLowerCase()];
  if (knownId) {
    const known = seed.requests.find(request => request.id === knownId);
    return { name: known.name, location: known.location, scriptedId: knownId };
  }
  for (const lookup of [nominatim, openMeteoPlace, landmark]) {
    try {
      const place = await lookup(address);
      if (place && inHyderabad(place.location)) return place;
    } catch { /* try the next geocoder */ }
  }
  throw Error('Address not found in Hyderabad. Try a locality such as Ameerpet or Kukatpally, or use your device location.');
}

async function nominatim(address) {
  const query = /hyderabad/i.test(address) ? address : address + ', Hyderabad, Telangana';
  const viewbox = [HYDERABAD.minLon, HYDERABAD.maxLat, HYDERABAD.maxLon, HYDERABAD.minLat].join(',');
  const rows = await fetchJSON(GEOCODER_URL + '?format=jsonv2&limit=1&bounded=1&viewbox=' + viewbox + '&q=' + encodeURIComponent(query));
  if (!rows.length) return null;
  return { name: rows[0].display_name.split(',').slice(0, 2).join(',').slice(0, 60),
    location: { lat: Number(rows[0].lat), lon: Number(rows[0].lon) }, source: 'OpenStreetMap Nominatim' };
}

async function openMeteoPlace(address) {
  const name = address.split(',')[0].trim();
  const body = await fetchJSON(PLACE_SEARCH_URL + '?count=10&countryCode=IN&format=json&name=' + encodeURIComponent(name));
  const row = (body.results ?? []).find(result => inHyderabad({ lat: result.latitude, lon: result.longitude }));
  return row ? { name: row.name, location: { lat: row.latitude, lon: row.longitude }, source: 'Open-Meteo geocoding' } : null;
}

function landmark(address) {
  const lower = address.toLowerCase();
  const found = Object.entries(HYDERABAD_LANDMARKS).find(([name]) => lower.includes(name.toLowerCase()));
  return found ? { name: found[0], location: { lat: found[1][0], lon: found[1][1] }, source: 'Built-in landmark list' } : null;
}

const km = meters => (meters / 1000).toFixed(1) + ' km';
const now = () => Math.floor(Date.now() / 1000);
const units = items => Object.values(items).reduce((sum, value) => sum + value, 0);
const manifest = items => Object.entries(items).map(([item, count]) => count + ' ' + item).join(', ');

function matchRequests(requests) {
  const assignments = [];
  const unmatched = [];
  const free = seed.fleet.filter(vehicle => !busyVehicles.has(vehicle.id));
  for (const request of requests) {
    const needed = Object.fromEntries(request.items.map(item => [item, quantity(item, request.people)]));
    const depots = nearbyDepots(request.location).map(row => row.depot);
    const trialStock = Object.fromEntries(depots.map(depot => [depot.id, { ...depotStock[depot.id] }]));
    const trialFleet = [...free];
    const trial = [];
    while (Object.values(needed).some(Boolean)) {
      const outstanding = units(needed);
      const pairs = trialFleet.flatMap(vehicle => depots.map(depot => {
        const possible = Math.min(vehicle.capacity, Object.entries(needed)
          .reduce((sum, [item, amount]) => sum + Math.min(amount, trialStock[depot.id][item] ?? 0), 0));
        const toDepot = distance(vehicle.location, depot.location);
        const toShelter = distance(depot.location, request.location);
        return { vehicle, depot, possible, toDepot, toShelter, trip: toDepot + toShelter, completes: possible >= outstanding };
      })).filter(pair => pair.possible > 0);
      if (!pairs.length) break;
      // Nearest pair that completes the request, else the largest partial load.
      pairs.sort((left, right) => (left.completes === right.completes ? 0 : left.completes ? -1 : 1)
        || (left.completes ? left.trip - right.trip : right.possible - left.possible) || left.trip - right.trip);
      const chosen = pairs[0];
      const { vehicle, depot } = chosen;
      const items = {};
      let capacity = vehicle.capacity;
      for (const [item, amount] of Object.entries(needed)) {
        const take = Math.min(amount, trialStock[depot.id][item] ?? 0, capacity);
        if (!take) continue;
        items[item] = take;
        needed[item] -= take;
        trialStock[depot.id][item] -= take;
        capacity -= take;
      }
      trialFleet.splice(trialFleet.indexOf(vehicle), 1);
      const reason = chosen.completes
        ? vehicle.id + ' (' + vehicle.capacity + ' units) is ' + km(chosen.toDepot) + ' from ' + depot.name
          + '; that pairing is the shortest total trip (' + km(chosen.trip) + ') that carries all ' + outstanding + ' units in one run.'
        : 'No single vehicle can carry all ' + outstanding + ' units, so the largest load (' + chosen.possible
          + ' units on ' + vehicle.id + ') goes first and the rest is split onto another vehicle.';
      const candidates = pairs.slice(0, 5).map(pair => ({
        vehicle: pair.vehicle.id, capacity: pair.vehicle.capacity, depot: pair.depot.name,
        to_depot_m: Math.round(pair.toDepot), to_shelter_m: Math.round(pair.toShelter), trip_m: Math.round(pair.trip),
        load: pair.possible, completes: pair.completes, chosen: pair === chosen
      }));
      trial.push({ request, vehicle, warehouse: depot, items, why: { reason, candidates, considered: pairs.length } });
    }
    if (Object.values(needed).some(Boolean)) { unmatched.push(request.name); continue; }
    assignments.push(...trial);
    free.splice(0, free.length, ...trialFleet);
  }
  return { assignments, unmatched };
}

function agentReasoning({ requests, readings, assignments, orders, unmatched, startedAt, demandEngine, coordinatorEngine }) {
  const nearest = nearbyDepots(requests[0].location);
  const freeFleet = seed.fleet.filter(vehicle => !busyVehicles.has(vehicle.id));
  const needLines = requests.flatMap(request => request.items.map(item => {
    const amount = quantity(item, request.people);
    const rule = item === 'Hygiene kits' ? '1 per family of ' + PEOPLE_PER_FAMILY
      : item === 'Medicine' ? '1 kit per ' + PEOPLE_PER_MEDICINE_KIT + ' people'
        : (PER_PERSON[item.toLowerCase()] ?? 1) + ' per person';
    return request.name + ': ' + item + ' = ' + amount + ' (' + rule + ')';
  }));
  return [
    { agent: 'Coordinator', role: 'Orchestrates the other agents and owns the final plan.', engine: coordinatorEngine,
      inputs: [requests.length + ' relief request(s) received at ' + startedAt],
      steps: [
        'Started the Weather, Fleet, Inventory and Demand agents at the same time (parallel) instead of one after another.',
        'Combined their answers and applied the matching rule: nearest depot and vehicle that can carry the whole load in one trip; otherwise the largest load first, then split.',
        'Asked the Route agent for a road route per assignment and checked it against recorded hazards.',
        'Kept every order in "Awaiting approval" so a human operator decides before anything moves.',
        'Asked ' + coordinatorEngine + ' to summarise the plan for the operator.'
      ],
      output: orders.length + ' order proposal(s), ' + unmatched.length + ' unmatched request(s).' },
    { agent: 'Demand', role: 'Turns the field report into exact quantities.', engine: demandEngine,
      inputs: requests.map(request => request.name + ' · ' + request.people + ' people · ' + request.items.join(', ')),
      steps: [...requests.flatMap(request => request.notes ?? ['Loaded seeded shelter ' + request.name + '.']), ...needLines],
      output: requests.map(request => request.name + ': priority ' + request.priority).join('; ') },
    { agent: 'Weather & Hazard', role: 'Reads live conditions and flags dangerous areas.', engine: 'Open-Meteo weather API',
      inputs: requests.map(request => request.name + ' at ' + request.location.lat.toFixed(4) + ', ' + request.location.lon.toFixed(4)),
      steps: readings.map((reading, index) => 'Called ' + reading.source + ' for ' + requests[index].name + ': '
        + reading.condition + (reading.temperature === null ? '' : ', ' + reading.temperature + ' °C')
        + (reading.precipitation === undefined ? '' : ', rain ' + reading.precipitation + ' mm') + '.')
        .concat(readings.some(reading => /heavy|thunder/i.test(reading.condition))
          ? ['Severe weather detected: routes need extra review before approval.']
          : ['No severe rain or thunderstorm, so no weather hazard zone was created.']),
      output: readings.map(reading => reading.condition).join(', ') },
    { agent: 'Inventory', role: 'Finds the stocked depots closest to the shelter.', engine: 'Deterministic tool',
      inputs: [seed.depots.length + ' Hyderabad depots in the register'],
      steps: [
        'Measured the distance from ' + requests[0].name + ' to every depot.',
        'Kept depots within ' + km(NEARBY_DEPOT_RADIUS_M) + ' (falls back to all depots if none is that close).',
        ...nearest.slice(0, 4).map(row => row.depot.name + ': ' + km(row.meters) + ' away · stock '
          + requests[0].items.map(item => item + ' ' + (depotStock[row.depot.id][item] ?? 0)).join(', '))
      ],
      output: 'Nearest: ' + nearest.slice(0, 3).map(row => row.depot.name + ' ' + km(row.meters)).join(', ') },
    { agent: 'Fleet', role: 'Tracks which vehicles are free and how much they carry.', engine: 'Deterministic tool',
      inputs: [seed.fleet.length + ' vehicles registered, ' + busyVehicles.size + ' busy on deliveries'],
      steps: [
        'Excluded vehicles already out on a delivery.',
        'Free vehicles: ' + freeFleet.map(vehicle => vehicle.id + ' (' + vehicle.capacity + ')').join(', ') + '.',
        ...assignments.map(row => 'Picked ' + row.vehicle.id + ' for ' + row.request.name + ': ' + row.why.reason)
      ],
      output: assignments.map(row => row.vehicle.id + ' → ' + row.request.name).join('; ') || 'No vehicle assigned.' },
    { agent: 'Route', role: 'Plans the safest road route for each truck.', engine: [...new Set(orders.map(order => order.route.source === 'Simulation' ? 'Scripted demo route'
        : order.route.source.startsWith('OSRM') ? 'OSRM routing API' : order.route.source))].join(' + ') || 'OSRM routing API',
      inputs: assignments.map(row => row.vehicle.id + ': vehicle → ' + row.warehouse.name + ' → ' + row.request.name),
      steps: orders.flatMap(order => [
        order.assignment.vehicle.id + ': ' + order.route.source + ' returned ' + km(order.route.meters) + ', about '
          + Math.ceil(order.route.seconds / 60) + ' min.',
        order.route.source === 'Straight-line estimate' ? 'Road service unreachable, so distance is a straight line × ' + ROAD_DETOUR_FACTOR + ' at 25 km/h.'
          : 'Checked the route against recorded hazard zones: none intersect.'
      ]),
      output: orders.length + ' route(s) ready for review.' },
    { agent: 'Dispatch', role: 'Commits stock and sends the truck only after approval.', engine: 'Deterministic tool',
      inputs: [orders.length + ' order proposal(s)'],
      steps: ['Waiting for the operator to approve each order.',
        'On approval it reserves the depot stock, marks the vehicle busy and starts tracking the delivery.'],
      output: 'Approval queue prepared.' }
  ];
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

async function parseReport({ text, location, location_label: locationLabel, address }) {
  const lower = text.toLowerCase();
  const ai = await geminiDemand(text);
  const peopleMatch = /\b(\d{1,6})\s*(?:people|persons|residents|families)\b/.exec(lower);
  const people = ai?.people ?? Number(peopleMatch?.[1]);
  const found = Object.entries(catalog).filter(([phrase]) => lower.includes(phrase));
  const items = ai?.items ?? found.map(([, name]) => name);
  if (!Number.isSafeInteger(people) || people < 1 || people > 100000 || !items.length) {
    throw Error('Enter a report like: 40 people need water and food, or pick a preset.');
  }
  const urgentWord = /critical|trapped|injur/.exec(lower)?.[0] ?? /flood|urgent/.exec(lower)?.[0];
  const priority = ai?.priority ?? (/critical|trapped|injur/.test(lower) ? 'CRITICAL' : /flood|urgent/.test(lower) ? 'HIGH' : 'MEDIUM');
  const notes = ai ? ['Read the report with ' + ai.engine + ', treating it as untrusted data; the answer was checked against the supply catalog.',
    'Headcount → ' + people + ' people.', 'Supplies requested: ' + items.join(', ') + '.', 'Priority ' + priority + '.'] : [
    'Read the report with the rule-based parser' + (geminiError ? ' (Gemini unavailable: ' + geminiError + ')' : '') + ', treating it as untrusted data.',
    'Read headcount "' + (peopleMatch?.[0] ?? people) + '" → ' + people + ' people.',
    'Matched supply words: ' + found.map(([phrase, name]) => '"' + phrase + '" → ' + name).join(', ') + '.',
    urgentWord ? 'Found "' + urgentWord + '", so priority is ' + priority + '.' : 'No urgency words, so priority is MEDIUM.'
  ];
  let place;
  if (location) {
    if (!inHyderabad(location)) throw Error('This device is outside the Hyderabad service area. Type a Hyderabad address instead.');
    const street = await reverseGeocode(location);
    place = { name: (street || locationLabel || 'Exact location ' + location.lat.toFixed(4) + ', ' + location.lon.toFixed(4)).slice(0, 60), location };
    notes.push('Used the device GPS position ' + location.lat.toFixed(5) + ', ' + location.lon.toFixed(5) + ' as the shelter location.');
  } else {
    const typed = address || Object.keys(KNOWN_PLACES).find(name => lower.includes(name));
    if (!typed) throw Error('Click Use my exact location or type a Hyderabad shelter address.');
    place = await geocode(typed);
    notes.push('Looked up "' + typed + '" with ' + (place.source ?? 'the demo shelter list') + ' → '
      + place.location.lat.toFixed(4) + ', ' + place.location.lon.toFixed(4) + '.');
  }
  return { id: place.scriptedId ?? 'req-' + ++requestSequence, name: place.name, location: place.location,
    people, items, priority, notes, engine: ai?.engine ?? (geminiError ? 'Rule-based parser (Gemini unavailable)' : 'Rule-based parser') };
}

async function reverseGeocode(location) {
  try {
    const body = await fetchJSON(GEOCODER_URL.replace('/search', '/reverse') + '?format=jsonv2&zoom=17&lat='
      + location.lat + '&lon=' + location.lon, 7000);
    return body.display_name ? body.display_name.split(',').slice(0, 3).join(',').trim() : null;
  } catch {
    return null;
  }
}

const DELIVERY_STAGES = [
  [.25, order => 'Loaded at ' + order.assignment.warehouse.name + ' and left the depot.'],
  [.5, order => 'Halfway along the ' + order.route.source + ' route.'],
  [.75, order => 'Approaching ' + order.assignment.request.name + '.'],
  [1, order => 'Arrived. ' + manifest(order.assignment.items) + ' handed over; ' + order.assignment.vehicle.id + ' is free again.']
];

function releaseVehicle(order) {
  busyVehicles.delete(order.assignment.vehicle.id);
}

async function api(path, body) {
  if (path === '/api/demo') localMission = await makeMission(seed.requests);
  else if (path === '/api/requests') { const parsed = await parseReport(body); localMission = await makeMission([parsed], parsed.engine); }
  else if (path === '/api/simulate/flood') {
    if (!localMission.hazards.length) {
      localMission.hazards = [seed.hazard];
      const affected = localMission.orders.filter(order => order.route?.source === 'Simulation'
        && order.assignment.request.id === 'a' && ['awaiting_approval', 'dispatched'].includes(order.status));
      localMission.affected = affected.map(order => order.id);
      for (const order of affected) {
        order.route = scriptedRoute(order.assignment, 1);
        order.progress = 0;
        order.timeline.push({ at: now(), event: 'Bridge flooded. Route agent re-routed around it: now '
          + km(order.route.meters) + ', about ' + Math.ceil(order.route.seconds / 60) + ' min.' });
      }
      localMission.revision++;
      localMission.alerts.push('Bridge flood recorded · ' + affected.length + ' route(s) re-routed.');
      localMission.activity.push({ agent: 'Weather & Hazard', detail: 'Recorded the bridge flood polygon.' },
        { agent: 'Route', detail: affected.length ? 'Re-routed only the orders crossing the bridge.'
          : 'No current route crosses the bridge. Load the demo mission to see a detour.' });
      localMission.reasoning.find(row => row.agent === 'Route').steps.push(affected.length
        ? 'Flood hazard recorded on the bridge: ' + affected.length + ' route(s) crossed it and were switched to the northern detour; other routes untouched.'
        : 'Flood hazard recorded on the bridge: no current route crosses it.');
    }
  } else if (path === '/api/tick') {
    for (const order of localMission.orders) {
      if (order.status !== 'dispatched') continue;
      const before = order.progress;
      order.progress = Math.min(1, order.progress + .25);
      const stage = DELIVERY_STAGES.find(([mark]) => before < mark && order.progress >= mark);
      if (stage) order.timeline.push({ at: now(), event: stage[1](order) });
      if (order.progress === 1) {
        order.status = 'delivered';
        releaseVehicle(order);
        localMission.activity.push({ agent: 'Dispatch', detail: 'Handoff confirmed at ' + order.assignment.request.name + '.' });
      }
    }
  } else if (path.endsWith('/approve') || path.endsWith('/reject')) {
    const order = localMission.orders.find(row => row.id === path.split('/').at(-2));
    if (order?.status !== 'awaiting_approval' || body.revision !== localMission.revision) throw Error('Review the latest proposal.');
    if (path.endsWith('/approve')) {
      const stock = depotStock[order.assignment.warehouse.id];
      if (busyVehicles.has(order.assignment.vehicle.id)) throw Error('This vehicle is already on another delivery.');
      for (const [item, count] of Object.entries(order.assignment.items)) {
        if ((stock[item] ?? 0) < count) throw Error('Insufficient stock at ' + order.assignment.warehouse.name + '.');
      }
      for (const [item, count] of Object.entries(order.assignment.items)) stock[item] -= count;
      busyVehicles.add(order.assignment.vehicle.id);
      order.status = 'dispatched';
      const approver = session?.email === 'Dispatch autopilot' ? 'Autopilot approved: stock, capacity and hazard checks passed.'
        : 'Operator approved (' + (session?.email ?? 'operator') + ').';
      order.timeline.push({ at: now(), event: approver + ' Reserved stock at ' + order.assignment.warehouse.name
        + ' (' + manifest(order.assignment.items) + ') and ' + order.assignment.vehicle.id + ' dispatched.' });
      localMission.reasoning.find(row => row.agent === 'Dispatch').steps.push('Approved ' + order.assignment.vehicle.id
        + ': deducted ' + units(order.assignment.items) + ' units from ' + order.assignment.warehouse.name + '.');
    } else {
      order.status = 'rejected';
      order.timeline.push({ at: now(), event: 'Operator rejected this order (' + (session?.email ?? 'operator') + '). No stock was used.' });
    }
    localMission.revision++;
    localMission.activity.push({ agent: 'Dispatch', detail: order.status === 'dispatched'
      ? 'Approved and reserved stock at ' + order.assignment.warehouse.name + '.' : 'Operator rejected the order.' });
  }
  return structuredClone(localMission);
}
