/* Helpers for putting untrusted text on the page and calling the API.
   Loaded before app.js; also used directly by the tests. */

function escapeHtml(value) {
  if (value === null || value === undefined) return '';
  return String(value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

/* Attributes for a button handled by the ACTIONS table in app.js. Arguments
   travel as data, so a name or title can never become code. */
function actionAttrs(name, ...args) {
  return `data-action="${escapeHtml(name)}" data-args="${escapeHtml(JSON.stringify(args))}"`;
}

function safeImageUrl(value, fallback) {
  try {
    const url = new URL(value);
    if (url.protocol === 'https:' || url.protocol === 'http:') return escapeHtml(url.href);
  } catch (_) {}
  return fallback;
}

function tmdbImage(path, size) {
  return /^\/[\w-]+\.\w+$/.test(path || '') ? `https://image.tmdb.org/t/p/${size}${path}` : '';
}

let tokenProvider = async () => null;

function setTokenProvider(provider) {
  tokenProvider = provider;
}

/* fetch() with the user's sign-in token. Tokens last an hour, so a 401 gets
   one retry with a fresh one. */
async function apiFetch(path, options = {}, send = (url, init) => fetch(url, init)) {
  const attempt = async (forceRefresh) => {
    const token = await tokenProvider(forceRefresh);
    return send(path, { ...options, headers: { ...options.headers, Authorization: `Bearer ${token || ''}` } });
  };
  const res = await attempt(false);
  return res.status === 401 ? attempt(true) : res;
}

/* UTC time from the API -> value for <input type="datetime-local">. */
function toLocalInput(iso) {
  const d = new Date(iso);
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/* ntfy topics work like passwords, so new ones must be unguessable. */
function randomTopic() {
  const bytes = crypto.getRandomValues(new Uint8Array(18));
  return 'vesper-' + btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_');
}

if (typeof module !== 'undefined') {
  module.exports = { escapeHtml, actionAttrs, safeImageUrl, tmdbImage, setTokenProvider, apiFetch, toLocalInput, randomTopic };
}
