// ReliefNet dashboard: sign-in, role-aware navigation, mission views and agent reasoning.
const $ = id => document.getElementById(id);
const write = (id, value) => { $(id).textContent = value; };

/** Build an element: h('p', { class: 'x' }, 'text', child). Text is always set with textContent. */
function h(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props ?? {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key === 'class') node.className = value;
    else if (key === 'text') node.textContent = value;
    else if (key === 'style') Object.assign(node.style, value); // CSSOM, allowed by the strict CSP
    else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? '' : value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

const STATUS = {
  awaiting_approval: 'Awaiting approval', held: 'Route held', approved: 'Approved', dispatched: 'In transit',
  delivered: 'Delivered', review_required: 'Review required', rejected: 'Rejected'
};
const RANK = { viewer: 0, driver: 0, operator: 1, admin: 2 };
const VIEWS = {
  overview: 'Overview', plan: 'Plan request', approvals: 'Approvals', assignments: 'Assignments',
  agents: 'AI agents', field: 'Field setup', users: 'Users'
};
const VIEW_ROLE = { plan: 'operator', field: 'operator', users: 'admin' };
const AGENT_ICONS = { Coordinator: '🧭', Demand: '📝', 'Weather & Hazard': '🌦', Inventory: '📦', Fleet: '🚚', Route: '🗺', Dispatch: '✅' };
const PIPELINE = [['Coordinator'], ['Demand', 'Weather & Hazard', 'Inventory', 'Fleet'], ['Route'], ['Dispatch']];

let config = { mock: true };
let user = null;
let mission = null;
let previousMission;
let busy = false;
let map = null;
let layers = [];
let fieldData = null;
let fieldBusy = false;
let deviceLocation = null;
let deviceLabel = null;
let view = 'overview';
const simulated = () => mission?.simulation ?? config.mock;
const can = role => Boolean(user) && RANK[user.role] >= RANK[role];

// ---------- API ----------

async function api(path, body) {
  const headers = {};
  if (body) headers['Content-Type'] = 'application/json';
  const response = await fetch(path, { method: body ? 'POST' : 'GET', headers, credentials: 'same-origin',
    body: body ? JSON.stringify(body) : undefined, signal: AbortSignal.timeout(65000) });
  let payload;
  try { payload = await response.json(); } catch {
    throw new Error('The server returned an unexpected response (HTTP ' + response.status + ').');
  }
  if (response.status === 401 && user && !path.startsWith('/api/auth/')) {
    sessionEnded();
    throw new Error('Your session ended. Sign in again.');
  }
  if (!response.ok) throw new Error(typeof payload?.detail === 'string' ? payload.detail : 'Request failed (HTTP ' + response.status + ').');
  return payload;
}

let toastTimer;
function notify(message, error = false) {
  if (!message) return;
  const toast = $('notice');
  toast.textContent = message;
  toast.className = 'toast show' + (error ? ' error' : '');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toast.className = 'toast'; }, error ? 7000 : 4500);
}

async function run(operation, message, quiet = false, button = null) {
  if (busy) return;
  busy = true;
  button?.classList.add('busy');
  if (button) button.disabled = true;
  try {
    mission = await operation();
    render();
    if (!quiet) notify(message);
    return mission;
  } catch (error) {
    if (!quiet) notify(error.message, true);
  } finally {
    busy = false;
    button?.classList.remove('busy');
    if (button) button.disabled = false;
  }
}

// ---------- Formatting ----------

