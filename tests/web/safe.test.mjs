import { existsSync } from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const safe = createRequire(import.meta.url)('../../web/safe.js');

test('escapeHtml covers every character that can end text or an attribute', () => {
  assert.equal(safe.escapeHtml("O'Brien"), 'O&#39;Brien');
  assert.equal(safe.escapeHtml('<b a="1">&'), '&lt;b a=&quot;1&quot;&gt;&amp;');
  assert.equal(safe.escapeHtml(null), '');
  assert.equal(safe.escapeHtml(0), '0');
});

test('actionAttrs carries hostile text as inert data', () => {
  const name = `O'Brien"><img src=x onerror=alert(1)>`;
  const attrs = safe.actionAttrs('viewFriendWishlist', 'u1', name);
  const m = attrs.match(/^data-action="viewFriendWishlist" data-args="([^"<>]*)"$/);
  assert.ok(m, attrs);
  const decoded = m[1].replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&');
  assert.deepEqual(JSON.parse(decoded), ['u1', name]);
});

test('safeImageUrl allows only http(s) and escapes the result', () => {
  assert.equal(safe.safeImageUrl('https://x.test/a.png', 'F'), 'https://x.test/a.png');
  for (const bad of ['javascript:alert(1)', 'data:text/html,x', '', null, 'not a url']) {
    assert.equal(safe.safeImageUrl(bad, 'F'), 'F');
  }
  assert.ok(!/["'<>]/.test(safe.safeImageUrl(`https://x.test/a"onerror='alert(1)'<`, 'F')));
});

test('tmdbImage accepts only TMDB file paths', () => {
  assert.equal(safe.tmdbImage('/abC1-_.jpg', 'w500'), 'https://image.tmdb.org/t/p/w500/abC1-_.jpg');
  for (const bad of ['/a.jpg" onerror="alert(1)', '/../x', 'https://evil.test/a.jpg', '', null, "/a.jpg')"]) {
    assert.equal(safe.tmdbImage(bad, 'w500'), '');
  }
});

test('apiFetch sends the token and keeps other headers', async () => {
  const calls = [];
  safe.setSignIn(() => 'tok', () => assert.fail('was not refused'));
  const res = await safe.apiFetch('/api/x', { method: 'POST', headers: { A: 'b' } }, async (u, o) => { calls.push([u, o]); return { status: 200 }; });
  assert.equal(res.status, 200);
  assert.deepEqual(calls, [['/api/x', { method: 'POST', headers: { A: 'b', Authorization: 'Bearer tok' } }]]);
});

test('apiFetch says so once when the sign-in is refused', async () => {
  let refused = 0;
  safe.setSignIn(() => 'old', () => { refused++; });
  assert.equal((await safe.apiFetch('/api/x', {}, async () => ({ status: 401 }))).status, 401);
  assert.equal(refused, 1);
});

test('avatars: ours are allowed, and everyone gets the same one each time', () => {
  assert.equal(safe.safeImageUrl('/images/avatars/ghost.svg', 'F'), '/images/avatars/ghost.svg');
  for (const bad of ['/images/avatars/../x.svg', '/images/avatars/"x.svg', '//evil.test/a.svg']) assert.equal(safe.safeImageUrl(bad, 'F'), 'F');
  assert.equal(safe.defaultAvatar('u1'), safe.defaultAvatar('u1'));
  for (const seed of ['', 'u1', undefined, 'é<']) assert.ok(existsSync(new URL('../../web' + safe.defaultAvatar(seed), import.meta.url)));
  for (const name of safe.AVATARS) assert.ok(existsSync(new URL(`../../web/images/avatars/${name}.svg`, import.meta.url)), name);
});

test('toLocalInput round-trips through a datetime-local field', () => {
  const iso = '2030-06-01T18:30:00Z';
  const local = safe.toLocalInput(iso);
  assert.match(local, /^\d{4}-\d\d-\d\dT\d\d:\d\d$/);
  assert.equal(new Date(local).getTime(), new Date(iso).getTime());
});
