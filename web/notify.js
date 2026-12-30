/* Notifications, the inbox and installing Vesper. Loaded before app.js. */

/* ---- Rules, without page access so the tests can use them ---- */

function pushState({ supported, isIos, installed, permission, subscribed }) {
  if (!supported) return isIos && !installed ? 'install-first' : 'unsupported';
  if (permission === 'denied') return 'blocked';
  return permission === 'granted' && subscribed ? 'on' : 'off';
}

function timeAgo(iso, now = new Date()) {
  const minutes = Math.floor((now - new Date(iso)) / 60000);
  if (Number.isNaN(minutes)) return '';
  if (minutes < 1) return 'Just now';
  const say = (n, unit) => `${n} ${unit}${n === 1 ? '' : 's'} ago`;
  if (minutes < 60) return say(minutes, 'minute');
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return say(hours, 'hour');
  const days = Math.floor(hours / 24);
  if (days === 1) return 'Yesterday';
  return days < 30 ? say(days, 'day') : new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

/* Links in notifications look like /?title=tv-12 or /?tab=friends. */
function placeFromUrl(url) {
  if (!/^\/(\?|$)/.test(url || '')) return null;
  const params = new URLSearchParams(url.slice(2));
  const title = (params.get('title') || '').match(/^(movie|tv)-(\d{1,12})$/);
  if (title) return { title: { type: title[1], id: Number(title[2]) } };
  const tabs = new Map([['home', 'home'], ['watchlist', 'watchlist'], ['discover', 'search'], ['friends', 'social'], ['notifications', 'inbox']]);
  const tab = tabs.get(params.get('tab'));
  return tab ? { tab } : null;
}

/* ---- This device ---- */

const isInstalled = () => matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
const pushSupported = () => 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;

async function currentSubscription() {
  if (!pushSupported()) return null;
  const worker = await navigator.serviceWorker.getRegistration();
  return worker ? worker.pushManager.getSubscription() : null;
}

async function devicePushState() {
  return pushState({
    supported: pushSupported(),
    isIos: /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1),
    installed: isInstalled(),
    permission: 'Notification' in window ? Notification.permission : 'default',
    subscribed: Boolean(await currentSubscription())
  });
}

async function postJson(path, body) {
  const res = await apiFetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || `HTTP ${res.status}`);
  return res.json();
}

const toBase64Url = (buffer) => btoa(String.fromCharCode(...new Uint8Array(buffer))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
const fromBase64Url = (text) => Uint8Array.from(atob(text.replace(/-/g, '+').replace(/_/g, '/')), ch => ch.charCodeAt(0));

/* Tell the server about this device. Starts afresh if the server's key changed. */
async function subscribeDevice() {
  const res = await apiFetch('/api/push/key');
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const { key } = await res.json();
  const worker = await navigator.serviceWorker.ready;
  let subscription = await worker.pushManager.getSubscription();
  if (subscription && toBase64Url(subscription.options.applicationServerKey) !== key) {
    await subscription.unsubscribe();
    subscription = null;
  }
  const isNew = !subscription;
  subscription ||= await worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: fromBase64Url(key) });
  try {
    await postJson('/api/push/subscribe', subscription.toJSON());
  } catch (e) {
    if (isNew) await subscription.unsubscribe(); // or it would look on but stay silent
    throw e;
  }
}

async function turnOnNotifications() {
  try {
    // Must be the first thing after the tap, or some browsers refuse to ask
    if (await Notification.requestPermission() === 'granted') {
      await subscribeDevice();
      showNotice('Notifications are on for this device');
    }
  } catch (e) {
    console.error('Could not turn on notifications:', e);
    showError("Couldn't turn on notifications. Check your connection and try again.");
  }
  await showPushState();
}

async function turnOffNotifications() {
  const subscription = await currentSubscription().catch(() => null);
  if (subscription) {
    // Unsubscribing here is what stops them, even if the server can't be told
    await subscription.unsubscribe().catch(() => {});
    await postJson('/api/push/unsubscribe', { endpoint: subscription.endpoint }).catch(() => {});
  }
  await showPushState();
}

/* After signing in: make sure the server still knows a device that was on. */
async function keepSubscription() {
  if (await devicePushState() === 'on') await subscribeDevice();
}

async function sendTestNotification() {
  try {
    await postJson('/api/push/test', {});
  } catch (e) {
    showError(e.message);
  }
}

const PUSH_COPY = {
  on: ['Notifications', 'On for this device'],
  off: ['Notifications', 'Hear when your films are out'],
  blocked: ['Notifications are blocked', "Allow them in your browser's settings for this site"],
  'install-first': ['Add Vesper to your Home Screen', 'Tap Share, then Add to Home Screen, to get notifications'],
  unsupported: ["This browser can't show notifications", 'Your alerts are still kept under the bell']
};

