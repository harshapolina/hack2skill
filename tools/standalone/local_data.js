'use strict';
// Standalone part 1: the seeded Hyderabad register (depots, fleet, demo shelters), planning constants and shared state.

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

const km = meters => (meters / 1000).toFixed(1) + ' km';
const now = () => Math.floor(Date.now() / 1000);
const units = items => Object.values(items).reduce((sum, value) => sum + value, 0);
const manifest = items => Object.entries(items).map(([item, count]) => count + ' ' + item).join(', ');
