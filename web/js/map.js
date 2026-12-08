'use strict';
// Operations map: an offline route diagram, or Google Maps overlays when a browser key is configured.

// ---------- Map ----------

const vehiclePoint = order => {
  if (!simulated()) {
    const vehicle = fieldData?.vehicles.find(row => row.id === order.assignment.vehicle.id);
    return vehicle?.location ?? order.assignment.vehicle.location;
  }
  const path = order.route?.path;
  if (!path?.length) return order.assignment.vehicle.location;
  const index = order.progress * (path.length - 1);
  const first = path[Math.floor(index)], second = path[Math.ceil(index)];
  const fraction = index % 1;
  return { lat: first.lat + fraction * (second.lat - first.lat), lon: first.lon + fraction * (second.lon - first.lon) };
};

const METRES_PER_DEGREE = 111195;
const LABEL_MAX = 28;

/** Size the canvas for the device pixel ratio and return its context and CSS size. */
function setupCanvas() {
  const canvas = $('map'), ctx = canvas.getContext('2d');
  const ratio = window.devicePixelRatio || 1;
  const width = canvas.clientWidth || 900, height = Math.round(width * .52);
  if (canvas.width !== Math.round(width * ratio)) { canvas.width = Math.round(width * ratio); canvas.height = Math.round(height * ratio); }
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  return { ctx, width, height };
}

function paintBackground({ ctx, width, height }) {
  ctx.clearRect(0, 0, width, height);
  const glow = ctx.createRadialGradient(width * .5, height * .45, 10, width * .5, height * .5, width * .7);
  glow.addColorStop(0, '#10263a'); glow.addColorStop(1, '#08131f');
  ctx.fillStyle = glow; ctx.fillRect(0, 0, width, height);
  ctx.strokeStyle = 'rgba(148,184,214,.07)'; ctx.lineWidth = 1;
  for (let x = 0; x < width; x += 40) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, height); ctx.stroke(); }
  for (let y = 0; y < height; y += 40) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(width, y); ctx.stroke(); }
}

/** Collect what the diagram shows: depots, shelters, vehicles, routes and hazards. */
function diagramData(orders, requests) {
  const warehouses = (simulated() ? mission?.warehouses : fieldData?.warehouses ?? mission?.warehouses) ?? [];
  const vehicles = simulated() ? [] : fieldData?.vehicles ?? [];
  const hazards = mission?.hazards ?? [];
  const points = [
    ...warehouses.map(row => row.location), ...requests.map(row => row.location), ...vehicles.map(row => row.location),
    ...orders.flatMap(row => row.route?.path ?? []), ...hazards.flatMap(row => row.polygon ?? [row.center])
  ];
  return { warehouses, vehicles, hazards, points };
}

/** Fit every point into the canvas and return a lat/lon → pixel function plus the scale. */
function projection(points, width, height) {
  const lons = points.map(row => row.lon), lats = points.map(row => row.lat);
  const minX = Math.min(...lons), maxX = Math.max(...lons), minY = Math.min(...lats), maxY = Math.max(...lats);
  const scale = Math.min((width - 180) / Math.max(maxX - minX, .001), (height - 120) / Math.max(maxY - minY, .001));
  const pixel = point => [width / 2 + (point.lon - (minX + maxX) / 2) * scale, height / 2 - (point.lat - (minY + maxY) / 2) * scale];
  return { pixel, scale };
}

function tracePath(ctx, pixel, path) {
  ctx.beginPath();
  path.forEach((point, i) => i ? ctx.lineTo(...pixel(point)) : ctx.moveTo(...pixel(point)));
}

function drawHazards(ctx, { pixel, scale }, hazards) {
  for (const hazard of hazards) {
    if (hazard.polygon) { tracePath(ctx, pixel, hazard.polygon); ctx.closePath(); }
    else { ctx.beginPath(); ctx.arc(...pixel(hazard.center), hazard.radius_m / METRES_PER_DEGREE * scale, 0, Math.PI * 2); }
    ctx.fillStyle = 'rgba(248,113,113,.16)'; ctx.strokeStyle = '#f87171'; ctx.lineWidth = 2; ctx.setLineDash([6, 4]);
    ctx.shadowColor = '#f87171'; ctx.shadowBlur = 14; ctx.fill(); ctx.stroke(); ctx.setLineDash([]); ctx.shadowBlur = 0;
  }
}

/** Draw routes: dashed amber when re-planned around a hazard, green when delivered, teal otherwise. */
function drawRoutes(ctx, pixel, orders) {
  for (const order of orders.filter(row => row.route && row.status !== 'rejected')) {
    const changed = mission.affected.includes(order.id);
    const color = changed ? '#fbbf24' : order.status === 'delivered' ? '#4ade80' : '#2dd4bf';
    tracePath(ctx, pixel, order.route.path);
    ctx.strokeStyle = color + '33'; ctx.lineWidth = 12; ctx.lineJoin = 'round'; ctx.lineCap = 'round'; ctx.setLineDash([]); ctx.stroke();
    tracePath(ctx, pixel, order.route.path);
    ctx.strokeStyle = color; ctx.shadowColor = color; ctx.shadowBlur = 12;
    ctx.setLineDash(changed ? [12, 8] : []); ctx.lineWidth = 4; ctx.stroke(); ctx.shadowBlur = 0;
  }
  ctx.setLineDash([]);
}