const km = meters => (meters / 1000).toFixed(1) + ' km';
const minutes = seconds => Math.ceil(seconds / 60) + ' min';
const load = items => Object.entries(items).map(([item, count]) => count + ' ' + item).join(', ');
const units = items => Object.values(items).reduce((a, b) => a + b, 0);
const clock = at => new Date(at * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
const isAi = engine => /gemini|adk/i.test(engine ?? '') && !/unavailable/i.test(engine ?? '');

function routeText(order) {
  if (!order.route) return 'No safe route';
  return minutes(order.route.seconds) + ' · ' + km(order.route.meters);
}

function pill(status) {
  return h('span', { class: 'pill st-' + status, text: STATUS[status] ?? status });
}

function emptyRow(columns, message) {
  return h('tr', { class: 'empty' }, h('td', { colspan: columns, text: message }));
}

// ---------- Rendering ----------

function render() {
  const orders = mission?.orders ?? [];
  const requests = mission?.requests ?? [];
  const pending = orders.filter(order => order.status === 'awaiting_approval');
  const moving = orders.filter(order => order.status === 'dispatched');
  const delivered = orders.filter(order => order.status === 'delivered');
  write('people', requests.reduce((sum, row) => sum + row.people, 0).toLocaleString());
  write('people-sub', 'across ' + requests.length + ' shelter' + (requests.length === 1 ? '' : 's'));
  write('units', orders.filter(row => row.status !== 'rejected').reduce((t, row) => t + units(row.assignment.items), 0).toLocaleString());
  write('pending', pending.length);
  write('active', moving.length);
  write('delivered-sub', delivered.length + ' delivered');
  $('nav-pending').hidden = !pending.length;
  write('nav-pending', pending.length);
  write('revision', mission ? (!config.mock && simulated() ? 'Flood drill · ' : '') + 'Revision ' + mission.revision : 'No mission');
  $('return-live').hidden = config.mock || !simulated();
  write('explanation', mission?.explanation || (can('operator') ? 'Plan a request to start a mission.' : 'Waiting for an operator to plan a mission.'));
  renderQueue(pending);
  renderDeliveries(orders);
  renderSide(requests);
  renderHero(orders, pending, moving);
  renderExplanations(orders);
  renderAgents();
  if (map) drawGoogle(orders, requests); else drawDiagram(orders, requests);
}

function weatherIcon(condition = '') {
  const text = condition.toLowerCase();
  if (/thunder/.test(text)) return '⛈';
  if (/rain|drizzle|shower/.test(text)) return '🌧';
  if (/fog|mist/.test(text)) return '🌫';
  if (/snow/.test(text)) return '❄';
  if (/partly|mostly clear/.test(text)) return '⛅';
  if (/cloud|overcast/.test(text)) return '☁';
  if (/clear|sun/.test(text)) return '☀';
  return '🌡';
}

function renderHero(orders, pending, moving) {
  const cards = Object.fromEntries((mission?.reasoning ?? []).map(card => [card.agent, card]));
  const status = config.autopilot && mission && !pending.length ? ['Autopilot · ' + moving.length + ' on the road', 'on']
    : !mission ? ['Standing by', ''] : pending.length ? [pending.length + ' awaiting approval', 'alert']
    : moving.length ? [moving.length + ' truck' + (moving.length === 1 ? '' : 's') + ' on the road', 'on'] : ['Mission active', 'on'];
  write('hero-status', status[0]);
  $('hero-status').className = 'live-pill ' + status[1];
  const agents = PIPELINE.flat().map(name => {
    const card = cards[name];
    let state = card ? 'done' : '';
    let note = card ? (card.engine.length > 26 ? card.engine.slice(0, 25) + '…' : card.engine) : 'Idle';
    if (name === 'Dispatch' && card) {
      state = pending.length ? 'wait' : 'done';
      note = pending.length ? 'Waiting for approval' : moving.length ? 'Tracking ' + moving.length + ' deliver' + (moving.length === 1 ? 'y' : 'ies') : 'Queue clear';
    }
    return { name, state, note };
  });
  if (!keyed($('hero-agents'), agents)) return;
  $('hero-agents').replaceChildren(...agents.map(agent => h('li', { class: agent.state },
    h('span', { class: 'ico', 'aria-hidden': 'true', text: AGENT_ICONS[agent.name] }),
    h('span', {}, h('b', { text: agent.name }), h('small', { text: agent.note })),
    h('span', { class: 'dot', 'aria-hidden': 'true' }))));
}

function tickClock() {
  write('hero-clock', new Date().toLocaleString([], { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }));
}

function renderQueue(pending) {
  $('queue').replaceChildren(...pending.map(order => {
    const a = order.assignment;
    const decision = can('operator')
      ? h('div', { class: 'actions' },
        h('button', { class: 'btn primary small', type: 'button', onclick: () => review(order, true) }, 'Approve'),
        h('button', { class: 'btn small', type: 'button', onclick: () => review(order, false) }, 'Reject'))
      : h('span', { class: 'muted small', text: 'Operator decision' });
    return h('tr', {},
      h('td', {}, h('b', { text: a.request.name }), h('span', { class: 'sub', text: a.request.people + ' people · priority ' + a.request.priority })),
      h('td', {}, a.vehicle.id, h('span', { class: 'sub', text: 'from ' + a.warehouse.name })),
      h('td', { text: load(a.items) }),
      h('td', {}, routeText(order), h('span', { class: 'sub', text: order.route ? order.route.source + (mission.affected.includes(order.id) ? ' · re-routed' : '') : '' })),
      h('td', {}, decision));
  }));
  if (!pending.length) $('queue').append(emptyRow(5, 'No orders are waiting for approval.'));
}

function renderDeliveries(orders) {
  $('deliveries').replaceChildren(...orders.map(order => {
    const status = h('div', {}, pill(order.status));
    if (order.status === 'dispatched' && simulated()) {
      status.append(h('div', { class: 'progress', role: 'progressbar', 'aria-valuemin': 0, 'aria-valuemax': 100,
        'aria-valuenow': Math.round(order.progress * 100), 'aria-label': 'Delivery progress' },
      h('i', { style: { width: Math.round(order.progress * 100) + '%' } })));
    }
    if (order.status === 'dispatched' && !simulated() && can('operator')) {
      status.append(h('button', { class: 'btn small', type: 'button', onclick: () => {
        if (!window.confirm('Confirm that the receiving shelter reported delivery.')) return;
        run(() => api('/api/missions/' + mission.id + '/orders/' + order.id + '/handoff',
          { revision: mission.revision, confirmed: true }), 'Handoff recorded.');
      } }, 'Confirm handoff'));
    }
    const latest = order.timeline?.at(-1)?.event;
    return h('tr', {},
      h('td', {}, h('b', { text: order.assignment.request.name }), latest ? h('span', { class: 'sub', text: latest }) : null),
      h('td', { text: order.assignment.vehicle.id }),
      h('td', { text: routeText(order) }),
      h('td', {}, status));
  }));
  if (!orders.length) $('deliveries').append(emptyRow(4, 'No deliveries in this mission yet.'));
}

function keyed(container, value) {
  const contents = JSON.stringify(value);
  if (container.dataset.value === contents) return false;
  container.dataset.value = contents;
  return true;
}

function renderSide(requests) {
  const weather = Object.entries(mission?.weather ?? {});
  if (keyed($('conditions'), weather)) {
    $('conditions').replaceChildren(...weather.map(([id, reading]) => {
      const place = requests.find(request => request.id === id)?.name ?? id;
      return h('div', { class: 'wx' },
        h('div', { class: 'wx-left' }, h('span', { class: 'wx-icon', 'aria-hidden': 'true', text: weatherIcon(reading.condition) }),
          h('div', {}, h('b', { text: place }), h('small', { text: reading.condition + ' · ' + reading.source }))),
        h('strong', { text: reading.temperature === null || reading.temperature === undefined ? '–' : reading.temperature + ' °C' }));
    }));
    if (!weather.length) $('conditions').append(h('p', { class: 'muted small', text: 'No shelters yet.' }));
  }
  const alerts = [...(mission?.alerts ?? []), ...(mission?.unmatched ?? []).map(id => {
    const name = requests.find(request => request.id === id)?.name ?? id;
    return 'No full stock-and-capacity match for ' + name + '. Add stock or vehicles.';
  })];
  if (keyed($('alerts'), alerts)) {
    $('alerts').replaceChildren(...(alerts.length ? alerts.map(text => h('li', { text }))
      : [h('li', { class: 'ok', text: 'No active alerts.' })]));
  }
  const activity = [...(mission?.activity ?? [])].reverse();
  if (keyed($('activity'), activity)) {
    $('activity').replaceChildren(...activity.map(entry => h('li', {}, h('b', {}, h('span', { class: 'tag agent', text: entry.agent })), h('span', { text: entry.detail }))));
    if (!activity.length) $('activity').append(h('li', {}, h('span', { class: 'muted', text: 'Agents are idle.' })));
  }
}

function details(key, title, body, open = false) {
  return h('details', { 'data-key': key, open }, h('summary', {}, title), h('div', { class: 'body' }, body));
}

function keepOpen(container, nodes) {
  const open = new Set([...container.querySelectorAll('details[open]')].map(node => node.dataset.key));
  const known = new Set([...container.querySelectorAll('details')].map(node => node.dataset.key));
  container.replaceChildren(...nodes);
  for (const node of container.querySelectorAll('details')) {
    if (known.has(node.dataset.key)) node.open = open.has(node.dataset.key);
  }
}

function renderExplanations(orders) {
  const container = $('explain');
  if (!keyed(container, orders.map(order => [order.id, order.status, order.timeline?.length, order.route?.meters]))) return;
  if (!orders.length) {
    container.replaceChildren(h('div', { class: 'empty-state' }, h('b', { text: 'No assignments yet' }),
      'Plan a request and the Coordinator will explain every vehicle and depot it picks.'));
    return;
  }
  keepOpen(container, orders.map(order => {
    const { assignment: a } = order;
    const why = a.why;
    const rows = (why?.candidates ?? []).map(row => h('tr', { class: row.chosen ? 'chosen' : '' },
      h('td', { text: row.vehicle }), h('td', { text: row.capacity }), h('td', { text: row.depot }),
      h('td', { text: km(row.to_depot_m) }), h('td', { text: km(row.to_shelter_m) }), h('td', { text: km(row.trip_m) }),
      h('td', { text: row.completes ? 'Yes' : 'Partly (' + row.load + ')' }), h('td', { text: row.chosen ? '✓ Chosen' : '' })));
    const compare = h('div', { class: 'table' }, h('table', {},
      h('caption', { text: 'Shortest total trip that carries the whole load wins' }),
      h('thead', {}, h('tr', {}, ...['Vehicle', 'Capacity', 'Depot', 'To depot', 'To shelter', 'Total trip', 'Full load?', ''].map(name => h('th', { scope: 'col', text: name })))),
      h('tbody', {}, rows.length ? rows : emptyRow(8, 'No comparison recorded.'))));
    const log = h('ol', { class: 'timeline' }, ...(order.timeline ?? []).map(entry =>
      h('li', {}, h('time', { datetime: new Date(entry.at * 1000).toISOString(), text: clock(entry.at) }), entry.event)));
    return h('article', { class: 'explain-card', 'aria-label': a.request.name + ' assignment' },
      h('div', { class: 'explain-head' },
        h('div', {}, h('h3', { text: a.vehicle.id + ' → ' + a.request.name }), h('p', { class: 'muted small', text: 'Loaded at ' + a.warehouse.name })),
        pill(order.status)),
      h('div', { class: 'facts' },
        h('div', { class: 'fact' }, h('span', { text: 'Load' }), h('b', { text: units(a.items) + ' units' })),
        h('div', { class: 'fact' }, h('span', { text: 'Vehicle capacity' }), h('b', { text: a.vehicle.capacity })),
        h('div', { class: 'fact' }, h('span', { text: 'Road route' }), h('b', { text: routeText(order) })),
        h('div', { class: 'fact' }, h('span', { text: 'Options compared' }), h('b', { text: why?.considered ?? 0 }))),
      h('p', { class: 'why' }, h('b', { text: 'Why this vehicle: ' }), why?.reason ?? 'Assigned by the planner.'),
      h('p', { class: 'small' }, h('b', { text: 'Supplies: ' }), load(a.items)),
      details(order.id + '-compare', 'Vehicles and depots compared', compare),
      details(order.id + '-log', 'Delivery log (' + (order.timeline?.length ?? 0) + ' events)', log,
        ['approved', 'dispatched', 'delivered'].includes(order.status)));
  }));
}

function renderAgents() {
  const cards = mission?.reasoning ?? [];
  const byName = Object.fromEntries(cards.map(card => [card.agent, card]));
  const dispatched = (mission?.orders ?? []).some(order => ['approved', 'dispatched', 'delivered'].includes(order.status));
  if (keyed($('pipeline'), [cards.map(card => card.agent + card.engine), dispatched])) {
    const node = name => {
      const card = byName[name];
      const done = name === 'Dispatch' ? dispatched : Boolean(card);
      return h('button', { class: 'node' + (done ? ' done' : ''), type: 'button', onclick: () => focusAgent(name) },
        h('b', { text: name }), h('small', { text: card?.engine ?? 'Waiting' }));
    };
    const columns = PIPELINE.flatMap((group, index) => [
      ...(index ? [h('span', { class: 'arrow', 'aria-hidden': 'true', text: '→' })] : []),
      h('div', { class: 'col', role: 'group', 'aria-label': index === 1 ? 'Run in parallel' : group[0] }, ...group.map(node))]);
    $('pipeline').replaceChildren(...columns);
  }
  if (!keyed($('reasoning'), cards)) return;
  if (!cards.length) {
    $('reasoning').replaceChildren(h('div', { class: 'empty-state' }, h('b', { text: 'No reasoning yet' }),
      'Each agent explains its inputs, steps and decision once a mission is planned.'));
    return;
  }
  $('reasoning').replaceChildren(...cards.map(card => h('article', { class: 'agent-card', id: 'agent-' + card.agent.replace(/\W+/g, '-').toLowerCase() },
    h('div', { class: 'agent-top' },
      h('div', {}, h('h3', { text: card.agent + ' agent' }), h('p', { text: card.role })),
      h('span', { class: 'engine-tag' + (isAi(card.engine) ? ' ai' : ''), title: card.engine, text: card.engine })),
    h('h4', { text: 'Inputs' }), h('ul', {}, ...card.inputs.map(line => h('li', { text: line }))),
    h('h4', { text: 'How it reasoned' }), h('ol', {}, ...card.steps.map(line => h('li', { text: line }))),
    h('h4', { text: 'Decision' }), h('p', { class: 'decision', text: card.output }))));
}

function focusAgent(name) {
  const card = $('agent-' + name.replace(/\W+/g, '-').toLowerCase());
  if (!card) return;
  card.scrollIntoView({ behavior: 'smooth', block: 'start' });
  card.classList.remove('flash');
  void card.offsetWidth;
  card.classList.add('flash');
}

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

function drawDiagram(orders, requests) {
  const canvas = $('map'), ctx = canvas.getContext('2d');
  const ratio = window.devicePixelRatio || 1;
  const width = canvas.clientWidth || 900, height = Math.round(width * .52);
  if (canvas.width !== Math.round(width * ratio)) { canvas.width = Math.round(width * ratio); canvas.height = Math.round(height * ratio); }
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  const warehouses = (simulated() ? mission?.warehouses : fieldData?.warehouses ?? mission?.warehouses) ?? [];
  const vehicles = simulated() ? [] : fieldData?.vehicles ?? [];
  const hazards = mission?.hazards ?? [];
  const points = [
    ...warehouses.map(row => row.location), ...requests.map(row => row.location), ...vehicles.map(row => row.location),
    ...orders.flatMap(row => row.route?.path ?? []), ...hazards.flatMap(row => row.polygon ?? [row.center])
  ];
  ctx.clearRect(0, 0, width, height);
  const glow = ctx.createRadialGradient(width * .5, height * .45, 10, width * .5, height * .5, width * .7);
  glow.addColorStop(0, '#10263a'); glow.addColorStop(1, '#08131f');
  ctx.fillStyle = glow; ctx.fillRect(0, 0, width, height);
  ctx.strokeStyle = 'rgba(148,184,214,.07)'; ctx.lineWidth = 1;
  for (let x = 0; x < width; x += 40) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, height); ctx.stroke(); }
  for (let y = 0; y < height; y += 40) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(width, y); ctx.stroke(); }
  if (!points.length) {
    ctx.fillStyle = '#8fa7bc'; ctx.font = '600 17px Segoe UI, system-ui'; ctx.textAlign = 'center';
    ctx.fillText('Plan a request to see depots, shelters and routes', width / 2, height / 2);
    return;
  }
  const minX = Math.min(...points.map(row => row.lon)), maxX = Math.max(...points.map(row => row.lon));
  const minY = Math.min(...points.map(row => row.lat)), maxY = Math.max(...points.map(row => row.lat));
  const scale = Math.min((width - 180) / Math.max(maxX - minX, .001), (height - 120) / Math.max(maxY - minY, .001));
  const pixel = point => [width / 2 + (point.lon - (minX + maxX) / 2) * scale, height / 2 - (point.lat - (minY + maxY) / 2) * scale];
  const line = path => { ctx.beginPath(); path.forEach((point, i) => i ? ctx.lineTo(...pixel(point)) : ctx.moveTo(...pixel(point))); };
  for (const hazard of hazards) {
    if (hazard.polygon) { line(hazard.polygon); ctx.closePath(); }
    else { ctx.beginPath(); ctx.arc(...pixel(hazard.center), hazard.radius_m / 111195 * scale, 0, Math.PI * 2); }
    ctx.fillStyle = 'rgba(248,113,113,.16)'; ctx.strokeStyle = '#f87171'; ctx.lineWidth = 2; ctx.setLineDash([6, 4]);
    ctx.shadowColor = '#f87171'; ctx.shadowBlur = 14; ctx.fill(); ctx.stroke(); ctx.setLineDash([]); ctx.shadowBlur = 0;
  }
  for (const order of orders.filter(row => row.route && row.status !== 'rejected')) {
    const changed = mission.affected.includes(order.id);
    line(order.route.path);
    const color = changed ? '#fbbf24' : order.status === 'delivered' ? '#4ade80' : '#2dd4bf';
    ctx.strokeStyle = color + '33'; ctx.lineWidth = 12; ctx.lineJoin = 'round'; ctx.lineCap = 'round'; ctx.setLineDash([]); ctx.stroke();
    line(order.route.path);
    ctx.strokeStyle = color; ctx.shadowColor = color; ctx.shadowBlur = 12;
    ctx.setLineDash(changed ? [12, 8] : []); ctx.lineWidth = 4; ctx.stroke(); ctx.shadowBlur = 0;
  }
  ctx.setLineDash([]);
  function mark(point, text, shape, color) {
    const [x, y] = pixel(point);
    ctx.beginPath(); ctx.arc(x, y, 17, 0, Math.PI * 2); ctx.fillStyle = color + '2e'; ctx.fill();
    ctx.fillStyle = color; ctx.strokeStyle = '#0a1826'; ctx.lineWidth = 3; ctx.shadowColor = color; ctx.shadowBlur = 16;
    ctx.beginPath();
    if (shape === 'square') ctx.rect(x - 8, y - 8, 16, 16);
    else if (shape === 'diamond') { ctx.moveTo(x, y - 10); ctx.lineTo(x + 10, y); ctx.lineTo(x, y + 10); ctx.lineTo(x - 10, y); ctx.closePath(); }
    else ctx.arc(x, y, 9, 0, Math.PI * 2);
    ctx.fill(); ctx.shadowBlur = 0; ctx.stroke();
    ctx.font = '600 13px Segoe UI, system-ui'; ctx.textAlign = 'center';
    const label = text.length > 28 ? text.slice(0, 27) + '…' : text;
    const w = ctx.measureText(label).width + 12;
    ctx.fillStyle = 'rgba(10,24,38,.88)'; ctx.strokeStyle = 'rgba(148,184,214,.3)'; ctx.lineWidth = 1;
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(x - w / 2, y - 36, w, 20, 6); else ctx.rect(x - w / 2, y - 36, w, 20);
    ctx.fill(); ctx.stroke();
    ctx.fillStyle = '#e2ecf5'; ctx.fillText(label, x, y - 21);
  }
  warehouses.forEach(row => mark(row.location, row.name, 'square', '#60a5fa'));
  requests.forEach(row => mark(row.location, row.name, 'circle', '#2dd4bf'));
  if (simulated()) orders.filter(row => row.status === 'dispatched').forEach(row => mark(vehiclePoint(row), row.assignment.vehicle.id, 'diamond', '#fbbf24'));
  else vehicles.forEach(row => mark(row.location, row.id, 'diamond', '#fbbf24'));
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

