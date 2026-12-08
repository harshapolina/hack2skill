'use strict';
// Event wiring: every button, form and switch on the dashboard, grouped by the page it belongs to.

const VEHICLE_ID = /^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$/;
const CLOCK_REFRESH_MS = 30000;

function wireSession() {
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
  $('gemini-key').addEventListener('click', connectGemini);
}

async function floodDrill() {
  const current = mission;
  const snapshot = await api('/api/simulate/flood', { mission_id: current?.id ?? null });
  if (!config.mock && !current?.simulation) previousMission = current;
  return snapshot;
}

async function toggleAutopilot(event) {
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
}

function wireMission() {
  $('demo').addEventListener('click', event => run(() => api('/api/demo', {}),
    'Fresh demo mission ready. Review both orders.', false, event.currentTarget));
  $('flood').addEventListener('click', event => run(floodDrill, config.mock
    ? 'Flood recorded. Affected routes were re-planned (dashed).'
    : 'Flood drill active. Live orders are separate.', false, event.currentTarget));
  $('return-live').addEventListener('click', () => {
    if (busy) return;
    mission = previousMission ?? null;
    previousMission = undefined;
    render();
    notify('Returned to live operations.');
  });
  $('autopilot').addEventListener('change', toggleAutopilot);
}

function applyPreset() {
  const text = $('preset').value;
  if (!text) { $('report').value = buildReport(); return; }
  $('report').value = text;
  const lower = text.toLowerCase();
  $('build-people').value = /(\d+) people/.exec(lower)?.[1] ?? $('build-people').value;
  for (const box of document.querySelectorAll('input[name="supply"]')) box.checked = lower.includes(box.value.split(' ')[0]);
  $('build-urgency').value = /critical/.test(lower) ? 'Critical, people trapped or injured.' : /urgent/.test(lower) ? 'Urgent.' : '';
}

function reportBody() {
  if (!$('report').value.trim()) $('report').value = buildReport();
  const report = { text: $('report').value };
  if (deviceLocation) return { ...report, location: deviceLocation, location_label: deviceLabel };
  const address = $('request-address').value.trim();
  return address ? { ...report, address } : null;
}

async function submitRequest(event) {
  event.preventDefault();
  const report = reportBody();
  if (!report) { notify('Share your exact location or type a Hyderabad address.', true); $('use-location').focus(); return; }
  const planned = await run(() => api('/api/requests', report), 'Plan ready. Review the orders before dispatch.', false, $('plan-submit'));
  if (planned) showPlanResult(planned);
}

function wirePlanForm() {
  $('preset').addEventListener('change', applyPreset);
  const fromBuilder = () => { $('preset').value = ''; $('report').value = buildReport(); };
  $('build-people').addEventListener('input', fromBuilder);
  $('build-urgency').addEventListener('change', fromBuilder);
  for (const box of document.querySelectorAll('input[name="supply"]')) box.addEventListener('change', fromBuilder);
  $('use-location').addEventListener('click', locate);
  $('request-address').addEventListener('input', () => {
    if (!deviceLocation) return;
    deviceLocation = null; deviceLabel = null;
    $('location-status').className = 'muted small';
    write('location-status', 'Using the typed address instead of your exact location.');
  });
  $('request').addEventListener('submit', submitRequest);
}

function wireUsers() {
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
}

/** Parse "Water: 100" lines into a stock record, refusing duplicates and malformed lines. */
function parseStock(text) {
  const stock = Object.create(null);
  for (const line of text.split('\n').filter(value => value.trim())) {
    const match = /^(.+?):\s*(\d+)\s*$/.exec(line);
    if (!match || !match[1].trim() || Object.hasOwn(stock, match[1].trim())) throw Error('Enter one unique item per line, e.g. Water: 100.');
    stock[match[1].trim()] = Number(match[2]);
  }
  return stock;
}

async function saveDepot() {
  const form = new FormData($('depot-form'));
  const result = await api('/api/live/warehouses', { id: form.get('id').trim(), name: form.get('name'),
    address: form.get('address'), stock: parseStock(form.get('stock')) });
  await refreshField();
  write('field-notice', 'Warehouse saved at ' + result.address + '.');
}

async function linkVehicle(id, capacity, register) {
  if (!VEHICLE_ID.test(id)) throw Error('Enter a valid vehicle ID.');
  if (register) await api('/api/live/vehicles', { id, capacity });
  const result = await api('/api/live/vehicles/' + encodeURIComponent(id) + '/driver-link', {});
  $('driver-url').value = new URL(result.path, location.origin).href;
  $('driver-link').hidden = false;
  write('field-notice', 'Driver link created for ' + id + '. It expires in eight hours.');
}

async function lookUpLocation(address) {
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
}

function wireField() {
  $('depot-form').addEventListener('submit', event => { event.preventDefault(); fieldAction(saveDepot); });
  $('vehicle-form').addEventListener('submit', event => {
    event.preventDefault();
    const form = new FormData($('vehicle-form'));
    const register = event.submitter?.value === 'register';
    fieldAction(() => linkVehicle(form.get('id').trim(), Number(form.get('capacity')), register));
  });
  $('location-form').addEventListener('submit', event => {
    event.preventDefault();
    const address = new FormData($('location-form')).get('address');
    fieldAction(() => lookUpLocation(address));
  });
}

function wire() {
  tickClock();
  setInterval(tickClock, CLOCK_REFRESH_MS);
  wireSession();
  wireMission();
  wirePlanForm();
  wireUsers();
  wireField();
}
