'use strict';
// Rendering: hero banner, approval queue, delivery register, assignments and the agent reasoning cards.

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