// ---------- Actions ----------

function review(order, approve) {
  const a = order.assignment;
  if (approve && !window.confirm('Approve ' + a.vehicle.id + ' to carry ' + load(a.items) + ' from ' + a.warehouse.name
    + ' to ' + a.request.name + '?\n\nConfirm supply, vehicle and local road conditions first.')) return;
  if (!approve && !window.confirm('Reject this order? No stock will be used.')) return;
  run(() => api('/api/missions/' + mission.id + '/orders/' + order.id + '/' + (approve ? 'approve' : 'reject'),
    { revision: mission.revision, confirmed: true }), approve ? a.vehicle.id + ' dispatched. Follow it on the map.' : 'Order rejected.');
}

function buildReport() {
  const people = Number($('build-people').value) || 0;
  const supplies = [...document.querySelectorAll('input[name="supply"]:checked')].map(box => box.value);
  if (!people || !supplies.length) return '';
  const list = supplies.length > 1 ? supplies.slice(0, -1).join(', ') + ' and ' + supplies.at(-1) : supplies[0];
  return (people + ' people need ' + list + '. ' + $('build-urgency').value).trim();
}

function showPlanResult(planned) {
  const box = $('plan-result');
  const orders = planned.orders ?? [];
  box.replaceChildren(
    h('b', { text: orders.length + ' order proposal' + (orders.length === 1 ? '' : 's') + ' ready for approval' }),
    h('p', { class: 'small', text: planned.explanation || '' }),
    h('ul', { class: 'small' }, ...orders.map(order => h('li', { text: order.assignment.vehicle.id + ' from '
      + order.assignment.warehouse.name + ' · ' + load(order.assignment.items) + ' · ' + routeText(order) }))),
    h('div', { class: 'actions' },
      h('a', { class: 'btn primary small', href: '#approvals' }, 'Review approvals'),
      h('a', { class: 'btn small', href: '#assignments' }, 'Why these trucks?'),
      h('a', { class: 'btn small', href: '#agents' }, 'Agent reasoning')));
  box.hidden = false;
}

