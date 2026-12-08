const token = location.hash.slice(1);
history.replaceState(null, '', location.pathname);
const start = document.getElementById('start-gps');
const stopButton = document.getElementById('stop-gps');
const statusLine = document.getElementById('gps-status');
let watch = null;
let sentAt = 0;
let pending = null;
let heartbeat = null;

function stopSharing(message) {
  if (watch !== null) navigator.geolocation.clearWatch(watch);
  if (heartbeat !== null) clearInterval(heartbeat);
  pending?.abort();
  watch = pending = null;
  heartbeat = null;
  start.disabled = !token;
  stopButton.disabled = true;
  statusLine.textContent = message;
}

if (!token) stopSharing('Open the private driver link from your operator.');

start.addEventListener('click', () => {
  if (!isSecureContext || !navigator.geolocation) {
    statusLine.textContent = 'Open this link using HTTPS on a device with location access.';
    return;
  }
  start.disabled = true;
  stopButton.disabled = false;
  statusLine.textContent = 'Waiting for location permission and a GPS reading…';
  let lastPosition;
  async function send() {
    if (watch === null || pending || !lastPosition || Date.now() - sentAt < 15000) return;
    const { latitude, longitude, accuracy } = lastPosition.coords;
    const observed = lastPosition.timestamp;
    if (Date.now() - observed > 90000) return;
    if (accuracy > 500) {
      statusLine.textContent = 'Waiting for a GPS reading accurate to within 500 metres.';
      return;
    }
    const controller = new AbortController();
    pending = controller;
    sentAt = Date.now();
    try {
      const response = await fetch('/api/live/gps', {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Driver-Token': token },
        body: JSON.stringify({ location: { lat: latitude, lon: longitude }, accuracy_m: accuracy,
          observed_at: observed / 1000 }), signal: AbortSignal.any([controller.signal, AbortSignal.timeout(12000)])
      });
      const data = await response.json();
      if (controller.signal.aborted) return;
      if (response.status === 401) return stopSharing('The driver link expired or is invalid. Ask your operator for a new link.');
      if (!response.ok) throw Error(data.detail);
      statusLine.textContent = data.vehicle + ' · GPS shared at ' + new Date().toLocaleTimeString() + ' · ±' + Math.round(accuracy) + ' m';
    } catch (error) {
      if (!controller.signal.aborted) statusLine.textContent = error.message || 'GPS update could not be saved.';
    } finally {
      if (pending === controller) pending = null;
    }
  }
  const receive = position => {
    if (watch !== watchId) return;
    lastPosition = position;
    send();
  };
  const fail = error => {
    if (watch !== watchId) return;
    if (error.code === 1) stopSharing('Location permission was denied. Allow it in your browser to share GPS.');
    else statusLine.textContent = 'Waiting for a usable GPS signal.';
  };
  const options = { enableHighAccuracy: true, maximumAge: 3000, timeout: 15000 };
  const watchId = navigator.geolocation.watchPosition(receive, fail, options);
  watch = watchId;
  heartbeat = setInterval(() => {
    if (!lastPosition || Date.now() - lastPosition.timestamp > 30000) {
      navigator.geolocation.getCurrentPosition(receive, fail, options);
    }
  }, 30000);
});

stopButton.addEventListener('click', () => stopSharing('GPS sharing is off.'));
window.addEventListener('pagehide', () => { if (watch !== null) stopSharing('GPS sharing is off.'); });
