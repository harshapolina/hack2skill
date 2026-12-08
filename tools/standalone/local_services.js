'use strict';
// Standalone part 2: live public services (Open-Meteo weather, OSRM roads, Nominatim / Open-Meteo geocoding),
// each with an offline fallback so the page keeps working when a service is unreachable.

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


async function reverseGeocode(location) {
  try {
    const body = await fetchJSON(GEOCODER_URL.replace('/search', '/reverse') + '?format=jsonv2&zoom=17&lat='
      + location.lat + '&lon=' + location.lon, 7000);
    return body.display_name ? body.display_name.split(',').slice(0, 3).join(',').trim() : null;
  } catch {
    return null;
  }
}