function locate() {
  if (!navigator.geolocation) {
    write('location-status', 'This browser cannot share location. Type a Hyderabad address instead.');
    return;
  }
  write('location-status', 'Getting your exact location… allow the browser prompt.');
  navigator.geolocation.getCurrentPosition(position => {
    const { latitude, longitude, accuracy } = position.coords;
    deviceLocation = { lat: latitude, lon: longitude };
    const coords = latitude.toFixed(5) + ', ' + longitude.toFixed(5);
    deviceLabel = 'Exact location ' + latitude.toFixed(4) + ', ' + longitude.toFixed(4);
    $('request-address').value = 'Exact location: ' + coords;
    const inside = latitude >= 17.2 && latitude <= 17.65 && longitude >= 78.2 && longitude <= 78.75;
    write('location-status', '📍 Using your exact GPS position ' + coords + ' (±' + Math.round(accuracy) + ' m)'
      + (inside ? '. The nearest depots will be used.' : '. This is outside Hyderabad, so type a Hyderabad address instead.'));
    $('location-status').className = 'small ' + (inside ? 'ok' : 'muted');
  }, error => {
    deviceLocation = null;
    deviceLabel = null;
    write('location-status', error.code === error.PERMISSION_DENIED
      ? 'Location permission was denied. Type a Hyderabad address instead.'
      : 'Device location is unavailable. Type a Hyderabad address instead.');
  }, { enableHighAccuracy: true, timeout: 15000, maximumAge: 30000 });
}

