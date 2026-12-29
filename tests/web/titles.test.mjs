import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const t = createRequire(import.meta.url)('../../web/titles.js');

test('countdown counts whole calendar days on this device', () => {
  const lateEvening = new Date(2030, 0, 1, 23, 59);
  assert.equal(t.countdown('2030-01-01', lateEvening), 'Today');
  assert.equal(t.countdown('2030-01-02', lateEvening), 'Tomorrow');
  assert.equal(t.countdown('2030-01-06', lateEvening), 'In 5 days');
  assert.equal(t.countdown('2029-12-31', lateEvening), 'Today');
  assert.equal(t.countdown('2030-04-01', new Date(2030, 2, 30, 0, 1)), 'In 2 days');
});

test('homeRegion reads the country from the language list', () => {
  assert.equal(t.homeRegion(['en', 'en-GH']), 'GH');
  assert.equal(t.homeRegion(['zh-Hant-TW']), 'TW');
  assert.equal(t.homeRegion(['en']), 'US');
  assert.equal(t.homeRegion([]), 'US');
});

const p = (name, order = 1) => ({ provider_name: name, logo_path: '/l.png', display_priority: order });
const details = { 'watch/providers': { results: {
  US: { link: 'https://www.themoviedb.org/movie/1/watch?locale=US', flatrate: [p('B', 2), p('A', 1)], ads: [p('Tubi')], buy: [p('Shop')] },
  GB: { link: 'javascript:alert(1)', rent: [p('Rent')] }
} } };

test('watchOptions groups services in a useful order', () => {
  const us = t.watchOptions(details, 'US');
  assert.deepEqual(us.groups.map(g => [g.label, g.services.map(s => s.name)]),
    [['Subscription', ['A', 'B']], ['Free', ['Tubi']], ['Buy', ['Shop']]]);
  assert.equal(us.link, 'https://www.themoviedb.org/movie/1/watch?locale=US');
});

test('watchOptions handles nothing listed and unsafe links', () => {
  assert.deepEqual(t.watchOptions(details, 'GH'), { groups: [], link: '' });
  assert.deepEqual(t.watchOptions({}, 'US'), { groups: [], link: '' });
  assert.equal(t.watchOptions(details, 'GB').link, '');
});

test('a service that is both free and ad-supported appears once', () => {
  const d = { 'watch/providers': { results: { US: { free: [p('Tubi')], ads: [p('Tubi')] } } } };
  assert.deepEqual(t.watchOptions(d, 'US').groups[0].services.length, 1);
});

test('watchCountries always includes the chosen and home countries, sorted by name', () => {
  assert.deepEqual(t.watchCountries(details, ['US', 'GH']).map(c => c.code), ['GH', 'GB', 'US']);
  assert.equal(t.watchCountries(details, ['US', 'GH'])[0].name, 'Ghana');
});

test('titleFromUrl accepts only movie or tv with a number', () => {
  assert.deepEqual(t.titleFromUrl('?title=tv-5'), { type: 'tv', id: 5 });
  for (const bad of ['', '?title=x-5', '?title=tv-5x', '?title=tv-']) assert.equal(t.titleFromUrl(bad), null);
});
