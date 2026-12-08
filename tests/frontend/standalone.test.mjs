import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { createContext, runInContext } from 'node:vm';

// The single-file demo runs the agents in the browser (tools/standalone/*.js). These tests load the same scripts
// the build inlines and check that they agree with the Python server: same seed data, quantities and matching.
const root = new URL('../../', import.meta.url);
const PARTS = ['local_data.js', 'local_services.js', 'local_planner.js', 'local_actions.js'];
const source = PARTS.map(name => readFileSync(new URL('tools/standalone/' + name, root), 'utf8')).join('\n');
const serverSeed = JSON.parse(readFileSync(new URL('data/seed.json', root), 'utf8'));

function agents() {
  const context = createContext({ AbortSignal });
  runInContext(source, context);
  return expression => runInContext(expression, context);
}

const plain = value => JSON.parse(JSON.stringify(value));

test('the browser register matches the server seed data', () => {
  const run = agents();
  assert.deepEqual(plain(run('seed.depots')), serverSeed.warehouses);
  assert.deepEqual(plain(run('seed.fleet')), serverSeed.fleet.map(({ id, location, capacity }) => ({ id, location, capacity })));
  assert.deepEqual(plain(run('seed.requests')), serverSeed.shelters);
});

test('daily quantities match the server rules (core/quantities.py)', () => {
  const run = agents();
  const cases = [
    [10, 'Water', 30], [10, 'Food packs', 20], [10, 'Blankets', 10],
    [4, 'Hygiene kits', 1], [5, 'Hygiene kits', 2], [21, 'Medicine', 3], [7, 'Tarpaulins', 7]
  ];
  for (const [people, item, expected] of cases) {
    assert.equal(run(`quantity(${JSON.stringify(item)}, ${people})`), expected, `${people} people, ${item}`);
  }
});

test('matching the seeded shelters gives the same plan as the server', () => {
  const run = agents();
  const { assignments, unmatched } = plain(run('matchRequests(seed.requests)'));
  assert.deepEqual(unmatched, []);
  assert.deepEqual(assignments.map(row => [row.request.id, row.vehicle.id, row.warehouse.id, row.items]), [
    ['a', 'VAN-01', 'west', { Water: 30, 'Food packs': 20, Blankets: 10, 'Hygiene kits': 3 }],
    ['b', 'VAN-02', 'west', { Water: 60, 'Food packs': 40, Blankets: 20, 'Hygiene kits': 5 }]
  ]);
  for (const row of assignments) {
    assert.equal(row.why.candidates.filter(candidate => candidate.chosen).length, 1);
    assert.ok(row.why.candidates.length <= 5);
  }
});

test('a load bigger than any vehicle is split, each vehicle used once, stock never overdrawn', () => {
  const run = agents();
  const request = "({ id: 'big', name: 'Big camp', location: seed.requests[0].location, people: 400, items: ['Water'], priority: 'HIGH' })";
  const { assignments, unmatched } = plain(run(`matchRequests([${request}])`));
  assert.deepEqual(unmatched, []);
  assert.ok(assignments.length > 1);
  assert.equal(assignments.reduce((sum, row) => sum + row.items.Water, 0), 1200);
  assert.equal(new Set(assignments.map(row => row.vehicle.id)).size, assignments.length);
  for (const row of assignments) assert.ok(row.items.Water <= row.vehicle.capacity);
  const perDepot = {};
  for (const row of assignments) perDepot[row.warehouse.id] = (perDepot[row.warehouse.id] ?? 0) + row.items.Water;
  for (const [depot, taken] of Object.entries(perDepot)) {
    assert.ok(taken <= run(`depotStock[${JSON.stringify(depot)}].Water`), depot);
  }
});

test('a request that cannot be covered is reported and leaves stock untouched', () => {
  const run = agents();
  const before = plain(run('depotStock'));
  const request = "({ id: 'huge', name: 'Huge', location: seed.requests[0].location, people: 100000, items: ['Water'], priority: 'HIGH' })";
  const { assignments, unmatched } = plain(run(`matchRequests([${request}])`));
  assert.deepEqual(assignments, []);
  assert.deepEqual(unmatched, ['Huge']);
  assert.deepEqual(plain(run('depotStock')), before);
});

test('report wording sets the priority the same way as the server parser', () => {
  const run = agents();
  const cases = [['critical need', 'CRITICAL'], ['people trapped', 'CRITICAL'], ['flood water', 'HIGH'],
    ['urgent', 'HIGH'], ['need blankets', 'MEDIUM']];
  for (const [text, priority] of cases) assert.equal(run(`rulePriority(${JSON.stringify(text)})`), priority, text);
  assert.equal(run("HEADCOUNT.exec('40 people need water')[1]"), '40');
});

test('service area and straight-line fallback', () => {
  const run = agents();
  assert.equal(run('inHyderabad({ lat: 17.385, lon: 78.4867 })'), true);
  assert.equal(run('inHyderabad({ lat: 12.97, lon: 77.59 })'), false);
  const route = plain(run('straightLine([seed.depots[0].location, seed.requests[0].location])'));
  const direct = run('distance(seed.depots[0].location, seed.requests[0].location)');
  assert.equal(route.meters, Math.round(direct * 1.3));
  assert.equal(route.source, 'Straight-line estimate');
});

test('deliveries advance in four stages, then free the vehicle', () => {
  const run = agents();
  run("localMission = { activity: [] }; busyVehicles.add('VAN-01')");
  run(`order = { status: 'dispatched', progress: 0, timeline: [], route: { source: 'Simulation' },
    assignment: { vehicle: { id: 'VAN-01' }, warehouse: { name: 'Depot' }, request: { name: 'Shelter' }, items: { Water: 3 } } }`);
  for (let step = 0; step < 4; step++) run('advanceOrder(order)');
  assert.equal(run('order.status'), 'delivered');
  assert.equal(run('order.timeline.length'), 4);
  assert.equal(run("busyVehicles.has('VAN-01')"), false);
});
