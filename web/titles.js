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

/* Notifications link to /?title=tv-123. */
function titleFromUrl(search) {
  const match = (new URLSearchParams(search).get('title') || '').match(/^(movie|tv)-(\d{1,12})$/);
  return match ? { type: match[1], id: Number(match[2]) } : null;
}

if (typeof module !== 'undefined') {
  module.exports = { countdown, homeRegion, watchOptions, watchCountries, titleFromUrl };
}
