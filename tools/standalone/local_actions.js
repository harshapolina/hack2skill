'use strict';
// Standalone part 4: what happens after planning: the flood drill re-route, approvals and delivery progress.

const DELIVERY_STAGES = [
  [.25, order => 'Loaded at ' + order.assignment.warehouse.name + ' and left the depot.'],
  [.5, order => 'Halfway along the ' + order.route.source + ' route.'],
  [.75, order => 'Approaching ' + order.assignment.request.name + '.'],
  [1, order => 'Arrived. ' + manifest(order.assignment.items) + ' handed over; ' + order.assignment.vehicle.id + ' is free again.']
];
const PROGRESS_STEP = .25;
const ACTIVE = ['awaiting_approval', 'dispatched'];

function releaseVehicle(order) {
  busyVehicles.delete(order.assignment.vehicle.id);
}

function reasoningCard(agent) {
  return localMission.reasoning.find(row => row.agent === agent);
}

/** Flood drill: record the bridge hazard once and re-route only the orders that cross it. */
function recordFlood() {
  if (localMission.hazards.length) return;
  localMission.hazards = [seed.hazard];
  const affected = localMission.orders.filter(order => order.route?.source === 'Simulation'
    && order.assignment.request.id === 'a' && ACTIVE.includes(order.status));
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
  reasoningCard('Route').steps.push(affected.length
    ? 'Flood hazard recorded on the bridge: ' + affected.length + ' route(s) crossed it and were switched to the northern detour; other routes untouched.'
    : 'Flood hazard recorded on the bridge: no current route crosses it.');
}

function advanceOrder(order) {
  const before = order.progress;
  order.progress = Math.min(1, order.progress + PROGRESS_STEP);
  const stage = DELIVERY_STAGES.find(([mark]) => before < mark && order.progress >= mark);
  if (stage) order.timeline.push({ at: now(), event: stage[1](order) });
  if (order.progress < 1) return;
  order.status = 'delivered';
  releaseVehicle(order);
  localMission.activity.push({ agent: 'Dispatch', detail: 'Handoff confirmed at ' + order.assignment.request.name + '.' });
}

/** Delivery clock: move every dispatched order one stage closer to the shelter. */
function advanceDeliveries() {
  localMission.orders.filter(order => order.status === 'dispatched').forEach(advanceOrder);
}

function operatorName() {
  return session?.email ?? 'operator';
}

/** Dispatch agent: re-check vehicle and stock, then reserve both; nothing is reserved if any check fails. */
function approveOrder(order) {
  const { warehouse, vehicle, items } = order.assignment;
  const stock = depotStock[warehouse.id];
  if (busyVehicles.has(vehicle.id)) throw Error('This vehicle is already on another delivery.');
  if (Object.entries(items).some(([item, count]) => (stock[item] ?? 0) < count)) throw Error('Insufficient stock at ' + warehouse.name + '.');
  for (const [item, count] of Object.entries(items)) stock[item] -= count;
  busyVehicles.add(vehicle.id);
  order.status = 'dispatched';
  const approver = session?.email === 'Dispatch autopilot' ? 'Autopilot approved: stock, capacity and hazard checks passed.'
    : 'Operator approved (' + operatorName() + ').';
  order.timeline.push({ at: now(), event: approver + ' Reserved stock at ' + warehouse.name
    + ' (' + manifest(items) + ') and ' + vehicle.id + ' dispatched.' });
  reasoningCard('Dispatch').steps.push('Approved ' + vehicle.id + ': deducted ' + units(items) + ' units from ' + warehouse.name + '.');
}

function rejectOrder(order) {
  order.status = 'rejected';
  order.timeline.push({ at: now(), event: 'Operator rejected this order (' + operatorName() + '). No stock was used.' });
}

/** Human-in-the-loop decision on one order, refused unless the operator saw the latest revision. */
function decide(path, body) {
  const order = localMission.orders.find(row => row.id === path.split('/').at(-2));
  if (order?.status !== 'awaiting_approval' || body.revision !== localMission.revision) throw Error('Review the latest proposal.');
  if (path.endsWith('/approve')) approveOrder(order); else rejectOrder(order);
  localMission.revision++;
  localMission.activity.push({ agent: 'Dispatch', detail: order.status === 'dispatched'
    ? 'Approved and reserved stock at ' + order.assignment.warehouse.name + '.' : 'Operator rejected the order.' });
}

async function planFromReport(body) {
  const parsed = await parseReport(body);
  localMission = await makeMission([parsed], parsed.engine);
}

const MISSION_ACTIONS = {
  '/api/demo': async () => { localMission = await makeMission(seed.requests); },
  '/api/requests': planFromReport,
  '/api/simulate/flood': recordFlood,
  '/api/tick': advanceDeliveries
};

/** Mission API used by the standalone dashboard; returns a copy so the page cannot mutate agent state. */
async function api(path, body) {
  const action = MISSION_ACTIONS[path];
  if (action) await action(body);
  else if (path.endsWith('/approve') || path.endsWith('/reject')) decide(path, body);
  return structuredClone(localMission);
}