async function fieldAction(operation) {
  if (fieldBusy) return;
  fieldBusy = true;
  try { await operation(); }
  catch (error) {
    write('field-notice', error.message);
    write('feed-status', 'Check connection');
  } finally { fieldBusy = false; }
}

async function refreshField() {
  fieldData = await api('/api/live/field');
  write('feed-status', config.public ? 'Local field records' : 'Firestore connected');
  $('field-fleet').replaceChildren(...fieldData.vehicles.map(vehicle => {
    const age = vehicle.updated_at ? fieldData.server_time - vehicle.updated_at : Infinity;
    const availability = !vehicle.available ? 'Assigned' : age > 900 ? 'GPS stale' : 'Available';
    const position = vehicle.location.lat.toFixed(5) + ', ' + vehicle.location.lon.toFixed(5);
    return h('tr', {}, h('td', { text: vehicle.id }), h('td', { text: vehicle.capacity }), h('td', { text: availability }),
      h('td', { text: Number.isFinite(age) ? position + ' · ' + age + ' s ago' : 'No GPS timestamp' }));
  }));
  if (!fieldData.vehicles.length) $('field-fleet').append(emptyRow(4, 'No GPS reports yet. Register a vehicle and open its driver link.'));
  render();
}

async function loadUsers() {
  try {
    const { users } = await api('/api/users');
    $('users').replaceChildren(...users.map(account => {
      const self = account.email === user.email;
      const role = h('select', { class: 'role', 'aria-label': 'Role for ' + account.name, disabled: self },
        ...Object.keys(RANK).map(name => h('option', { value: name, selected: name === account.role, text: name[0].toUpperCase() + name.slice(1) })));
      role.addEventListener('change', async () => {
        try {
          await api('/api/users/' + encodeURIComponent(account.email) + '/role', { role: role.value });
          notify(account.name + ' is now ' + role.value + '.');
        } catch (error) { notify(error.message, true); }
        loadUsers();
      });
      const remove = self ? h('span', { class: 'muted small', text: 'You' }) : h('button', { class: 'btn small danger', type: 'button', onclick: async () => {
        if (!window.confirm('Delete the account for ' + account.email + '? They will be signed out and cannot sign in again.')) return;
        try { await api('/api/users/' + encodeURIComponent(account.email) + '/delete', {}); notify('Account deleted.'); }
        catch (error) { notify(error.message, true); }
        loadUsers();
      } }, 'Delete');
      return h('tr', {}, h('td', {}, h('b', { text: account.name })), h('td', { text: account.email }), h('td', {}, role), h('td', {}, remove));
    }));
  } catch (error) { notify(error.message, true); }
}

