'use strict';
// Shared state, the API client, notifications and formatting helpers used by every other dashboard script.

const $ = id => document.getElementById(id);
const write = (id, value) => { $(id).textContent = value; };

/** Apply one property: class, text, CSSOM style, an event handler, or an attribute. */
function setProp(node, key, value) {
  if (value === undefined || value === null || value === false) return;
  if (key === 'class') node.className = value;
  else if (key === 'text') node.textContent = value;
  else if (key === 'style') Object.assign(node.style, value); // CSSOM, allowed by the strict CSP
  else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
  else node.setAttribute(key, value === true ? '' : value);
}

/** Build an element: h('p', { class: 'x' }, 'text', child). Text is always set with textContent, never as HTML. */
function h(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props ?? {})) setProp(node, key, value);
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
