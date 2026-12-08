'use strict';
// Operator actions: approve or reject, build a report, share the device location, field records and users.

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