// ---------- Navigation and session ----------

function showEngine(engine) {
  const ai = isAi(engine);
  write('engine', ai ? engine : 'Rule-based agents');
  $('engine').className = 'engine ' + (ai ? 'ai' : 'rules');
  write('gemini-key', ai ? 'Disconnect Gemini' : 'Connect Gemini');
  $('gemini-key').classList.toggle('connected', ai);
}

async function connectGemini() {
  const connected = isAi($('engine').textContent);
  const key = connected ? '' : window.prompt('Paste a Gemini API key (from Google AI Studio). The Demand and Coordinator '
    + 'agents will use Gemini, falling back to rules if it fails. The key is kept in memory only and never shown again.');
  if (key === null || (!connected && !key.trim())) return;
  const button = $('gemini-key');
  button.classList.add('busy'); button.disabled = true;
  try {
    const { engine } = await api('/api/ai/gemini', { key: key.trim() });
    showEngine(engine);
    notify(isAi(engine) ? 'Gemini connected. New requests are read by ' + engine + '.' : 'Switched to the rule-based agents.');
  } catch (error) { notify(error.message, true); }
  finally { button.classList.remove('busy'); button.disabled = false; }
}

function showView(name, focus = true) {
  if (!VIEWS[name] || (VIEW_ROLE[name] && !can(VIEW_ROLE[name])) || (name === 'field' && config.mock)
    || (name === 'users' && config.signIn === false)) name = 'overview';
  view = name;
  for (const key of Object.keys(VIEWS)) $('view-' + key).hidden = key !== name;
  for (const link of document.querySelectorAll('#nav a')) {
    if (link.dataset.view === name) link.setAttribute('aria-current', 'page'); else link.removeAttribute('aria-current');
  }
  write('view-title', VIEWS[name]);
  document.title = VIEWS[name] + ' · ReliefNet';
  if (name === 'overview') render();
  if (name === 'users') loadUsers();
  if (name === 'field' && !config.mock) fieldAction(refreshField);
  if (focus) $('main').focus({ preventScroll: true });
}

