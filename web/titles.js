/* Display rules for titles: countdowns, countries and where to watch.
   No page access here, so the tests can use it directly. */

/* Whole calendar days from today on this device to a YYYY-MM-DD date. */
function countdown(dateText, now = new Date()) {
  const [y, m, d] = dateText.split('-').map(Number);
  const days = Math.round((Date.UTC(y, m - 1, d) - Date.UTC(now.getFullYear(), now.getMonth(), now.getDate())) / 86400000);
  if (days <= 0) return 'Today';
  return days === 1 ? 'Tomorrow' : `In ${days} days`;
}

function homeRegion(languages) {
  for (const language of languages || []) {
    const region = String(language).match(/-([A-Z]{2})(?:-|$)/);
    if (region) return region[1];
  }
  return 'US';
}

function providerResults(details) {
  return (details['watch/providers'] && details['watch/providers'].results) || {};
}

/* TMDB lists services per country as flatrate, free, ads, rent and buy. */
function watchOptions(details, country) {
  const entry = providerResults(details)[country] || {};
  const groups = [
    ['Subscription', ['flatrate']],
    ['Free', ['free', 'ads']],
    ['Rent', ['rent']],
    ['Buy', ['buy']]
  ].map(([label, kinds]) => {
    const services = new Map();
    kinds.flatMap(kind => entry[kind] || [])
      .sort((a, b) => a.display_priority - b.display_priority)
      .forEach(s => services.set(s.provider_name, { name: s.provider_name, logo: s.logo_path }));
    return { label, services: [...services.values()] };
  }).filter(group => group.services.length > 0);
  const link = String(entry.link || '').startsWith('https://www.themoviedb.org/') ? entry.link : '';
  return { groups, link };
}

/* `always` lists codes to include even when nothing is available there. */
function watchCountries(details, always) {
  const names = new Intl.DisplayNames(['en'], { type: 'region' });
  return [...new Set([...always, ...Object.keys(providerResults(details))])]
    .map(code => ({ code, name: names.of(code) }))
    .sort((a, b) => a.name.localeCompare(b.name));
}

/* The short line under a title. Leaves out anything we don't know. */
function titleFacts(details, mediaType) {
  const { runtime, number_of_seasons: seasons } = details;
  const hours = Math.floor(runtime / 60);
  const minutes = runtime % 60;
  return [
    String(details.release_date || details.first_air_date || details.release_year || '').slice(0, 4),
    mediaType === 'tv' ? 'TV show' : 'Movie',
    runtime ? [hours && `${hours}h`, minutes && `${minutes}m`].filter(Boolean).join(' ') : seasons ? `${seasons} season${seasons === 1 ? '' : 's'}` : '',
    parseFloat(details.vote_average) ? `★ ${parseFloat(details.vote_average).toFixed(1)}` : ''
  ].filter(Boolean);
}

/* TMDB release types: 2 limited cinema, 3 cinema, 4 digital, 5 disc */
function releaseDates(details, country) {
  const results = (details.release_dates && details.release_dates.results) || [];
  const chosen = [country, 'US'].map(code => results.find(r => r.iso_3166_1 === code)).find(Boolean) || results[0];
  if (!chosen) return { country: null, dates: [] };
  const dates = [['In cinemas', 3, 2], ['Digital', 4], ['On disc', 5]].flatMap(([label, ...types]) => {
    const release = types.map(type => chosen.release_dates.find(d => d.type === type)).find(Boolean);
    return release ? [{ label, date: release.release_date.slice(0, 10) }] : [];
  });
  return { country: chosen.iso_3166_1, dates };
}

function nextRelease(details, country, today) {
  const episode = details.next_episode_to_air;
  if (episode && episode.air_date) {
    return { label: `Season ${episode.season_number}, episode ${episode.episode_number}`, date: episode.air_date };
  }
  return releaseDates(details, country).dates.filter(d => d.date >= today).sort((a, b) => a.date.localeCompare(b.date))[0] || null;
}

/* The first few films (most popular first) that aren't out yet, put in date order. */
function openingSoon(results, today, limit = 8) {
  return (results || []).filter(film => film.poster_path && film.release_date >= today)
    .slice(0, limit).sort((a, b) => a.release_date.localeCompare(b.release_date));
}

/* The date of the week-before alert, or nothing if that has already come. */
function weekBefore(release, today) {
  const day = new Date(`${release}T00:00:00Z`);
  day.setUTCDate(day.getUTCDate() - 7);
  const date = day.toISOString().slice(0, 10);
  return date > today ? date : null;
}

if (typeof module !== 'undefined') {
  module.exports = { countdown, homeRegion, watchOptions, watchCountries, titleFacts, releaseDates, nextRelease, openingSoon, weekBefore };
}
