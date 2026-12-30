/* What you've watched, and which episode you're up to. Loaded before app.js. */

/* ---- Rules, without page access so the tests can use them ---- */

/* seen is a list of [season, episode]. Nothing until they've started the show. */
function nextEpisode(details, seen) {
  const furthest = seen.filter(([season]) => season > 0).sort((a, b) => a[0] - b[0] || a[1] - b[1]).at(-1);
  const last = details.last_episode_to_air;
  if (!furthest || !last) return null;
  const later = (a, b) => a[0] - b[0] || a[1] - b[1];
  return (details.seasons || []).filter(s => s.season_number > 0).sort((a, b) => a.season_number - b.season_number)
    .flatMap(s => Array.from({ length: s.episode_count || 0 }, (_, i) => [s.season_number, i + 1]))
    .find(e => later(e, furthest) > 0 && later(e, [last.season_number, last.episode_number]) <= 0) || null;
}

const stillRunning = (details, type) => type === 'tv' && !['Ended', 'Canceled'].includes(details.status);

/* ---- Watched ---- */

let watchedTitles = [];

const isWatched = (id, type) => watchedTitles.some(t => Number(t.tmdb_id) === Number(id) && t.type === type);

async function loadWatched() {
  const res = await apiFetch('/api/watched');
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  watchedTitles = await res.json();
  watchedChanged();
}

function watchedChanged() {
  document.querySelectorAll('[data-watched-id]').forEach(button =>
    button.setAttribute('aria-pressed', isWatched(button.dataset.watchedId, button.dataset.watchedType)));
  // No need to hide what happens in something they've seen
  document.querySelectorAll('[data-spoiler]').forEach(cover => {
    const [type, id] = cover.dataset.spoiler.split('-');
    if (isWatched(id, type)) showSpoiler.call(cover);
  });
  if (currentWatchlistView === 'watched') renderWatchlist();
  keepOfflineCopy();
}

/* keep: a show that may come back stays on the list, for its next season */
async function toggleWatched(item, keep) {
  const id = Number(item.tmdb_id);
  const on = !isWatched(id, item.type);
  const before = watchedTitles;
  watchedTitles = on ? [item, ...before] : before.filter(t => !(Number(t.tmdb_id) === id && t.type === item.type));
  watchedChanged();
  try {
    await postJson('/api/watched', { item, on, keep });
  } catch (e) {
    console.error('Saving watched failed:', e);
    watchedTitles = before;
    watchedChanged();
    return showError("Couldn't save that. Check your connection and try again.");
  }
  if (item.type === 'tv') Promise.all([loadEpisodes(id), loadKeepWatching()]).catch(() => {});
  if (!on) return;
  if (!keep && isSaved(id)) {
    watchlist = watchlist.filter(i => Number(i.tmdb_id) !== id);
    watchlistChanged();
    loadUpcoming();
  }
  openComposer({ id, type: item.type, title: item.title, poster_path: item.poster_path || '' }, 'How was it?');
}

/* ---- Spoilers ---- */

function spoilerCover(text, title) {
  return `<button type="button" class="spoiler" data-spoiler="${escapeHtml(title.type)}-${Number(title.tmdb_id)}" ${actionAttrs('showSpoiler')}>
    <span class="spoiler-text" aria-hidden="true">${escapeHtml(text)}</span><span class="spoiler-label">Spoiler. Tap to read</span></button>`;
}

function showSpoiler() {
  const text = Object.assign(document.createElement('p'), { className: 'post-text', textContent: this.querySelector('.spoiler-text').textContent });
  this.replaceWith(text);
}

/* ---- Episodes ---- */

let episodesSeen = []; // [season, episode] of the show on screen

function episodesSection(details, mediaType) {
  const seasons = (details.seasons || []).filter(s => s.season_number > 0 && s.episode_count);
  if (mediaType !== 'tv' || !seasons.length) return '';
  return `
    <details id="episodesSection" class="more-details">
      <summary>Episodes<span id="nextEpisode" class="summary-note"></span></summary>
      ${seasons.map(s => `
        <details class="season" data-season="${Number(s.season_number)}" data-count="${Number(s.episode_count)}">
          <summary>${escapeHtml(s.name || `Season ${s.season_number}`)}<span class="summary-note"></span></summary>
          <div></div>
        </details>`).join('')}
    </details>`;
}

/* Opening a season for the first time fetches its episodes. */
function watchSeasons() {
  document.querySelectorAll('.season').forEach(box => box.addEventListener('toggle', () => { if (box.open) loadSeason(box); }));
}