function applyRole() {
  for (const link of document.querySelectorAll('#nav a')) {
    link.hidden = Boolean((link.dataset.role && !can(link.dataset.role)) || (link.dataset.live && config.mock));
  }
  for (const node of document.querySelectorAll('.operator-only')) node.hidden = !can('operator');
  const open = config.signIn === false;
  $('logout').hidden = open;
  document.querySelector('#nav a[data-view="users"]').hidden ||= open;
  $('demo').hidden = !config.mock;
  $('gemini-key').hidden = !can('admin');
  write('user-name', user.name.replace(/\s*\(.*\)$/, ''));
  write('user-role', user.role);
  write('user-avatar', user.name.split(/\s+/).map(part => part[0]).join('').slice(0, 2).toUpperCase());
}

async function loadMission() {
  const current = await api('/api/missions/current');
  if (current.mission) { mission = current.mission; render(); return; }
  if (config.mock && can('operator')) await run(() => api('/api/demo', {}), 'Demo mission loaded. Approve an order or simulate a flood.', true);
  else render();
}

async function enterApp(account) {
  user = account;
  $('auth-screen').hidden = true;
  $('app').hidden = false;
  applyRole();
  showView(location.hash.slice(1) || 'overview', false);
  try { await loadMission(); } catch (error) { notify(error.message, true); }
  if (config.signIn !== false) notify('Signed in as ' + user.name + '.');
}

function showLogin() {
  $('app').hidden = true;
  $('auth-screen').hidden = false;
  $('login-password').value = '';
  $('login-email').focus();
}

function sessionEnded() {
  user = null;
  mission = null;
  fieldData = null;
  showLogin();
  write('login-error', 'Your session ended. Please sign in again.');
}

async function login(email, password) {
  write('login-error', '');
  if (!email || !password) { write('login-error', 'Enter your email and password.'); return; }
  const button = $('login-submit');
  button.classList.add('busy'); button.disabled = true;
  try {
    const result = await api('/api/auth/login', { email, password });
    $('login-password').value = '';
    await enterApp(result.user);
  } catch (error) {
    write('login-error', error.message);
    $('login-password').focus();
  } finally { button.classList.remove('busy'); button.disabled = false; }
}

function wire() {
  tickClock();
  setInterval(tickClock, 30000);
  $('login-form').addEventListener('submit', event => {
    event.preventDefault();
    login($('login-email').value.trim(), $('login-password').value);
  });
  $('logout').addEventListener('click', async () => {
    try { await api('/api/auth/logout', {}); } catch { /* the cookie is cleared either way */ }
    user = null; mission = null; fieldData = null;
    history.replaceState(null, '', location.pathname);
    showLogin();
  });
  window.addEventListener('hashchange', () => { if (user) showView(location.hash.slice(1)); });
  $('demo').addEventListener('click', event => run(() => api('/api/demo', {}), 'Fresh demo mission ready. Review both orders.', false, event.currentTarget));
  $('flood').addEventListener('click', event => run(async () => {
    const current = mission;
    const snapshot = await api('/api/simulate/flood', { mission_id: current?.id ?? null });
    if (!config.mock && !current?.simulation) previousMission = current;
    return snapshot;
  }, config.mock ? 'Flood recorded. Affected routes were re-planned (dashed).' : 'Flood drill active. Live orders are separate.', false, event.currentTarget));
  $('return-live').addEventListener('click', () => {
    if (busy) return;
    mission = previousMission ?? null;
    previousMission = undefined;
    render();
    notify('Returned to live operations.');
  });
  $('preset').addEventListener('change', () => {
    const text = $('preset').value;
    if (!text) { $('report').value = buildReport(); return; }
    $('report').value = text;
    const lower = text.toLowerCase();
    $('build-people').value = /(\d+) people/.exec(lower)?.[1] ?? $('build-people').value;
    for (const box of document.querySelectorAll('input[name="supply"]')) box.checked = lower.includes(box.value.split(' ')[0]);
    $('build-urgency').value = /critical/.test(lower) ? 'Critical, people trapped or injured.' : /urgent/.test(lower) ? 'Urgent.' : '';
  });
  const fromBuilder = () => { $('preset').value = ''; $('report').value = buildReport(); };
  $('build-people').addEventListener('input', fromBuilder);
  $('build-urgency').addEventListener('change', fromBuilder);
  for (const box of document.querySelectorAll('input[name="supply"]')) box.addEventListener('change', fromBuilder);
  $('use-location').addEventListener('click', locate);
  $('gemini-key').addEventListener('click', connectGemini);
  $('autopilot').addEventListener('change', async event => {
    const enabled = event.currentTarget.checked;
    try {
      await api('/api/autopilot', { enabled });
      config.autopilot = enabled;
      notify(enabled ? 'Autopilot on: new plans that pass every safety check are dispatched automatically.'
        : 'Autopilot off: every order waits for your approval.');
      render();
    } catch (error) {
      $('autopilot').checked = !enabled;
      notify(error.message, true);
    }
  });
  $('request-address').addEventListener('input', () => {
    if (!deviceLocation) return;
    deviceLocation = null; deviceLabel = null;
    $('location-status').className = 'muted small';
    write('location-status', 'Using the typed address instead of your exact location.');
  });
  $('request').addEventListener('submit', async event => {
    event.preventDefault();
    if (!$('report').value.trim()) $('report').value = buildReport();
    const report = { text: $('report').value };
    if (deviceLocation) { report.location = deviceLocation; report.location_label = deviceLabel; }
    else if ($('request-address').value.trim()) report.address = $('request-address').value.trim();
    else { notify('Share your exact location or type a Hyderabad address.', true); $('use-location').focus(); return; }
    const planned = await run(() => api('/api/requests', report), 'Plan ready. Review the orders before dispatch.', false, $('plan-submit'));
    if (planned) showPlanResult(planned);
  });
  $('user-form').addEventListener('submit', async event => {
    event.preventDefault();
    try {
      await api('/api/users', { name: $('new-name').value.trim(), email: $('new-email').value.trim(),
        role: $('new-role').value, password: $('new-password').value });
      notify('Account created for ' + $('new-email').value.trim() + '.');
      $('user-form').reset();
      loadUsers();
    } catch (error) { notify(error.message, true); }
  });
  $('depot-form').addEventListener('submit', event => {
    event.preventDefault();
    fieldAction(async () => {
      const form = new FormData($('depot-form'));
      const stock = Object.create(null);
      for (const line of form.get('stock').split('\n').filter(value => value.trim())) {
        const match = /^(.+?):\s*(\d+)\s*$/.exec(line);
        if (!match || !match[1].trim() || Object.hasOwn(stock, match[1].trim())) throw Error('Enter one unique item per line, e.g. Water: 100.');
        stock[match[1].trim()] = Number(match[2]);
      }
      const result = await api('/api/live/warehouses', { id: form.get('id').trim(), name: form.get('name'), address: form.get('address'), stock });
      await refreshField();
      write('field-notice', 'Warehouse saved at ' + result.address + '.');
    });
  });
  $('vehicle-form').addEventListener('submit', event => {
    event.preventDefault();
    const form = new FormData($('vehicle-form'));
    const id = form.get('id').trim();
    const actionName = event.submitter?.value;
    fieldAction(async () => {
      if (!/^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$/.test(id)) throw Error('Enter a valid vehicle ID.');
      if (actionName === 'register') await api('/api/live/vehicles', { id, capacity: Number(form.get('capacity')) });
      const result = await api('/api/live/vehicles/' + encodeURIComponent(id) + '/driver-link', {});
      $('driver-url').value = new URL(result.path, location.origin).href;
      $('driver-link').hidden = false;
      write('field-notice', 'Driver link created for ' + id + '. It expires in eight hours.');
    });
  });
  $('location-form').addEventListener('submit', event => {
    event.preventDefault();
    const address = new FormData($('location-form')).get('address');
    fieldAction(async () => {
      write('location-result', 'Looking up the address and weather…');
      try {
        const result = await api('/api/live/location', { address });
        const temperature = result.weather.temperature === null ? '' : ' · ' + result.weather.temperature + ' °C';
        write('location-result', result.address + ' · ' + result.weather.condition + temperature + ' · ' + result.weather.source);
        $('request-address').value = address;
      } catch (error) {
        write('location-result', 'Address or weather unavailable.');
        throw error;
      }
    });
  });
}

