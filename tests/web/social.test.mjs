import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const load = createRequire(import.meta.url);
const { placeFromUrl, shouldAskToInstall, installSteps } = load('../../web/notify.js');
const { nextEpisode, stillRunning } = load('../../web/watched.js');
const { togetherLine } = load('../../web/social.js');

test('shared links, invites and people have their own addresses', () => {
  assert.deepEqual(placeFromUrl('/t/movie-603'), { title: { type: 'movie', id: 603 } });
  assert.deepEqual(placeFromUrl('/join/aB3_x-9'), { invite: 'aB3_x-9' });
  assert.deepEqual(placeFromUrl('/?person=ann-1'), { person: 'ann-1' });
  assert.deepEqual(placeFromUrl('/?tab=admin'), { tab: 'admin' });
  for (const bad of ['/t/book-1', '/join/', '/join/a/b', '/join/<x>', '/?person=', '/?person=a%22b', 'https://x.test/join/abc']) assert.equal(placeFromUrl(bad), null, bad);
});

test('phones are asked to install three times at most, two weeks apart', () => {
  const day = 86400000;
  const now = 100 * day;
  const ask = (asked, more = {}) => shouldAskToInstall({ phone: true, installed: false, asked, now, ...more });
  assert.equal(ask(null), true);
  assert.equal(ask({ times: 1, at: now - 13 * day }), false);
  assert.equal(ask({ times: 1, at: now - 15 * day }), true);
  assert.equal(ask({ times: 3, at: 0 }), false);
  assert.equal(ask(null, { phone: false }), false);
  assert.equal(ask(null, { installed: true }), false);
});

test('install steps fit the phone', () => {
  assert.match(installSteps({ ios: false, canPrompt: true }), /<button[^>]*installVesper/);
  assert.match(installSteps({ ios: true, canPrompt: false }), /Add to Home Screen/);
  assert.doesNotMatch(installSteps({ ios: true, canPrompt: false }), /<button/);
  assert.match(installSteps({ ios: false, canPrompt: false }), /menu/);
});

const show = { status: 'Returning Series', last_episode_to_air: { season_number: 2, episode_number: 2 },
  seasons: [{ season_number: 0, episode_count: 9 }, { season_number: 1, episode_count: 3 }, { season_number: 2, episode_count: 5 }] };

test('the next episode is the one after the furthest seen', () => {
  const next = (...seen) => nextEpisode(show, seen);
  assert.deepEqual(next([1, 1]), [1, 2]);
  assert.deepEqual(next([1, 3]), [2, 1]);
  assert.equal(next([2, 2]), null); // not out yet
  assert.equal(next(), null); // not started
  assert.equal(nextEpisode({}, [[1, 1]]), null);
});

test('a show that may come back stays on the list once watched', () => {
  assert.equal(stillRunning(show, 'tv'), true);
  assert.equal(stillRunning({ status: 'Ended' }, 'tv'), false);
  assert.equal(stillRunning({ status: 'Canceled' }, 'tv'), false);
  assert.equal(stillRunning({ status: 'Released' }, 'movie'), false);
});

test('one line says who else is in', () => {
  const friend = (display_name, saved, plan = null) => ({ display_name, saved, plan });
  assert.equal(togetherLine([friend('ann', false)]), 'Ask a friend');
  assert.equal(togetherLine([friend('ann', true), friend('bob', false)]), 'ann saved this too');
  assert.equal(togetherLine([friend('ann', true), friend('bob', true), friend('cat', true)]), 'ann and 2 others saved this too');
  assert.equal(togetherLine([friend('ann', true, 'received'), friend('bob', true, 'yes')]), 'ann wants to watch this with you');
  assert.equal(togetherLine([friend('ann', true, 'yes'), friend('bob', false, 'yes')]), "You're watching with ann and bob");
  assert.equal(togetherLine([friend('ann', false, 'sent')]), 'You asked ann');
});
