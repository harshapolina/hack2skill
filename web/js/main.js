'use strict';
// Start-up and polling. Polling pauses while the tab is hidden, so an idle tab costs nothing.

const FIELD_POLL_MS = 18000;
const MISSION_POLL_MS = 6000;
const LIVE_TICK_MS = 60000;

setInterval(() => {
  if (!document.hidden && !config.mock && fieldData && user) fieldAction(refreshField);
}, FIELD_POLL_MS);
setInterval(() => {
  if (document.hidden || busy || !user) return;
  if (!can('operator')) {
    run(async () => (await api('/api/missions/current')).mission ?? mission, '', true);
  } else if (mission && simulated() && mission.orders.some(row => row.status === 'dispatched')) {
    run(() => api('/api/tick', { mission_id: mission.id }), '', true);
  } else if (mission && !simulated()) {
    run(() => api('/api/missions/' + mission.id), '', true);
  }
}, MISSION_POLL_MS);
setInterval(() => {
  if (!document.hidden && config.public && mission && !simulated() && !busy && can('operator')) {
    run(() => api('/api/tick', { mission_id: mission.id }), '', true);
  }
}, LIVE_TICK_MS);

/** Offer one-click demo sign-in buttons; the server only sends them when sign-in is on in demo mode. */
function showDemoAccounts() {
  if (!config.demoAccounts?.length) return;
  $('demo-accounts').hidden = false;
  write('demo-password', config.demoPassword);
  $('demo-buttons').replaceChildren(...config.demoAccounts.map(account => h('button', { class: 'btn', type: 'button', onclick: () => {
    $('login-email').value = account.email;
    $('login-password').value = config.demoPassword;
    login(account.email, config.demoPassword);
  } }, h('b', { text: account.name.replace(/\s*\(.*\)$/, '') }), h('span', { class: 'tag', text: account.role }))));
}

/** Load the Maps JavaScript API only when a browser key is configured; the offline diagram is the default. */
function loadGoogleMap() {
  if (!config.mapKey) return;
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
  showDemoAccounts();
  if (!config.mock) write('map-caption', config.public ? 'OpenStreetMap roads and device-reported GPS' : 'Route geometry and vehicle locations');
  loadGoogleMap();
  render();
  const { user: account } = await api('/api/auth/me').catch(() => ({ user: null }));
  if (account) await enterApp(account); else showLogin();
}

initialize();