// ---------- Polling (paused while the tab is hidden) ----------

setInterval(() => {
  if (!document.hidden && !config.mock && fieldData && user) fieldAction(refreshField);
}, 18000);
setInterval(() => {
  if (document.hidden || busy || !user) return;
  if (!can('operator')) {
    run(async () => (await api('/api/missions/current')).mission ?? mission, '', true);
  } else if (mission && simulated() && mission.orders.some(row => row.status === 'dispatched')) {
    run(() => api('/api/tick', { mission_id: mission.id }), '', true);
  } else if (mission && !simulated()) {
    run(() => api('/api/missions/' + mission.id), '', true);
  }
}, 6000);
setInterval(() => {
  if (!document.hidden && config.public && mission && !simulated() && !busy && can('operator')) {
    run(() => api('/api/tick', { mission_id: mission.id }), '', true);
  }
}, 60000);

async function initialize() {
  wire();
  $('report').value = buildReport();
  try {
    config = await api('/api/config');
  } catch (error) {
    showLogin();
    write('login-error', error.message);
    return;
  }
  write('mode', config.mock ? 'Demo · live weather' : config.public ? 'Live · keyless' : 'Live · Google Cloud');
  showEngine(config.gemini);
  $('autopilot').checked = Boolean(config.autopilot);
  if (config.demoAccounts?.length) {
    $('demo-accounts').hidden = false;
    write('demo-password', config.demoPassword);
    $('demo-buttons').replaceChildren(...config.demoAccounts.map(account => h('button', { class: 'btn', type: 'button', onclick: () => {
      $('login-email').value = account.email;
      $('login-password').value = config.demoPassword;
      login(account.email, config.demoPassword);
    } }, h('b', { text: account.name.replace(/\s*\(.*\)$/, '') }), h('span', { class: 'tag', text: account.role }))));
  }
  if (!config.mock) write('map-caption', config.public ? 'OpenStreetMap roads and device-reported GPS' : 'Route geometry and vehicle locations');
  if (config.mapKey) {
    const script = document.createElement('script');
    window.reliefNetMapReady = () => {
      map = new google.maps.Map($('google-map'), { center: { lat: 17.44, lng: 78.45 }, zoom: 11, mapTypeControl: false, mapId: config.mapId || 'DEMO_MAP_ID' });
      $('google-map').hidden = false;
      $('map').hidden = true;
      render();
    };
    script.async = true;
    script.src = 'https://maps.googleapis.com/maps/api/js?key=' + encodeURIComponent(config.mapKey) + '&libraries=marker&loading=async&callback=reliefNetMapReady';
    script.onerror = () => notify('Google Maps unavailable. The route diagram and delivery register still work.', true);
    document.head.append(script);
  }
  render();
  const { user: account } = await api('/api/auth/me').catch(() => ({ user: null }));
  if (account) await enterApp(account); else showLogin();
}
initialize();
