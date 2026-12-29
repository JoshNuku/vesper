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

test('titleFacts keeps to what is known', () => {
  assert.deepEqual(t.titleFacts({ release_date: '1999-03-30', runtime: 136, vote_average: 8.23 }, 'movie'), ['1999', 'Movie', '2h 16m', '★ 8.2']);
  assert.deepEqual(t.titleFacts({ first_air_date: '2008-01-20', number_of_seasons: 1 }, 'tv'), ['2008', 'TV show', '1 season']);
  assert.deepEqual(t.titleFacts({ runtime: 45, vote_average: 0 }, 'movie'), ['Movie', '45m']);
  assert.deepEqual(t.titleFacts({}, 'movie'), ['Movie']);
});

const film = { release_dates: { results: [
  { iso_3166_1: 'US', release_dates: [{ type: 3, release_date: '2026-12-01T00:00:00.000Z' }, { type: 4, release_date: '2027-01-05T00:00:00.000Z' }] },
  { iso_3166_1: 'GB', release_dates: [{ type: 2, release_date: '2026-12-10T00:00:00.000Z' }] }
] } };

test('releaseDates uses the chosen country, then the US, then any', () => {
  assert.deepEqual(t.releaseDates(film, 'GB'), { country: 'GB', dates: [{ label: 'In cinemas', date: '2026-12-10' }] });
  assert.equal(t.releaseDates(film, 'GH').country, 'US');
  assert.deepEqual(t.releaseDates(film, 'US').dates.map(d => d.label), ['In cinemas', 'Digital']);
  assert.deepEqual(t.releaseDates({}, 'US'), { country: null, dates: [] });
});

test('nextRelease is the next episode or the next date still ahead', () => {
  assert.deepEqual(t.nextRelease(film, 'US', '2026-12-29'), { label: 'Digital', date: '2027-01-05' });
  assert.equal(t.nextRelease(film, 'GB', '2026-12-29'), null);
  assert.deepEqual(t.nextRelease({ next_episode_to_air: { season_number: 2, episode_number: 3, air_date: '2027-01-01' } }, 'US', '2026-12-29'), { label: 'Season 2, episode 3', date: '2027-01-01' });
  assert.equal(t.nextRelease({ next_episode_to_air: { season_number: 2, episode_number: 3, air_date: null } }, 'US', '2026-12-29'), null);
});

test('openingSoon takes the most popular films still to come, soonest first', () => {
  const film = (id, release_date, poster_path = '/p.jpg') => ({ id, title: `F${id}`, release_date, poster_path });
  const list = [film(1, '2027-02-01'), film(2, '2026-12-28'), film(3, '2026-12-29'), film(4, '2027-01-01', null), film(5, ''), film(6, '2027-01-10')];
  assert.deepEqual(t.openingSoon(list, '2026-12-29').map(f => f.id), [3, 6, 1]);
  assert.deepEqual(t.openingSoon(list, '2026-12-29', 2).map(f => f.id), [3, 1]);
  assert.deepEqual(t.openingSoon(undefined, '2026-12-29'), []);
});

test('weekBefore is seven days earlier, or null once that has come', () => {
  assert.equal(t.weekBefore('2027-01-06', '2026-12-29'), '2026-12-30');
  assert.equal(t.weekBefore('2027-01-05', '2026-12-29'), null);
  assert.equal(t.weekBefore('2026-12-31', '2026-12-29'), null);
});
