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
  return /^\/images\/avatars\/\w+\.svg$/.test(value || '') ? value : fallback;
}

const AVATARS = ['popcorn', 'ghost', 'robot', 'alien', 'cat', 'vampire', 'astronaut', 'cyclops', 'mummy', 'ninja', 'pumpkin', 'skull'];

/* For people who never chose one: always the same picture for the same person. */
function defaultAvatar(seed) {
  let sum = 0;
  for (const letter of String(seed)) sum = (sum * 31 + letter.codePointAt(0)) % 9973;
  return `/images/avatars/${AVATARS[sum % AVATARS.length]}.svg`;
}

function tmdbImage(path, size) {
  return /^\/[\w-]+\.\w+$/.test(path || '') ? `https://image.tmdb.org/t/p/${size}${path}` : '';
}

let signIn = { token: () => null, onRefused: () => {} };

function setSignIn(token, onRefused) {
  signIn = { token, onRefused };
}

/* fetch() with the user's sign-in token. */
async function apiFetch(path, options = {}, send = (url, init) => fetch(url, init)) {
  const token = signIn.token();
  const res = await send(path, { ...options, headers: { ...options.headers, Authorization: `Bearer ${token || ''}` } });
  // Several requests can fail together; only the first still finds the token in use
  if (res.status === 401 && token && signIn.token() === token) signIn.onRefused();
  return res;
}

/* UTC time from the API -> value for <input type="datetime-local">. */
function toLocalInput(iso) {
  const d = new Date(iso);
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

if (typeof module !== 'undefined') {
  module.exports = { escapeHtml, actionAttrs, safeImageUrl, AVATARS, defaultAvatar, tmdbImage, setSignIn, apiFetch, toLocalInput };
}