async function loadEpisodes(id) {
  const res = await apiFetch(`/api/episodes?tmdb_id=${Number(id)}`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const seen = await res.json();
  if (!currentDetailsContext || currentDetailsContext.id !== Number(id)) return;
  episodesSeen = seen;
  showEpisodesSeen();
}

const hasSeen = (season, episode) => episodesSeen.some(([s, e]) => s === season && e === episode);

function showEpisodesSeen() {
  const next = nextEpisode(currentDetailsContext.details, episodesSeen);
  const note = document.getElementById('nextEpisode');
  if (note) note.textContent = next ? `Next: season ${next[0]}, episode ${next[1]}` : '';
  document.querySelectorAll('.season').forEach(box => {
    const season = Number(box.dataset.season);
    const seen = episodesSeen.filter(([s]) => s === season).length;
    box.querySelector('.summary-note').textContent = seen ? `${seen} of ${box.dataset.count}` : '';
    const boxes = [...box.querySelectorAll('input:not([disabled])')];
    boxes.forEach(input => { input.checked = hasSeen(season, Number(input.value)); });
    const all = box.querySelector('.link-btn');
    if (all) all.textContent = boxes.every(input => input.checked) ? 'Untick all' : 'Tick all';
  });
}

async function loadSeason(box) {
  const list = box.querySelector('div');
  if (list.querySelector('input')) return;
  const season = Number(box.dataset.season);
  list.innerHTML = skeleton('alert', 3);
  try {
    const res = await fetch(`/api/season?id=${currentDetailsContext.id}&season=${season}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const { episodes = [] } = await res.json();
    const today = todayHere();
    const out = (e) => e.air_date && e.air_date <= today;
    list.innerHTML = (episodes.some(out) ? `<button type="button" class="link-btn" ${actionAttrs('tickSeason', season)}>Tick all</button>` : '')
      + episodes.map(e => `
        <label class="episode">
          <input type="checkbox" value="${Number(e.episode_number)}" data-episode="${season}"${out(e) ? '' : ' disabled'}>
          <span>${Number(e.episode_number)}. ${escapeHtml(e.name)}${out(e) ? '' : `<small>${e.air_date ? longDate(e.air_date) : 'No date yet'}</small>`}</span>
        </label>`).join('');
    showEpisodesSeen();
  } catch (e) {
    console.error('Loading a season failed:', e);
    list.innerHTML = '<p class="quiet">Couldn\'t load the episodes. Close this and open it again.</p>';
  }
}

function tickSeason(season) {
  const boxes = [...document.querySelectorAll(`[data-episode="${Number(season)}"]:not([disabled])`)];
  return setEpisodes(currentDetailsContext.id, season, boxes.map(b => Number(b.value)), !boxes.every(b => b.checked));
}

async function setEpisodes(id, season, episodes, on) {
  const here = detailsOpen() && currentDetailsContext && currentDetailsContext.id === Number(id) && currentDetailsContext.mediaType === 'tv';
  const before = episodesSeen;
  if (here) {
    episodesSeen = before.filter(([s, e]) => s !== season || !episodes.includes(e)).concat(on ? episodes.map(e => [season, e]) : []);
    showEpisodesSeen();
  }
  try {
    await postJson('/api/episodes', { tmdb_id: id, season, episodes, on });
    if (here && on && !before.length && !isSaved(id)) {
      showNotice('Save the show to hear about new episodes', { actionLabel: 'Save', onAction: () => document.getElementById('detailsSaveBtn').click() });
    }
    await loadKeepWatching();
  } catch (e) {
    console.error('Saving episodes failed:', e);
    if (here) {
      episodesSeen = before;
      showEpisodesSeen();
    }
    showError("Couldn't save that. Check your connection and try again.");
  }
}

if (typeof document !== 'undefined') document.addEventListener('change', (e) => {
  if (e.target.matches('[data-episode]')) setEpisodes(currentDetailsContext.id, Number(e.target.dataset.episode), [Number(e.target.value)], e.target.checked);
});

/* ---- Keep watching: on the watchlist screen ---- */

let keepWatching = [];

async function loadKeepWatching() {
  const res = await apiFetch('/api/keep-watching');
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  keepWatching = await res.json();
  drawKeepWatching();
}

function drawKeepWatching() {
  const section = document.getElementById('keepWatching');
  section.hidden = !keepWatching.length || !['all', 'tv'].includes(currentWatchlistView);
  document.getElementById('keepWatchingList').innerHTML = keepWatching.map(show => {
    const poster = tmdbImage(show.poster_path, 'w185');
    const title = escapeHtml(show.title);
    return `
      <li>
        <button type="button" class="upcoming-item" ${actionAttrs('openDetailsPage', show.tmdb_id, 'tv')}>
          ${poster ? `<img src="${poster}" alt="" loading="lazy">` : '<span class="upcoming-no-poster"></span>'}
          <span class="upcoming-text"><span class="upcoming-title">${title}</span><span class="upcoming-label">Season ${Number(show.season)}, episode ${Number(show.episode)}</span></span>
        </button>
        <button type="button" class="icon-btn" aria-label="Watched this episode of ${title}" title="Watched it" ${actionAttrs('setEpisodes', show.tmdb_id, show.season, [show.episode], true)}>${rowIcon('check')}</button>
      </li>`;
  }).join('');
}

if (typeof module !== 'undefined') {
  module.exports = { nextEpisode, stillRunning };
}