const rowIcon = (name) => `<svg class="icon" aria-hidden="true"><use href="#i-${name}"/></svg>`;

/* One line: a switch where this device can turn notifications on, or why not. */
function pushRow(state, withTest = false) {
  const [title, text] = PUSH_COPY[state];
  const words = `${rowIcon('bell')}<span class="setting-text"><strong>${title}</strong><small>${text}</small></span>`;
  if (state !== 'on' && state !== 'off') return `<div class="setting-row">${words}</div>`;
  return `
    <label class="setting-row">${words}
      <span class="switch-control"><input type="checkbox" role="switch" onchange="this.checked ? turnOnNotifications() : turnOffNotifications()"${state === 'on' ? ' checked' : ''}><span class="switch-slider"></span></span>
    </label>
    ${state === 'on' && withTest ? `<button type="button" class="setting-row" onclick="sendTestNotification()">${rowIcon('send')}<span class="setting-text"><strong>Send a test</strong></span></button>` : ''}`;
}

/* Fills every [data-push] box: Settings, the welcome screen and the inbox. */
async function showPushState() {
  const state = await devicePushState();
  document.querySelectorAll('[data-push]').forEach(box => {
    const hadFocus = box.contains(document.activeElement);
    box.hidden = box.dataset.push === 'unless-on' && state === 'on';
    box.innerHTML = pushRow(state, box.dataset.push === 'settings');
    if (hadFocus) box.querySelector('input')?.focus();
  });
}

/* ---- Inbox ---- */

let inbox = { items: [], unread: 0 };

function showUnread() {
  const count = document.getElementById('unreadCount');
  count.hidden = inbox.unread === 0;
  count.textContent = inbox.unread > 9 ? '9+' : inbox.unread;
  document.getElementById('bellBtn').setAttribute('aria-label', inbox.unread ? `Notifications, ${inbox.unread} new` : 'Notifications');
  if (navigator.setAppBadge) navigator.setAppBadge(inbox.unread).catch(() => {});
}

async function loadInbox() {
  const res = await apiFetch('/api/notifications');
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  inbox = await res.json();
  showUnread();
}

async function openInbox() {
  const list = document.getElementById('inboxList');
  showLoading(list, 'alert', 5, '.inbox-item');
  showPushState();
  try {
    await loadInbox();
  } catch (e) {
    list.innerHTML = `<div class="empty-state"><p>Couldn't load your notifications. Check your connection and try again.</p></div>`;
    return;
  }
  list.innerHTML = inbox.items.length ? inbox.items.map(n => `
    <button type="button" class="inbox-item${n.is_read ? '' : ' is-new'}" ${actionAttrs('openPlace', n.url)}>
      <span class="inbox-title">${escapeHtml(n.title)}</span>
      <span class="inbox-body">${escapeHtml(n.body)}</span>
      <span class="inbox-time">${n.is_read ? '' : '<span class="visually-hidden">New. </span>'}${timeAgo(n.created_at)}</span>
    </button>`).join('')
    : '<div class="empty-state"><p>Nothing yet. Release alerts, reminders and replies from friends will be kept here.</p></div>';
  if (inbox.unread) {
    try {
      await postJson('/api/notifications/read', { up_to: inbox.items[0].id });
      inbox.unread = 0;
      showUnread();
    } catch (e) {
      console.warn('Could not mark notifications as read:', e);
    }
  }
}

/* ---- Installing ---- */

let installPrompt = null;

function showInstallRow() {
  const row = document.getElementById('installRow');
  if (row) row.hidden = !installPrompt;
}

async function installVesper() {
  if (!installPrompt) return;
  installPrompt.prompt();
  await installPrompt.userChoice;
  installPrompt = null; // a prompt can only be used once
  showInstallRow();
}

if (typeof window !== 'undefined') {
  window.addEventListener('beforeinstallprompt', (e) => {
    e.preventDefault();
    installPrompt = e;
    showInstallRow();
  });
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/sw.js').catch(e => console.warn('Offline mode unavailable:', e));
    navigator.serviceWorker.addEventListener('message', ({ data }) => {
      if (!currentUser) return;
      if (data.type === 'open') openPlace(data.url);
      else if (data.type === 'alert') (activeTab === 'inbox' ? openInbox() : loadInbox().catch(() => {}));
    });
  }
}

if (typeof module !== 'undefined') {
  module.exports = { pushState, pushRow, timeAgo, placeFromUrl };
}
