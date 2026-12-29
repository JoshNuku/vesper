import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const { pushState, pushRow, timeAgo, placeFromUrl } = createRequire(import.meta.url)('../../web/notify.js');

const phone = { supported: true, isIos: false, installed: false, permission: 'default', subscribed: false };

test('pushState says what the person can do on this device', () => {
  assert.equal(pushState(phone), 'off');
  assert.equal(pushState({ ...phone, permission: 'granted', subscribed: true }), 'on');
  assert.equal(pushState({ ...phone, permission: 'granted' }), 'off');
  assert.equal(pushState({ ...phone, permission: 'denied', subscribed: true }), 'blocked');
  assert.equal(pushState({ ...phone, supported: false }), 'unsupported');
  assert.equal(pushState({ ...phone, supported: false, isIos: true }), 'install-first');
  assert.equal(pushState({ ...phone, supported: false, isIos: true, installed: true }), 'unsupported');
});

test('pushRow is a switch only where notifications can be switched', () => {
  assert.match(pushRow('on'), /type="checkbox"[^>]* checked/);
  assert.match(pushRow('off'), /type="checkbox"/);
  assert.doesNotMatch(pushRow('off'), / checked/);
  for (const state of ['blocked', 'install-first', 'unsupported']) assert.doesNotMatch(pushRow(state), /checkbox/);
});

test('pushRow offers a test alert only in Settings, once they are on', () => {
  assert.match(pushRow('on', true), /sendTestNotification/);
  assert.doesNotMatch(pushRow('off', true), /sendTestNotification/);
  assert.doesNotMatch(pushRow('on'), /sendTestNotification/);
});

test('timeAgo', () => {
  const now = new Date('2026-12-29T12:00:00Z');
  const ago = (iso) => timeAgo(iso, now);
  assert.equal(ago('2026-12-29T11:59:40Z'), 'Just now');
  assert.equal(ago('2026-12-29T12:03:00Z'), 'Just now');
  assert.equal(ago('2026-12-29T11:59:00Z'), '1 minute ago');
  assert.equal(ago('2026-12-29T09:00:00Z'), '3 hours ago');
  assert.equal(ago('2026-12-28T11:00:00Z'), 'Yesterday');
  assert.equal(ago('2026-12-24T12:00:00Z'), '5 days ago');
  assert.equal(ago('nonsense'), '');
});

test('placeFromUrl opens only places inside Vesper', () => {
  assert.deepEqual(placeFromUrl('/?title=tv-12'), { title: { type: 'tv', id: 12 } });
  assert.deepEqual(placeFromUrl('/?tab=friends'), { tab: 'social' });
  assert.deepEqual(placeFromUrl('/?tab=notifications'), { tab: 'inbox' });
  for (const url of ['/', '/?tab=constructor', 'https://evil.test/?tab=friends', 'javascript:alert(1)', '//evil.test/?tab=friends', null]) {
    assert.equal(placeFromUrl(url), null, String(url));
  }
});