function markerShape(ctx, [x, y], shape) {
  ctx.beginPath();
  if (shape === 'square') ctx.rect(x - 8, y - 8, 16, 16);
  else if (shape === 'diamond') { ctx.moveTo(x, y - 10); ctx.lineTo(x + 10, y); ctx.lineTo(x, y + 10); ctx.lineTo(x - 10, y); ctx.closePath(); }
  else ctx.arc(x, y, 9, 0, Math.PI * 2);
}

function markerLabel(ctx, [x, y], text) {
  ctx.font = '600 13px Segoe UI, system-ui'; ctx.textAlign = 'center';
  const label = text.length > LABEL_MAX ? text.slice(0, LABEL_MAX - 1) + '…' : text;
  const w = ctx.measureText(label).width + 12;
  ctx.fillStyle = 'rgba(10,24,38,.88)'; ctx.strokeStyle = 'rgba(148,184,214,.3)'; ctx.lineWidth = 1;
  ctx.beginPath();
  if (ctx.roundRect) ctx.roundRect(x - w / 2, y - 36, w, 20, 6); else ctx.rect(x - w / 2, y - 36, w, 20);
  ctx.fill(); ctx.stroke();
  ctx.fillStyle = '#e2ecf5'; ctx.fillText(label, x, y - 21);
}

/** Draw one labelled marker: square for depots, circle for shelters, diamond for vehicles. */
function mark(ctx, xy, { text, shape, color }) {
  ctx.beginPath(); ctx.arc(xy[0], xy[1], 17, 0, Math.PI * 2); ctx.fillStyle = color + '2e'; ctx.fill();
  ctx.fillStyle = color; ctx.strokeStyle = '#0a1826'; ctx.lineWidth = 3; ctx.shadowColor = color; ctx.shadowBlur = 16;
  markerShape(ctx, xy, shape);
  ctx.fill(); ctx.shadowBlur = 0; ctx.stroke();
  markerLabel(ctx, xy, text);
}

function drawDiagram(orders, requests) {
  const canvas = setupCanvas();
  const { ctx, width, height } = canvas;
  const { warehouses, vehicles, hazards, points } = diagramData(orders, requests);
  paintBackground(canvas);
  if (!points.length) {
    ctx.fillStyle = '#8fa7bc'; ctx.font = '600 17px Segoe UI, system-ui'; ctx.textAlign = 'center';
    ctx.fillText('Plan a request to see depots, shelters and routes', width / 2, height / 2);
    return;
  }
  const projected = projection(points, width, height);
  const at = point => projected.pixel(point);
  drawHazards(ctx, projected, hazards);
  drawRoutes(ctx, projected.pixel, orders);
  warehouses.forEach(row => mark(ctx, at(row.location), { text: row.name, shape: 'square', color: '#60a5fa' }));
  requests.forEach(row => mark(ctx, at(row.location), { text: row.name, shape: 'circle', color: '#2dd4bf' }));
  const moving = simulated()
    ? orders.filter(row => row.status === 'dispatched').map(row => [vehiclePoint(row), row.assignment.vehicle.id])
    : vehicles.map(row => [row.location, row.id]);
  moving.forEach(([point, id]) => mark(ctx, at(point), { text: id, shape: 'diamond', color: '#fbbf24' }));
}

function drawGoogle(orders, requests) {
  layers.forEach(layer => {
    if (layer instanceof google.maps.marker.AdvancedMarkerElement) layer.map = null;
    else layer.setMap(null);
  });
  layers = [];
  const gps = point => ({ lat: point.lat, lng: point.lon });
  const bounds = new google.maps.LatLngBounds();
  const marker = (position, label) => {
    bounds.extend(gps(position));
    layers.push(new google.maps.marker.AdvancedMarkerElement({ map, position: gps(position), title: label }));
  };
  ((simulated() ? mission?.warehouses : fieldData?.warehouses ?? mission?.warehouses) ?? []).forEach(row => marker(row.location, row.name));
  if (!simulated()) (fieldData?.vehicles ?? []).forEach(row => marker(row.location, row.id + ' · GPS'));
  requests.forEach(row => marker(row.location, row.name));
  orders.filter(row => row.route && row.status !== 'rejected').forEach(row => {
    const path = row.route.path.map(gps);
    path.forEach(point => bounds.extend(point));
    const changed = mission.affected.includes(row.id);
    const dash = { icon: { path: 'M 0,-1 0,1', strokeOpacity: 1, strokeColor: '#d97706', scale: 3 }, repeat: '14px' };
    layers.push(new google.maps.Polyline({ map, path, strokeColor: '#0f766e', strokeWeight: 5, strokeOpacity: changed ? 0 : 1, icons: changed ? [dash] : [] }));
    if (simulated() && row.status === 'dispatched') marker(vehiclePoint(row), row.assignment.vehicle.id);
  });
  for (const hazard of mission?.hazards ?? []) {
    bounds.extend(gps(hazard.center));
    layers.push(hazard.polygon
      ? new google.maps.Polygon({ map, paths: hazard.polygon.map(gps), fillColor: '#dc2626', fillOpacity: .25, strokeColor: '#dc2626' })
      : new google.maps.Circle({ map, center: gps(hazard.center), radius: hazard.radius_m, fillColor: '#dc2626', fillOpacity: .25 }));
  }
  if (!bounds.isEmpty()) map.fitBounds(bounds, 50);
}
