'use strict';
// Navigation, roles, the Gemini switch and the signed-in session.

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

/** Fall back to the Overview when a page does not exist, needs a higher role, or is off in this mode. */
function allowedView(name) {
  const hidden = (name === 'field' && config.mock) || (name === 'users' && config.signIn === false);
  return VIEWS[name] && !(VIEW_ROLE[name] && !can(VIEW_ROLE[name])) && !hidden ? name : 'overview';
}

function showView(requested, focus = true) {
  const name = allowedView(requested);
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
