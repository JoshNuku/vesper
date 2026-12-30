// Global Application State
let watchlist = [];
let currentUser = null;
let activeTab = 'home';
let upcomingTitles = [];
let lastFeed = null; // { entries, hasFriends } as last shown
let linkedPlace = placeFromUrl(location.pathname + location.search);
let isOffline = false;
let listState = 'loading'; // then 'ready' or 'failed'
let activityReady = false;

const signInToken = () => localStorage.getItem('vesper_token');

// Restore cached user session immediately if present
try {
  const cachedUserStr = localStorage.getItem('vesper_current_user');
  if (cachedUserStr) {
    currentUser = JSON.parse(cachedUserStr);
  }
} catch (e) {
  console.warn("Could not parse cached user:", e);
}

// Not window.onload: that would wait for every picture first
document.addEventListener('DOMContentLoaded', () => {
  initTheme();
  initBottomSheetTouchGestures();
  watchDialogs();
  if (!signInToken()) currentUser = null;
  // A cached profile only decides what to show while the server confirms the
  // sign-in; nothing private loads until it does.
  updateAuthUI(Boolean(currentUser));
  if (currentUser) {
    showAppLoading();
  } else {
    showLandingPage();
  }
  if (pageNow()) history.replaceState(null, ''); // a reload starts from the tabs
  setSignIn(signInToken, () => {
    endSession();
    showNotice('Please sign in again.');
  });
  if (signInToken()) startSession();
  else endSession();
});

/* ==========================================================================
   Accounts
   ========================================================================== */
function rememberUser(user) {
  currentUser = user;
  localStorage.setItem('vesper_current_user', JSON.stringify(user));
  if (user.country) localStorage.setItem('vesper_country', user.country);
}

async function startSession() {
  // The host sleeps when nobody has been by, so say why it's slow
  const slow = setTimeout(() => showNotice('Waking Vesper up. This can take up to a minute.'), 6000);
  // Someone we know: load everything now rather than after the server confirms
  // who they are. Every request carries the sign-in and is refused without it.
  const token = signInToken();
  let loading = null;
  if (currentUser && !isOffline) {
    restoreLastCopy();
    loading = loadWatchlist();
    if (!linkedPlace) enterAppDirectly(activeTab);
  }
  try {
    const res = await apiFetch('/api/user/sync', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ country: watchCountry() })
    });
    if (res.status === 401) return; // already signed out
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const user = await res.json();
    if (token !== signInToken()) return; // signed out meanwhile
    rememberUser(user);
    isOffline = false;
  } catch (e) {
    if (token !== signInToken()) return;
    if (e instanceof TypeError && currentUser) { // no connection
      openOffline();
      return;
    }
    console.error('Failed to load account:', e);
    // The sign-in itself is still good, so keep it for the next try
    currentUser = null;
    updateAuthUI(false);
    showLandingPage();
    showError("Vesper couldn't load your account. Reload the page to try again.");
    return;
  } finally {
    clearTimeout(slow);
  }
  updateAuthUI(true);
  const alreadyOpen = Boolean(loading);
  const cameByLink = Boolean(linkedPlace);
  loading = loading || loadWatchlist(); // the feed doesn't need to wait for this
  if (linkedPlace) {
    await loading; // a title page shows whether it's saved and any reminder
    enterAppDirectly('home');
    const place = linkedPlace;
    forgetLink();
    openPlace(place);
  } else if (!alreadyOpen && !pageNow()) { // they may have opened a title while this loaded
    enterAppDirectly(activeTab);
  }
  if (!currentUser.onboarded) openWelcome();
  else if (!cameByLink) setTimeout(askToInstall, 4000);
  loadInbox().catch(e => console.warn('Could not load notifications:', e));
  keepSubscription().catch(e => console.warn('Could not refresh notifications:', e));
}

/* The address has done its job, so a reload shouldn't open it again. */
function forgetLink() {
  linkedPlace = null;
  history.replaceState(history.state, '', '/');
}

/* The app's own frame straight away, with placeholders until the server answers. */
function showAppLoading() {
  document.getElementById('landingPage').style.display = 'none';
  document.getElementById('mainAppView').style.display = 'block';
  showLoading(document.getElementById('feedList'), 'post', 4, '.post-name');
}

/* Fill the screens with what was there last time. */
function restoreLastCopy() {
  try {
    const copy = JSON.parse(localStorage.getItem('vesper_offline'));
    if (!copy) return;
    ({ watchlist = [], upcomingTitles = [], lastFeed = null, watchedTitles = [] } = copy);
  } catch (e) {
    console.warn('No copy from last time:', e);
    return;
  }
  listState = 'ready';
  renderUpcoming();
  if (lastFeed) drawFeed();
}

/* No connection: leave up what was there last time. */
function openOffline() {
  isOffline = true;
  listState = 'ready';
  activityReady = true;
  updateAuthUI(true);
  if (!lastFeed) enterAppDirectly('watchlist');
  showNotice("You're offline. This is Vesper from last time.");
}

function keepOfflineCopy() {
  if (!isOffline && currentUser) localStorage.setItem('vesper_offline', JSON.stringify({ watchlist, upcomingTitles, lastFeed, watchedTitles }));
}

window.addEventListener('online', () => { if (isOffline) startSession(); });
document.addEventListener('visibilitychange', () => {
  if (!document.hidden && currentUser && !isOffline) loadInbox().catch(() => {});
});

/* Go to a place named by a notification or link. */
function openPlace(place) {
  const target = typeof place === 'string' ? placeFromUrl(place) : place;
  if (!target) return switchTab('home');
  if (target.invite) return useInvite(target.invite);
  if (target.tab === 'admin') return openAdmin();
  if (target.person) return openProfile(target.person);
  return target.title ? openDetailsPage(target.title.id, target.title.type) : switchTab(target.tab);
}

function endSession() {
  currentUser = null;
  watchlist = [];
  upcomingTitles = [];
  lastFeed = null;
  userReminders = [];
  watchedTitles = [];
  keepWatching = [];
  episodesSeen = [];
  togetherFriends = [];
  userConnections = [];
  friendRequests = { incoming: [], sent: [] };
  picks = { friend: null, items: [], at: 0 };
  inviteCode = null;
  userActivityData = { ratings: [], comments: [] };
  inbox = { items: [], unread: 0 };
  listState = 'loading';
  activityReady = false;
  // Nothing of theirs may be left for the next person to sign in here
  ['feedList', 'inboxList', 'watchlist', 'upcomingList', 'suggestionsRow', 'friendsList', 'requestsList', 'keepWatchingList', 'paneBody', 'adminCounts', 'adminReports', 'adminPeople', 'userSearchResults', 'profileContent', 'detailsPageContent']
    .forEach(id => { document.getElementById(id).innerHTML = ''; });
  currentDetailsContext = null;
  shownProfile = null;
  profileData = null;
  closePages();
  activeTab = 'home';
  showUnread();
  localStorage.removeItem('vesper_token');
  localStorage.removeItem('vesper_current_user');
  localStorage.removeItem('vesper_offline');
  updateAuthUI(false);
  showLandingPage();
}

function updateAuthUI(isLoggedIn) {
  const signedIn = Boolean(isLoggedIn && currentUser);
  document.getElementById('userProfileBadge').style.display = signedIn ? 'inline-flex' : 'none';
  document.getElementById('heroCtaBtn').textContent = signedIn ? 'Open Vesper' : 'Create your account';
  document.getElementById('landingSignIn').hidden = signedIn;
  if (!signedIn) return;
  const photo = currentUser.photo_url || defaultAvatar(currentUser.uid);
  ['userAvatar', 'modalProfileAvatar', 'composeAvatar'].forEach(id => {
    const image = document.getElementById(id);
    image.onerror = () => { image.onerror = null; image.src = defaultAvatar(currentUser ? currentUser.uid : ''); };
    image.src = photo;
  });
  document.getElementById('userName').textContent = (currentUser.display_name || 'You').trim().split(' ')[0];
  document.getElementById('modalProfileName').textContent = currentUser.display_name || 'You';
}

/* A row of pictures to choose from; group keeps separate pickers apart. */
function avatarChoices(group, chosen) {
  return AVATARS.map(name => `
    <label><input type="radio" name="${group}" value="${name}" aria-label="${name}"${name === chosen ? ' checked' : ''}><img src="/images/avatars/${name}.svg" alt=""></label>`).join('');
}

/* One pane does five jobs. Each lists its title, button, the link under it,
   where that link goes, and the fields it needs besides the password. */
const AUTH_MODES = {
  signup: ['Create your account', 'Create account', 'I already have an account', 'signin', ['authAvatarGroup', 'authNameField', 'authHint', 'authTerms'], '/api/signup'],
  signin: ['Welcome back', 'Sign in', 'Create an account instead', 'signup', ['authNameField', 'authForgot'], '/api/login'],
  recover: ['Forgot your password?', 'Set new password', 'Back to sign in', 'signin', ['authNameField', 'authCodeField', 'authHint'], '/api/recover'],
  code: ['New recovery code', 'Show my new code', '', '', ['authCodeNote'], '/api/recovery-code'],
  leave: ['Delete my account', 'Delete my account', '', '', ['authCodeNote'], '/api/account/delete']
};
let authMode = 'signup';

function openAuth(mode = 'signup') {
  authMode = mode;
  const [title, submit, link, , fields] = AUTH_MODES[mode];
  const text = { authTitle: title, authSubmit: submit, authSwitch: link, authError: '',
    authPasswordLabel: { recover: 'New password', code: 'Your password', leave: 'Your password' }[mode] || 'Password',
    authCodeNote: mode === 'leave' ? "Your posts, lists and friends go for good, and so do replies to your posts. This can't be undone." : 'Your old code will stop working.' };
  Object.entries(text).forEach(([id, words]) => { document.getElementById(id).textContent = words; });
  ['authAvatarGroup', 'authNameField', 'authCodeField', 'authHint', 'authTerms', 'authForgot', 'authCodeNote'].forEach(id => {
    const part = document.getElementById(id);
    part.hidden = !fields.includes(id);
    part.querySelectorAll('input').forEach(input => { input.disabled = part.hidden; });
  });
  document.getElementById('authSwitch').hidden = !link;
  document.getElementById('authAvatars').innerHTML = mode === 'signup' ? avatarChoices('newAvatar', AVATARS[Math.floor(Math.random() * AVATARS.length)]) : '';
  document.getElementById('authPassword').value = '';
  document.getElementById('authPassword').autocomplete = mode === 'signup' || mode === 'recover' ? 'new-password' : 'current-password';
  openTypingPane('authModal');
}

function closeAuth() {
  closeTypingPane('authModal');
  document.getElementById('authPassword').value = '';
  document.getElementById('authCode').value = '';
}

function showPassword(button) {
  const field = document.getElementById('authPassword');
  const show = field.type === 'password';
  field.type = show ? 'text' : 'password';
  button.setAttribute('aria-pressed', show);
}

async function submitAuth(event) {
  event.preventDefault();
  const button = document.getElementById('authSubmit');
  const error = document.getElementById('authError');
  const details = { username: document.getElementById('authUsername').value.trim(), password: document.getElementById('authPassword').value };
  if (authMode === 'recover') details.code = document.getElementById('authCode').value;
  if (authMode === 'signup') {
    details.avatar = document.querySelector('[name=newAvatar]:checked').value;
    details.country = watchCountry();
    if (linkedPlace && linkedPlace.invite) details.invite = linkedPlace.invite;
  }
  error.textContent = '';
  setBusy(button, true);
  try {
    const send = ['code', 'leave'].includes(authMode) ? apiFetch : fetch;
    const res = await send(AUTH_MODES[authMode][5], {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(details)
    });
    const reply = await res.json();
    if (!res.ok) throw new Error(reply.error);
    closeAuth();
    if (authMode === 'leave') {
      const device = await currentSubscription().catch(() => null);
      if (device) await device.unsubscribe().catch(() => {});
      endSession();
      showNotice('Your account is deleted');
      return;
    }
    if (details.invite) forgetLink(); // the server has made them friends
    if (reply.token) {
      localStorage.setItem('vesper_token', reply.token);
      rememberUser(reply.user);
    }
    if (reply.recovery_code) await showRecoveryCode(reply.recovery_code);
    if (reply.token) {
      updateAuthUI(true);
      showAppLoading();
      await startSession();
    }
  } catch (e) {
    error.textContent = e instanceof TypeError ? "Couldn't reach Vesper. Check your connection and try again." : e.message;
  } finally {
    setBusy(button, false);
  }
}

/* Shown once: we only keep a hash of it. Resolves when the pane closes, however that happens. */
function showRecoveryCode(code) {
  const pane = document.getElementById('codeModal');
  document.getElementById('recoveryCode').textContent = code;
  pane.style.display = 'flex';
  return new Promise(resolve => {
    const closed = new MutationObserver(() => {
      if (pane.style.display !== 'none') return;
      closed.disconnect();
      document.getElementById('recoveryCode').textContent = '';
      resolve();
    });
    closed.observe(pane, { attributes: true, attributeFilter: ['style'] });
  });
}

async function copyRecoveryCode() {
  try {
    await navigator.clipboard.writeText(document.getElementById('recoveryCode').textContent);
    showNotice('Copied');
  } catch (e) {
    showError("Couldn't copy it. Write it down or take a screenshot.");
  }
}

async function signOut() {
  await turnOffNotifications(); // while we can still tell the server
  await apiFetch('/api/logout', { method: 'POST' }).catch(() => {});
  endSession();
}

function toggleAvatars(button) {
  const box = document.getElementById('settingsAvatars');
  box.hidden = !box.hidden;
  button.setAttribute('aria-expanded', !box.hidden);
  const mine = (currentUser.photo_url || '').match(/^\/images\/avatars\/(\w+)\.svg$/);
  if (!box.hidden) box.innerHTML = avatarChoices('myAvatar', mine && mine[1]);
}

async function changeAvatar(event) {
  if (await saveSettings({ avatar: event.target.value })) updateAuthUI(true);
}

/* ==========================================================================
   Modals & Onboarding
   ========================================================================== */
function openWelcome() {
  document.getElementById('welcomePublicToggle').checked = currentUser.is_public !== false;
  document.getElementById('welcomeModal').style.display = 'flex';
  showPushState();
}

async function closeWelcome() {
  document.getElementById('welcomeModal').style.display = 'none';
  await saveSettings({ onboarded: true, is_public: document.getElementById('welcomePublicToggle').checked });
  setTimeout(askToInstall, 1200);
}

function openSettings() {
  document.getElementById('adminRow').hidden = !currentUser.is_admin;
  document.getElementById('publicProfileToggle').checked = currentUser.is_public !== false;
  document.getElementById('botToggle').checked = !currentUser.mute_bot;
  document.getElementById('settingsModal').style.display = 'flex';
  document.getElementById('settingsAvatars').hidden = true;
  document.getElementById('avatarBtn').setAttribute('aria-expanded', false);
  showInstallRow();
  showPushState();
}

function closeSettings() {
  document.getElementById('settingsModal').style.display = 'none';
}

async function saveSettings(changes) {
  try {
    rememberUser(await postJson('/api/user/settings', changes));
    return true;
  } catch (e) {
    showError(`Couldn't save that: ${e.message}`);
    return false;
  }
}

/* The daily film news. The server works out who still wants it. */
async function setBotShown(on) {
  const saved = await saveSettings({ mute_bot: !on });
  if (saved) loadFeed();
  return saved;
}

function aboutBot() {
  if (currentUser.mute_bot) {
    showNotice('Vesper is a bot that posts film news once a day. You muted it.');
    return;
  }
  showNotice('Vesper is a bot. It posts film news once a day.', {
    actionLabel: 'Mute',
    onAction: async () => {
      if (await setBotShown(false)) showNotice('Muted. You can turn it back on in Settings.');
    }
  });
}

async function changeBot(toggle) {
  if (!await setBotShown(toggle.checked)) toggle.checked = !toggle.checked;
}

async function changePublic(toggle) {
  if (await saveSettings({ is_public: toggle.checked })) {
    showNotice(toggle.checked ? 'Anyone on Vesper can find you' : 'Only your friends can see your list');
  } else {
    toggle.checked = !toggle.checked;
  }
}

/* ==========================================================================
   Tab Navigation & Landing Page Routing
   ========================================================================== */
function requireAuth(customMessage = "Please sign in to access the dashboard and perform actions.") {
  if (!currentUser) {
    showLandingPage();
    showNotice(customMessage);
    openAuth('signin');
    return false;
  }
  return true;
}

let openingLoaded = false;

/* Real releases on the landing page. Without them the page still works. */
async function loadOpening() {
  if (openingLoaded) return;
  openingLoaded = true;
  showLoading(document.getElementById('openingList'), 'film', 6);
  const section = document.getElementById('openingSection');
  try {
    const res = await fetch('/api/discover?category=upcoming');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const today = todayHere();
    const films = openingSoon((await res.json()).results, today);
    section.hidden = !films.length;
    document.getElementById('openingList').innerHTML = films.map(film => `
      <li><button type="button" data-film="${Number(film.id)}" aria-pressed="false" ${actionAttrs('pickFilm', {
        id: film.id, title: film.title, poster_path: film.poster_path, release_date: film.release_date
      })}><img src="${tmdbImage(film.poster_path, 'w342')}" alt="">
        <strong>${countdown(film.release_date)}</strong><span>${escapeHtml(film.title)}</span></button></li>`).join('');
    // Start with one that still has both alerts to come
    if (films.length) tellStory(films.find(film => weekBefore(film.release_date, today)) || films[0]);
  } catch (e) {
    console.warn('Could not load upcoming films:', e);
    section.hidden = true;
  }
}

const todayHere = () => new Date().toLocaleDateString('en-CA');

/* Put a real film and its real dates into "this is what happens". */
function tellStory(film) {
  const day = date => new Date(`${date}T12:00:00`).toLocaleDateString(undefined, { day: 'numeric', month: 'long' });
  const alertDay = weekBefore(film.release_date, todayHere());
  // Keep a sequel's number on the same line as its name
  document.getElementById('storyTitle').textContent = film.title.replace(/ (\S{1,3})$/, '\u00a0$1');
  document.getElementById('storyWeekStep').hidden = !alertDay;
  if (alertDay) document.getElementById('storyWeek').textContent = day(alertDay);
  document.getElementById('storyDay').textContent = day(film.release_date);
  const poster = document.getElementById('storyPoster');
  poster.src = tmdbImage(film.poster_path, 'w780');
  poster.hidden = false;
  document.querySelectorAll('#openingList button').forEach(button =>
    button.setAttribute('aria-pressed', button.dataset.film === String(film.id)));
  showSamplePosts(film);
}

/* A film was chosen in the row: show its story, moving down only if it is out of sight. */
function pickFilm(film) {
  tellStory(film);
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
  document.getElementById('storyHeading').scrollIntoView({ block: 'nearest', behavior: calm ? 'auto' : 'smooth' });
}

/* Made-up posts drawn by the real feed, so they look like what you get. */
function showSamplePosts(film) {
  const hoursAgo = hours => new Date(Date.now() - hours * 3600000).toISOString();
  const by = (name, avatar) => ({ uid: name.toLowerCase(), display_name: name, photo_url: `/images/avatars/${avatar}.svg` });
  const posts = document.getElementById('samplePosts');
  posts.innerHTML = (film ? postCard({
    kind: 'commented', id: 0, user: by('kofi', 'robot'), at: hoursAgo(2), text: "Who's coming to see this with me?", likes: 4, liked: true, replies: 1,
    titles: [{ tmdb_id: film.id, type: 'movie', title: film.title, poster_path: film.poster_path }]
  }) : '') + postCard({
    kind: 'rated', id: 0, user: by('ama', 'cat'), at: hoursAgo(26), text: 'Even better the second time.', score: 5, likes: 2,
    titles: [{ tmdb_id: 27205, type: 'movie', title: 'Inception', poster_path: '/ljsZTbVsrQSqZgWeep2B1QiDKuh.jpg' }]
  });
  if (!film) return;
  const thread = posts.querySelector('.post-thread');
  thread.innerHTML = replyCard({ user_id: 'esi', user_name: 'esi', user_photo: '/images/avatars/ghost.svg', created_at: hoursAgo(1), content: "Me. I'll get the seats." });
  thread.hidden = false;
}

function showLandingPage() {
  const landing = document.getElementById('landingPage');
  const mainApp = document.getElementById('mainAppView');
  if (landing) landing.style.display = 'block';
  if (mainApp) mainApp.style.display = 'none';
  showInviter();
  if (!openingLoaded) showSamplePosts();
  loadOpening();
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

function enterAppDirectly(preferredTab = 'home') {
  if (!currentUser) {
    openAuth();
    return;
  }
  const landing = document.getElementById('landingPage');
  const mainApp = document.getElementById('mainAppView');
  if (landing) landing.style.display = 'none';
  if (mainApp) mainApp.style.display = 'block';
  switchTab(preferredTab);
}

const TABS = {
  home: ['homeTab', 'tabHome', () => loadHome()],
  watchlist: ['watchlistTab', 'tabWatchlist', () => showWatchlistView()],
  search: ['searchTab', 'tabSearch', () => {
    const results = document.getElementById('searchResults');
    if (!results.children.length || results.querySelector('.empty-state')) loadDiscoverCategory('trending');
  }],
  social: ['socialTab', 'tabSocial', () => loadSocialData()],
  inbox: ['inboxTab', 'bellBtn', () => openInbox()]
};

function switchTab(tabName) {
  if (!currentUser) {
    showLandingPage();
    openAuth('signin');
    return;
  }
  const landing = document.getElementById('landingPage');
  const mainApp = document.getElementById('mainAppView');
  if (landing) landing.style.display = 'none';
  if (mainApp) mainApp.style.display = 'block';

  activeTab = tabName;
  document.querySelectorAll('.tab-page').forEach(el => el.classList.remove('active'));
  document.querySelectorAll('.nav-tab, #bellBtn').forEach(el => el.classList.remove('active'));

  const [page, button, load] = TABS[tabName];
  document.getElementById(page).classList.add('active');
  document.getElementById(button).classList.add('active');
  load();

  closePages();
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

let scrollBeforeDetails = 0;

/* Titles and profiles are pages on top of the tabs. Each is an entry in the
   browser's history, so Back returns to the page before, at the same place. */
function showPage(name) {
  document.getElementById('detailsPage').style.display = name === 'title' ? 'block' : 'none';
  document.getElementById('profilePage').style.display = name === 'profile' ? 'block' : 'none';
  document.getElementById('adminPage').style.display = name === 'admin' ? 'block' : 'none';
  document.querySelector('.main-content-wrapper').style.display = name ? 'none' : 'block';
}

const pageNow = () => (history.state && history.state.page) || null;

function openPage(page) {
  const now = pageNow();
  const same = now && now.name === page.name && now.id === page.id;
  if (!same) {
    history.replaceState({ ...history.state, scroll: window.scrollY }, '');
    history.pushState({ page }, '');
  }
  showPage(page.name);
  if (!same) window.scrollTo(0, 0);
}

function closePages() {
  if (pageNow()) history.replaceState(null, '');
  showPage(null);
}

function goBack() {
  if (pageNow()) history.back();
  else showPage(null);
}

window.addEventListener('popstate', async ({ state }) => {
  if (!currentUser) return;
  const page = pageNow();
  showPage(page && page.name);
  if (page && page.name === 'title' && !(currentDetailsContext && currentDetailsContext.id === page.id && currentDetailsContext.mediaType === page.type)) {
    await openDetailsPage(page.id, page.type);
  } else if (page && page.name === 'profile' && shownProfile !== page.id) {
    await openProfile(page.id);
  }
  window.scrollTo(0, (state && state.scroll) || 0);
});

/* ==========================================================================
   Theme Switcher (Dark / Light Mode)
   ========================================================================== */
function initTheme() {
  const savedTheme = localStorage.getItem('theme_preference') || 'dark';
  applyTheme(savedTheme);
}

function toggleTheme() {
  const currentTheme = document.documentElement.getAttribute('data-theme') || 'dark';
  const newTheme = currentTheme === 'dark' ? 'light' : 'dark';
  applyTheme(newTheme);
  localStorage.setItem('theme_preference', newTheme);
}

function applyTheme(theme) {
  document.documentElement.setAttribute('data-theme', theme);
  document.querySelector('meta[name=theme-color]').content = theme === 'light' ? '#ffffff' : '#09090b';
  document.getElementById('themeToggle').checked = theme !== 'light';
}

/* ==========================================================================
   Watchlist Operations, User Activity & Reminders Synchronization
   ========================================================================== */
let currentWatchlistView = 'all';
let userActivityData = { ratings: [], comments: [] };
let userReminders = [];

async function loadUserReminders() {
  if (!currentUser) return [];
  try {
    const res = await apiFetch('/api/reminders');
    if (res.ok) {
      userReminders = await res.json();
    }
  } catch (e) {
    console.error("Error loading user reminders:", e);
  }
  return userReminders;
}

async function loadUserActivity() {
  if (!currentUser) return { ratings: [], comments: [] };
  try {
    const res = await apiFetch('/api/user/activity');
    if (res.ok) {
      userActivityData = await res.json();
    }
  } catch (e) {
    console.error("Error loading user activity:", e);
  }
  return userActivityData;
}

function filterWatchlistView(viewType) {
  currentWatchlistView = viewType;
  ['all', 'movie', 'tv', 'watched', 'activity'].forEach(type => {
    document.getElementById(`pill-watch-${type}`).classList.toggle('active', type === viewType);
  });
  showWatchlistView();
}

function showWatchlistView() {
  const isActivity = currentWatchlistView === 'activity';
  document.getElementById('watchlistSectionTitle').textContent = isActivity ? 'My activity' : currentWatchlistView === 'watched' ? 'Watched' : 'My watchlist';
  drawKeepWatching();
  if (isActivity) document.getElementById('count').hidden = true;
  if (isActivity) renderActivity();
  else renderWatchlist();
}

async function loadWatchlist() {
  if (listState === 'failed') {
    listState = 'loading';
    showWatchlistView();
  }
  const asked = { edits: listEdits, token: signInToken() };
  const rest = Promise.all([loadUpcoming(), loadUserActivity(), loadUserReminders(),
    loadWatched().catch(e => console.warn('Could not load watched titles:', e)),
    loadKeepWatching().catch(e => console.warn('Could not load episodes:', e))]);
  try {
    const res = await apiFetch('/api/watchlist');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const fresh = await res.json();
    if (asked.token !== signInToken()) return; // signed out meanwhile
    // Something saved or removed while this was on its way is newer than this
    if (asked.edits === listEdits) watchlist = fresh;
    keepOfflineCopy();
    listState = 'ready';
  } catch (e) {
    console.warn("Could not load watchlist from server:", e);
    if (listState === 'loading') listState = 'failed'; // otherwise keep showing what we have
  }
  showWatchlistView();
  showHomeStart();
  updateSaveButtons();
  if (activeTab === 'search') loadSuggestions();
  await rest;
  activityReady = true;
  showWatchlistView();
}

async function loadUpcoming() {
  try {
    const res = await apiFetch('/api/upcoming');
    if (res.ok) {
      upcomingTitles = await res.json();
      keepOfflineCopy();
    }
  } catch (e) {
    console.warn('Could not load upcoming releases:', e);
  }
  renderUpcoming();
}

function renderUpcoming() {
  const section = document.getElementById('upcomingSection');
  section.hidden = upcomingTitles.length === 0;
  document.getElementById('upcomingList').innerHTML = upcomingTitles.map(t => {
    const poster = tmdbImage(t.poster_path, 'w185');
    return `
      <li>
        <button type="button" class="upcoming-item" ${actionAttrs('openDetailsPage', t.tmdb_id, t.type)}>
          ${poster ? `<img src="${poster}" alt="" loading="lazy">` : '<span class="upcoming-no-poster"></span>'}
          <span class="upcoming-text">
            <span class="upcoming-when">${countdown(t.date)}</span>
            <span class="upcoming-title">${escapeHtml(t.title)}</span>
            <span class="upcoming-label">${escapeHtml(t.label)}</span>
          </span>
        </button>
      </li>`;
  }).join('');
}

function renderWatchlist() {
  const container = document.getElementById('watchlist');
  if (!container) return;
  container.classList.remove('activity-list-mode');
  document.getElementById('count').hidden = listState !== 'ready';
  if (listState === 'loading') return showLoading(container, 'card', 6);
  if (listState === 'failed') {
    container.innerHTML = tryAgain("Couldn't load your list.", 'loadWatchlist()');
    return;
  }
  container.innerHTML = '';

  let filtered = watchlist;
  if (currentWatchlistView === 'movie') {
    filtered = watchlist.filter(i => (i.type || i.media_type) === 'movie');
  } else if (currentWatchlistView === 'tv') {
    filtered = watchlist.filter(i => (i.type || i.media_type) === 'tv');
  } else if (currentWatchlistView === 'watched') {
    filtered = watchedTitles;
  }

  const countBadge = document.getElementById('count');
  if (countBadge) countBadge.innerText = filtered.length;

  if (filtered.length === 0) {
    container.innerHTML = `
      <div class="empty-state">
        <svg width="48" height="48" viewBox="0 0 24 24"><path d="M17 3H7c-1.1 0-1.99.9-1.99 2L5 21l7-3 7 3V5c0-1.1-.9-2-2-2z"/></svg>
        <p>${currentWatchlistView === 'all' ? 'Nothing saved yet. Find something to watch and tap the bookmark on its poster.' : currentWatchlistView === 'watched' ? 'Nothing yet. Open a film or show you\'ve seen and tap Watched.' : 'Nothing saved here yet.'}</p>
        <button type="button" class="g-btn" onclick="switchTab('search')"><svg class="icon" aria-hidden="true"><use href="#i-search"/></svg>Find titles</button>
      </div>
    `;
    return;
  }

  filtered.forEach(item => {
    const card = createMediaCard(item);
    container.appendChild(card);
  });
}

/* Reminders, ratings and comments in one list. */
function renderActivity() {
  const container = document.getElementById('watchlist');
  container.classList.add('activity-list-mode');
  if (!activityReady) return showLoading(container, 'person', 5);
  const when = (iso) => new Date(iso).toLocaleString(undefined, { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  const sections = [
    ['Reminders', userReminders.map(r => ({
      id: r.tmdb_id, type: r.media_type, title: r.media_title, poster: r.poster_path,
      main: escapeHtml(when(r.remind_at)), quote: r.note, remove: actionAttrs('deleteUserReminder', r.id), removeLabel: 'Delete reminder'
    }))],
    ['Ratings', (userActivityData.ratings || []).map(r => ({
      id: r.tmdb_id, type: r.type, title: r.title, poster: r.poster_path,
      main: `${renderStarRating(r.score)} ${escapeHtml(r.score)}/5`, quote: r.review, remove: actionAttrs('deleteUserRating', r.id), removeLabel: 'Delete rating'
    }))],
    ['Comments', (userActivityData.comments || []).map(r => ({
      id: r.tmdb_id, type: r.type, title: r.title, poster: r.poster_path,
      main: '', quote: r.content, remove: actionAttrs('deleteUserComment', r.id), removeLabel: 'Delete comment'
    }))]
  ].filter(([, rows]) => rows.length > 0);

  container.innerHTML = sections.map(([heading, rows]) => `
    <section class="activity-section">
      <h3>${heading}</h3>
      ${rows.map(activityRow).join('')}
    </section>`).join('') || '<div class="empty-state"><p>Nothing here yet. Open a title to set a reminder, rate it or leave a comment.</p></div>';
}

function activityRow(row) {
  const poster = tmdbImage(row.poster, 'w185');
  const title = escapeHtml(row.title || 'Untitled');
  return `
    <div class="activity-row">
      <button type="button" class="activity-open" ${actionAttrs('openDetailsPage', row.id, row.type || 'movie')}>
        ${poster ? `<img src="${poster}" alt="" loading="lazy">` : '<span class="activity-no-poster"></span>'}
        <span>
          <span class="activity-title">${title}</span>
          ${row.main ? `<span class="activity-main">${row.main}</span>` : ''}
          ${row.quote ? `<span class="activity-quote">${escapeHtml(row.quote)}</span>` : ''}
        </span>
      </button>
      <button type="button" class="activity-icon-btn" ${row.remove} aria-label="${row.removeLabel} for ${title}" title="${row.removeLabel}">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
      </button>
    </div>`;
}

function isSaved(id) {
  return watchlist.some(i => parseInt(i.tmdb_id) === parseInt(id));
}

/* Redraw whatever shows saved titles after the list changes. */
let listEdits = 0;
function watchlistChanged() {
  listEdits++;
  keepOfflineCopy();
  if (currentWatchlistView !== 'activity') renderWatchlist();
  updateSaveButtons();
}

/* Every save button carries data-save-id, so they all stay in step. */
function updateSaveButtons() {
  document.querySelectorAll('[data-save-id]').forEach(button => {
    const saved = isSaved(button.dataset.saveId);
    button.setAttribute('aria-pressed', saved);
    if (button.dataset.saveText) button.innerHTML = `${rowIcon('save')}${saved ? 'Saved' : 'Save'}`;
    else button.title = saved ? 'Remove from watchlist' : 'Save to watchlist';
  });
}

function toggleSaved(item, friendUid = null) {
  const id = parseInt(item.tmdb_id || item.id);
  return isSaved(id) ? removeItem(id) : addItem(item, friendUid);
}

async function addItem(item, copiedFromUid = null, position = 0) {
  const id = parseInt(item.tmdb_id || item.id, 10);
  if (isNaN(id) || isSaved(id)) return;

  const newItem = {
    tmdb_id: id,
    type: item.type || item.media_type || 'movie',
    title: item.title || item.name || 'Untitled',
    poster_path: item.poster_path || '',
    vote_average: parseFloat(item.vote_average) || null,
    release_year: String(item.release_year || item.release_date || item.first_air_date || '').substring(0, 4),
    overview: item.overview || ''
  };
  watchlist.splice(position, 0, newItem);
  watchlistChanged();

  try {
    const res = await apiFetch('/api/watchlist', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ item: newItem, copied_from_uid: copiedFromUid })
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    showNotice(`Saved ${newItem.title}`);
    loadUpcoming();
  } catch (e) {
    console.error('Error adding item:', e);
    watchlist = watchlist.filter(i => i !== newItem);
    watchlistChanged();
    showError(`Couldn't save ${newItem.title}. Check your connection and try again.`);
  }
}

async function removeItem(id) {
  const position = watchlist.findIndex(i => parseInt(i.tmdb_id) === parseInt(id));
  if (position < 0) return;
  const [item] = watchlist.splice(position, 1);
  watchlistChanged();

  try {
    const res = await apiFetch(`/api/watchlist?tmdb_id=${parseInt(id)}`, { method: 'DELETE' });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    showNotice(`Removed ${item.title}`, { actionLabel: 'Undo', onAction: () => addItem(item, null, position) });
    loadUpcoming();
  } catch (e) {
    console.error('Error removing item:', e);
    watchlist.splice(position, 0, item);
    watchlistChanged();
    showError(`Couldn't remove ${item.title}. Check your connection and try again.`);
  }
}

/* ==========================================================================
   Discover Feed & Categories
   ========================================================================== */
async function loadDiscoverCategory(category = 'trending') {
  const resultsContainer = document.getElementById('searchResults');
  const sectionTitle = document.getElementById('discoverSectionTitle');
  const searchInput = document.getElementById('searchInput');
  if (searchInput) searchInput.value = '';

  const titles = {
    'trending': 'Trending this week',
    'popular_movies': 'Popular movies',
    'popular_tv': 'Popular TV',
    'upcoming': 'Upcoming',
    'now_playing': 'In theaters now'
  };

  if (sectionTitle) {
    sectionTitle.innerText = titles[category] || 'Discover';
  }

  document.querySelectorAll('#searchTab .discover-pill').forEach(pill => pill.classList.remove('active'));
  const activePill = document.getElementById(`pill-${category}`);
  if (activePill) activePill.classList.add('active');
  document.getElementById('suggestionsSection').hidden = true;
  if (category === 'trending') loadSuggestions();

  if (!resultsContainer) return;
  const run = ++discoverRun;
  showLoading(resultsContainer, 'card', 12);

  try {
    const res = await fetch(`/api/discover?category=${encodeURIComponent(category)}`);
    const data = await res.json();
    if (run !== discoverRun) return; // they've moved on to something else
    if (!res.ok || data.error) throw new Error(data.error || `HTTP ${res.status}`);

    resultsContainer.innerHTML = '';
    const validItems = (data.results || []).filter(item => {
      const type = item.media_type || item.type || (category === 'popular_tv' ? 'tv' : 'movie');
      return type === 'movie' || type === 'tv';
    });

    if (validItems.length === 0) {
      resultsContainer.innerHTML = `
        <div class="empty-state">
          <p>No titles found in this category.</p>
        </div>
      `;
      return;
    }

    validItems.forEach(item => {
      const card = createMediaCard(item, false);
      resultsContainer.appendChild(card);
    });
  } catch (e) {
    console.error("Error loading discover category:", e);
    if (run === discoverRun) resultsContainer.innerHTML = tryAgain("Couldn't load these.", `loadDiscoverCategory('${category}')`);
  }
}

/* ==========================================================================
   Backend Proxy Search & Media Cards
   ========================================================================== */
let discoverRun = 0; // only the latest search or category may fill the results

const tryAgain = (text, call) => `
  <div class="empty-state"><p>${text} Check your connection and try again.</p>
    <button type="button" class="g-btn g-btn-secondary" onclick="${call}">Try again</button></div>`;

async function searchMedia() {
  const query = document.getElementById('searchInput').value.trim();
  const resultsContainer = document.getElementById('searchResults');
  const sectionTitle = document.getElementById('discoverSectionTitle');

  if (!query) {
    loadDiscoverCategory('trending');
    return;
  }

  document.querySelectorAll('#searchTab .discover-pill').forEach(pill => pill.classList.remove('active'));
  document.getElementById('suggestionsSection').hidden = true;
  if (sectionTitle) sectionTitle.innerText = `Results for "${query}"`;

  const run = ++discoverRun;
  showLoading(resultsContainer, 'card', 6);

  try {
    const res = await fetch(`/api/search?query=${encodeURIComponent(query)}`);
    const data = await res.json();
    if (run !== discoverRun) return;
    if (!res.ok || data.error) throw new Error(data.error || `HTTP ${res.status}`);

    resultsContainer.innerHTML = '';
    const validItems = (data.results || []).filter(item => item.media_type === 'movie' || item.media_type === 'tv');

    if (validItems.length === 0) {
      resultsContainer.innerHTML = `
        <div class="empty-state">
          <p>No movies or TV shows found matching "${escapeHtml(query)}".</p>
        </div>
      `;
      return;
    }

    validItems.forEach(item => {
      const card = createMediaCard(item, false);
      resultsContainer.appendChild(card);
    });
  } catch (e) {
    console.error(e);
    if (run === discoverRun) resultsContainer.innerHTML = tryAgain("Couldn't search.", 'searchMedia()');
  }
}

const BOOKMARK_ICON = '<svg width="18" height="18" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>';

function createMediaCard(item, { friendUid = null } = {}) {
  const id = parseInt(item.tmdb_id || item.id);
  const title = item.title || item.name || 'Untitled';
  const mediaType = item.media_type || item.type || 'movie';
  const year = String(item.release_date || item.first_air_date || item.release_year || '').substring(0, 4);
  const rating = parseFloat(item.vote_average);
  const poster = tmdbImage(item.poster_path, 'w342');
  const because = item.because || [];

  const card = document.createElement('div');
  card.className = 'title-card';
  card.innerHTML = `
    <button type="button" class="title-card-open">
      <span class="title-card-poster">${poster ? `<img src="${poster}" alt="" loading="lazy">` : ''}</span>
      <span class="title-card-name">${escapeHtml(title)}</span>
      <span class="title-card-meta">
        <span>${escapeHtml(year) || 'No date yet'}</span>
        ${rating ? `<span aria-label="Rated ${rating.toFixed(1)} out of 10">★ ${rating.toFixed(1)}</span>` : ''}
      </span>
      ${because.length ? `<span class="title-card-because">Like ${escapeHtml(because[0])}</span>` : ''}
    </button>
    <button type="button" class="save-btn" data-save-id="${id}" aria-label="Save ${escapeHtml(title)}">${BOOKMARK_ICON}</button>
  `;
  const image = card.querySelector('img');
  if (image) image.onerror = () => image.remove();
  card.querySelector('.title-card-open').onclick = () => openDetailsPage(id, mediaType, item);
  const saveBtn = card.querySelector('.save-btn');
  saveBtn.setAttribute('aria-pressed', isSaved(id));
  saveBtn.title = isSaved(id) ? 'Remove from watchlist' : 'Save to watchlist';
  saveBtn.onclick = () => toggleSaved(item, friendUid);
  return card;
}

/* ==========================================================================
   Full Media Details Page Logic
   ========================================================================== */
let currentDetailsContext = null;
let detailsRun = 0;

async function openDetailsPage(id, mediaType, localItem = {}) {
  if (!currentUser) {
    showLandingPage();
    openAuth('signin');
    return;
  }
  const pageContent = document.getElementById('detailsPageContent');
  const redrawing = detailsOpen() && currentDetailsContext && currentDetailsContext.id === Number(id) && currentDetailsContext.mediaType === mediaType;
  const run = ++detailsRun;
  openPage({ name: 'title', id: Number(id), type: mediaType });
  if (!redrawing) showLoading(pageContent, 'title', 1);

  let details = localItem || {};
  try {
    const res = await fetch(`/api/details?type=${encodeURIComponent(mediaType)}&id=${encodeURIComponent(id)}`);
    if (res.ok) {
      const data = await res.json();
      if (data && !data.error) details = data;
    }
  } catch (e) {
    console.warn("Failed fetching extra details:", e);
  }

  if (run !== detailsRun) return; // another title was opened meanwhile
  if (!details.title && !details.name) {
    pageContent.innerHTML = `
      <div class="empty-state"><p>Couldn't load this title. Check your connection and try again.</p>
        <button type="button" class="g-btn g-btn-secondary" ${actionAttrs('openDetailsPage', id, mediaType)}>Try again</button></div>`;
    return;
  }
  currentDetailsContext = { id: parseInt(id), mediaType, details };

  try {
    renderDetailsPage(details, id, mediaType);
  } catch (err) {
    console.error("Error rendering details page:", err);
    pageContent.innerHTML = `
      <div class="empty-state" style="padding:2rem;">
        <p style="color:var(--g-red);">Error loading media details. (${escapeHtml(err.message)})</p>
        <button class="g-btn g-btn-secondary" ${actionAttrs('goBack')} style="margin-top:1rem;">Back</button>
      </div>
    `;
  }
}

const longDate = (date) => new Date(`${date}T00:00`).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });

function renderDetailsPage(details, id, mediaType) {
  const title = details.title || details.name || 'Untitled';
  const poster = tmdbImage(details.poster_path, 'w500');
  const today = new Date().toLocaleDateString('en-CA');
  const next = nextRelease(details, watchCountry(), today);
  const released = details.release_date || details.first_air_date || '';
  const isOut = Boolean(released) && released <= today;
  const brief = { tmdb_id: Number(id), type: mediaType, title, poster_path: details.poster_path || '', vote_average: details.vote_average, release_year: released.slice(0, 4) };
  const reminder = (userReminders || []).find(r => parseInt(r.tmdb_id) === parseInt(id));

  document.getElementById('detailsPageContent').innerHTML = `
    <div class="title-top">
      ${poster ? `<img src="${poster}" alt="" class="title-poster">` : ''}
      <div>
        <h2 class="title-heading">${escapeHtml(title)}</h2>
        <p class="title-facts">${titleFacts(details, mediaType).map(f => `<span>${escapeHtml(f)}</span>`).join('')}</p>
        ${next ? `<p class="title-next"><strong>${countdown(next.date)}</strong> ${escapeHtml(next.label)}</p>` : ''}
      </div>
    </div>
    <div class="title-actions">
      <button type="button" class="title-post" ${actionAttrs('openComposer', { id: Number(id), type: mediaType, title, poster_path: details.poster_path || '' })}>${rowIcon('pen')}Write a post</button>
      <button type="button" class="title-action" id="detailsSaveBtn" data-save-id="${Number(id)}" data-save-text="1"></button>
      ${isOut ? `<button type="button" class="title-action" data-watched-id="${Number(id)}" data-watched-type="${mediaType}" aria-pressed="${isWatched(id, mediaType)}" ${actionAttrs('toggleWatched', brief, stillRunning(details, mediaType))}>${rowIcon('check')}Watched</button>` : ''}
      ${reminder ? '' : `<button type="button" class="title-action" ${actionAttrs('openReminderModal', id, title, mediaType, details.poster_path || '')}>${rowIcon('clock')}Remind me</button>`}
      <button type="button" class="title-action" ${actionAttrs('shareTitle')}>${rowIcon('share')}Share</button>
    </div>
    ${reminder ? reminderLine(reminder, id, title, mediaType, details.poster_path || '') : ''}
    ${details.overview ? `<p id="titleOverview" class="title-overview">${escapeHtml(details.overview)}</p>
      <button type="button" id="overviewMore" class="link-btn" ${actionAttrs('showOverview')} hidden>More</button>` : ''}
    <div id="togetherBox"></div>
    ${episodesSection(details, mediaType)}
    <details id="watchSection" class="more-details watch-section"></details>
    ${moreDetails(details, mediaType)}
    <section aria-labelledby="titlePostsHeading">
      <h3 id="titlePostsHeading" class="title-posts-heading">Posts</h3>
      <div id="titlePosts">${skeleton('post', 2)}</div>
    </section>
  `;

  document.getElementById('detailsSaveBtn').onclick = () => toggleSaved({
    tmdb_id: parseInt(id), type: mediaType, title, poster_path: details.poster_path || '',
    vote_average: details.vote_average, release_year: details.release_date || details.first_air_date || details.release_year || '',
    overview: details.overview || ''
  });
  updateSaveButtons();
  renderWatchSection(details);
  loadTitlePosts();
  episodesSeen = [];
  watchSeasons();
  const overview = document.getElementById('titleOverview');
  if (overview) document.getElementById('overviewMore').hidden = overview.scrollHeight <= overview.clientHeight + 2;
  if (mediaType === 'tv') loadEpisodes(id).catch(e => console.warn('Could not load episodes:', e));
  loadTogether(brief).catch(e => console.warn('Could not load friends:', e));
}

function reminderLine(reminder, id, title, mediaType, posterPath) {
  const when = new Date(reminder.remind_at).toLocaleString(undefined, { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  return `
    <div class="title-reminder">
      <p><strong>Reminder set</strong> ${escapeHtml(when)}${reminder.note ? `<span>${escapeHtml(reminder.note)}</span>` : ''}</p>
      <button type="button" class="icon-btn" aria-label="Change reminder" title="Change reminder" ${actionAttrs('openReminderModal', id, title, mediaType, posterPath, reminder.id, reminder.remind_at, reminder.note)}>${rowIcon('pen')}</button>
      <button type="button" class="icon-btn" aria-label="Add to calendar" title="Add to calendar" ${actionAttrs('openGoogleCalendarReminderDirect', title, id, reminder.remind_at, reminder.note)}>${rowIcon('calendar')}</button>
      <button type="button" class="icon-btn" aria-label="Delete reminder" title="Delete reminder" ${actionAttrs('deleteUserReminder', reminder.id, Number(id), mediaType)}>${rowIcon('trash')}</button>
    </div>`;
}

/* Everything that isn't needed to decide what to watch, closed until asked for. */
function moreDetails(details, mediaType) {
  const names = (list) => (list || []).map(item => item.name).join(', ');
  const released = releaseDates(details, watchCountry());
  const facts = [
    ['Genres', names(details.genres)],
    ['Created by', names(details.created_by)],
    ['Status', details.status],
    ...(mediaType === 'movie' ? released.dates.map(d => [`${d.label} (${released.country})`, longDate(d.date)]) : [])
  ].filter(([, value]) => value);
  const cast = ((details.credits && details.credits.cast) || []).slice(0, 10);
  if (!facts.length && !cast.length) return '';
  return `
    <details class="more-details">
      <summary>More details</summary>
      <dl>${facts.map(([label, value]) => `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`).join('')}</dl>
      ${cast.length ? `<h4>Cast</h4><div class="cast-avatar-row">${cast.map(c => `
        <div class="cast-avatar-card">
          <img src="${tmdbImage(c.profile_path, 'w185') || '/images/avatars/person.svg'}" class="cast-avatar-img" alt="" loading="lazy">
          <div class="cast-avatar-name">${escapeHtml(c.name)}</div>
          <div class="cast-avatar-role">${escapeHtml(c.character || '')}</div>
        </div>`).join('')}</div>` : ''}
    </details>`;
}

function watchCountry() {
  return localStorage.getItem('vesper_country') || homeRegion(navigator.languages);
}

function renderWatchSection(details) {
  const section = document.getElementById('watchSection');
  const country = watchCountry();
  const { groups, link } = watchOptions(details, country);
  const countries = watchCountries(details, [country, homeRegion(navigator.languages)]);
  const countryName = countries.find(c => c.code === country).name;
  const loaded = Boolean(details['watch/providers']);

  // A few logos on the closed row, so often there's no need to open it
  const logos = [...new Set(groups.flatMap(group => group.services.map(s => tmdbImage(s.logo, 'w92'))))].filter(Boolean).slice(0, 3);

  section.innerHTML = `
    <summary>Where to watch<span class="watch-peek">${logos.map(logo => `<img src="${logo}" alt="">`).join('')}</span></summary>
    <div class="watch-head">
      <label><span>Country</span>
        <select id="watchCountrySelect">
          ${countries.map(c => `<option value="${escapeHtml(c.code)}"${c.code === country ? ' selected' : ''}>${escapeHtml(c.name)}</option>`).join('')}
        </select>
      </label>
    </div>
    ${groups.map(group => `
      <div class="watch-group">
        <h4>${group.label}</h4>
        <ul>${group.services.map(s => {
          const logo = tmdbImage(s.logo, 'w92');
          return `<li>${logo ? `<img src="${logo}" alt="" loading="lazy">` : ''}<span>${escapeHtml(s.name)}</span></li>`;
        }).join('')}</ul>
      </div>`).join('')}
    ${groups.length ? '' : `<p class="watch-empty">${loaded
      ? `No services list this in ${escapeHtml(countryName)} right now.`
      : "Couldn't load where to watch this. Go back and open it again."}</p>`}
    <p class="watch-credit">
      ${link ? `<a href="${escapeHtml(link)}" target="_blank" rel="noopener">See watch options on TMDB</a>` : ''}
      <span>Availability data from JustWatch</span>
    </p>
  `;
  document.getElementById('watchCountrySelect').onchange = async (e) => {
    const code = e.target.value;
    const name = e.target.selectedOptions[0].textContent;
    localStorage.setItem('vesper_country', code);
    renderWatchSection(details);
    document.getElementById('watchCountrySelect').focus();
    if (currentUser && await saveSettings({ country: code })) showNotice(`Film alerts now use release dates for ${name}`);
  };
}

/* ==========================================================================
   Writing a post
   ========================================================================== */
let draft = { title: null, score: 0 };
let titleSearchTimer = null;

/* title: { id, type, title, poster_path }, or nothing to let them pick one */
function openComposer(title = null, heading = 'New post') {
  if (!requireAuth('Please sign in to post.')) return;
  document.getElementById('postModalTitle').textContent = heading;
  document.getElementById('postText').value = '';
  document.getElementById('postSpoiler').checked = false;
  document.getElementById('postSearch').value = '';
  openTypingPane('postModal');
  setDraftScore(0);
  setDraftTitle(title);
}

function closeComposer() {
  closeTypingPane('postModal');
}

function setDraftTitle(title) {
  draft.title = title;
  document.getElementById('postPick').hidden = Boolean(title);
  document.getElementById('postTitle').hidden = !title;
  document.getElementById('postResults').innerHTML = '';
  if (title) {
    const poster = tmdbImage(title.poster_path, 'w185');
    document.getElementById('postTitle').innerHTML = `
      ${poster ? `<img src="${poster}" alt="">` : ''}<strong>${escapeHtml(title.title)}</strong>
      <button type="button" class="link-btn" ${actionAttrs('setDraftTitle', null)}>Change</button>`;
  }
  updateDraftNote();
  document.getElementById(title ? 'postText' : 'postSearch').focus({ preventScroll: true });
}

/* Tapping the chosen star again clears it: stars are optional. */
function setDraftScore(score) {
  draft.score = score === draft.score ? 0 : score;
  document.querySelectorAll('#postStars button').forEach((star, i) => {
    star.classList.toggle('active', i < draft.score);
    star.setAttribute('aria-pressed', i + 1 === draft.score);
  });
  updateDraftNote();
}

function updateDraftNote() {
  const rated = draft.title && (userActivityData.ratings || []).some(r =>
    Number(r.tmdb_id) === Number(draft.title.id) && (!r.type || r.type === draft.title.type));
  document.getElementById('postNote').hidden = !(rated && draft.score);
}

function searchDraftTitle() {
  clearTimeout(titleSearchTimer);
  const query = document.getElementById('postSearch').value.trim();
  const results = document.getElementById('postResults');
  if (!query) {
    results.innerHTML = '';
    return;
  }
  titleSearchTimer = setTimeout(async () => {
    showLoading(results, 'person', 3, 'button');
    let html;
    try {
      const res = await fetch(`/api/search?query=${encodeURIComponent(query)}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const found = ((await res.json()).results || []).filter(r => ['movie', 'tv'].includes(r.media_type)).slice(0, 5);
      html = found.map(r => {
        const title = r.title || r.name || 'Untitled';
        const poster = tmdbImage(r.poster_path, 'w92');
        const year = String(r.release_date || r.first_air_date || '').slice(0, 4);
        return `<button type="button" ${actionAttrs('setDraftTitle', { id: r.id, type: r.media_type, title, poster_path: r.poster_path || '' })}>
          ${poster ? `<img src="${poster}" alt="">` : '<span class="no-poster"></span>'}<span>${escapeHtml(title)} <small>${escapeHtml(year)}</small></span></button>`;
      }).join('') || '<p>No films or shows match that.</p>';
    } catch (e) {
      console.error('Title search failed:', e);
      html = "<p>Couldn't search. Check your connection and try again.</p>";
    }
    // Ignore an answer to something they've since typed over
    if (!draft.title && document.getElementById('postSearch').value.trim() === query) results.innerHTML = html;
  }, 300);
}

async function submitPost() {
  const { title, score } = draft;
  const text = document.getElementById('postText').value.trim();
  if (!title) return showError('Pick a film or show first.');
  if (!text && !score) return showError('Write something or give it some stars.');
  const button = document.getElementById('postSubmit');
  setBusy(button, true);
  try {
    const about = { tmdb_id: title.id, media_type: title.type, spoiler: document.getElementById('postSpoiler').checked };
    if (score) await postJson('/api/ratings', { ...about, score, review: text });
    else await postJson('/api/comments', { ...about, content: text, media_title: title.title });
    closeComposer();
    postsChanged();
  } catch (e) {
    console.error('Posting failed:', e);
    showError("Couldn't post that. Check your connection and try again.");
  } finally {
    setBusy(button, false);
  }
}

/* ==========================================================================
   Posts, the same on Home and on a title's page
   ========================================================================== */
const ICONS = {
  like: '<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 0 0-7.8 7.8l1 1.1L12 21.2l7.8-7.7 1-1.1a5.5 5.5 0 0 0 0-7.8z"/>',
  reply: '<path d="M21 11.5a8.4 8.4 0 0 1-12.3 7.4L3 21l2.1-5.7A8.4 8.4 0 1 1 21 11.5z"/>',
  save: '<path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/>',
  remove: '<polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>'
};
const icon = (name) => `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name]}</svg>`;

function personAction(uid, tab = 'posts') {
  return uid === 'vesper' ? actionAttrs('aboutBot') : actionAttrs('openProfile', uid, tab);
}

function postCard(entry, { onTitlePage = false } = {}) {
  const { user, titles, kind, id } = entry;
  const name = user.display_name || 'Someone';
  const person = personAction(user.uid);
  const mine = currentUser && user.uid === currentUser.uid;
  const [first] = titles;
  const saved = kind === 'saved' || kind === 'watched'; // something they did, not something they wrote

  const actions = [
    saved ? '' : `<button type="button" data-like="${kind}-${Number(id)}" aria-pressed="${Boolean(entry.liked)}" aria-label="Like" ${actionAttrs('toggleLike', kind, id)}>${icon('like')}<span>${Number(entry.likes) || ''}</span></button>`,
    kind === 'commented' ? `<button type="button" aria-expanded="false" aria-label="Reply" ${actionAttrs('toggleThread', id, first.tmdb_id, first.type)}>${icon('reply')}<span>${Number(entry.replies) || ''}</span></button>` : '',
    onTitlePage || titles.length > 1 ? '' : `<button type="button" data-save-id="${Number(first.tmdb_id)}" aria-label="Save ${escapeHtml(first.title)}" ${actionAttrs('toggleSaved', first, saved ? user.uid : null)}>${icon('save')}</button>`,
    mine && !saved ? `<button type="button" aria-label="Delete post" ${actionAttrs(kind === 'rated' ? 'deleteUserRating' : 'deleteUserComment', id)}>${icon('remove')}</button>` : '',
    currentUser && !mine && !saved && !user.bot ? `<button type="button" aria-label="More about this post" ${actionAttrs('openMenu', { uid: user.uid, name, kind, id })}>${rowIcon('more')}</button>` : ''
  ].join('');

  return `
    <article class="post">
      <button type="button" class="post-avatar" ${person} aria-label="${user.bot ? 'About the Vesper bot' : `${escapeHtml(name)}'s profile`}"><img src="${safeImageUrl(user.photo_url, defaultAvatar(user.uid))}" alt="" referrerpolicy="no-referrer"></button>
      <div class="post-main">
        <p class="post-head"><button type="button" class="post-name" ${person}>${escapeHtml(name)}</button>${user.bot ? '<span class="bot-label">Bot</span>' : ''}${saved ? `<span>${kind} ${titles.length > 1 ? `${titles.length} titles` : 'this'}</span>` : ''}<time datetime="${escapeHtml(entry.at)}">${timeAgo(entry.at)}</time></p>
        ${entry.score ? `<p class="post-stars" role="img" aria-label="${escapeHtml(entry.score)} out of 5 stars">${renderStarRating(entry.score)}</p>` : ''}
        ${!entry.text ? '' : entry.spoiler && !mine && !isWatched(first.tmdb_id, first.type) ? spoilerCover(entry.text, first) : `<p class="post-text">${escapeHtml(entry.text)}</p>`}
        ${onTitlePage ? '' : titles.length > 1 ? postPosters(titles, personAction(user.uid, kind === 'watched' ? 'watched' : 'films')) : postTitle(first)}
        ${actions ? `<div class="post-actions">${actions}</div>` : ''}
        <div class="post-thread" hidden></div>
      </div>
    </article>`;
}

function postTitle(title) {
  const poster = tmdbImage(title.poster_path, 'w185');
  return `
    <button type="button" class="post-title" ${actionAttrs('openDetailsPage', title.tmdb_id, title.type || 'movie')}>
      ${poster ? `<img src="${poster}" alt="" loading="lazy">` : '<span class="no-poster"></span>'}
      <span><strong>${escapeHtml(title.title)}</strong><small>${title.type === 'tv' ? 'TV show' : 'Movie'}</small></span>
    </button>`;
}

function postPosters(titles, person) {
  const shown = titles.slice(0, 4);
  return `
    <div class="post-posters">
      ${shown.map(t => {
        const poster = tmdbImage(t.poster_path, 'w185');
        return `<button type="button" ${actionAttrs('openDetailsPage', t.tmdb_id, t.type || 'movie')} aria-label="${escapeHtml(t.title)}">${poster ? `<img src="${poster}" alt="" loading="lazy">` : escapeHtml(t.title)}</button>`;
      }).join('')}
      ${titles.length > shown.length ? `<button type="button" ${person}>+${titles.length - shown.length} more</button>` : ''}
    </div>`;
}

async function toggleLike(kind, id) {
  const on = this.getAttribute('aria-pressed') !== 'true';
  const show = (liked) => document.querySelectorAll(`[data-like="${kind}-${Number(id)}"]`).forEach(button => {
    if ((button.getAttribute('aria-pressed') === 'true') === liked) return;
    const count = button.querySelector('span');
    button.setAttribute('aria-pressed', liked);
    count.textContent = Math.max(0, Number(count.textContent) + (liked ? 1 : -1)) || '';
  });
  show(on);
  this.disabled = true;
  try {
    await postJson('/api/like', { kind, id, on });
  } catch (e) {
    console.error('Like failed:', e);
    show(!on);
    showError("Couldn't save your like. Check your connection and try again.");
  } finally {
    this.disabled = false;
  }
}

async function toggleThread(id, tmdbId, mediaType) {
  const thread = this.closest('.post').querySelector('.post-thread');
  thread.hidden = !thread.hidden;
  this.setAttribute('aria-expanded', !thread.hidden);
  if (thread.hidden) return;
  thread.innerHTML = `
    <div class="replies"></div>
    <form class="reply-form">
      <textarea rows="1" maxlength="2000" aria-label="Your reply" placeholder="Write a reply"></textarea>
      <button type="submit" class="g-btn">Reply</button>
    </form>`;
  const count = this.querySelector('span');
  const list = thread.querySelector('.replies');
  const form = thread.querySelector('form');
  const load = async () => {
    try {
      const res = await apiFetch(`/api/comments?tmdb_id=${Number(tmdbId)}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const replies = (await res.json()).filter(c => Number(c.parent_id) === Number(id)).reverse();
      count.textContent = replies.length || '';
      list.innerHTML = replies.map(replyCard).join('');
    } catch (e) {
      console.error('Loading replies failed:', e);
      list.innerHTML = "<p>Couldn't load the replies.</p>";
    }
  };
  form.onsubmit = async (e) => {
    e.preventDefault();
    const box = form.querySelector('textarea');
    const button = form.querySelector('button');
    const content = box.value.trim();
    if (!content) return;
    setBusy(button, true);
    try {
      await postJson('/api/comments', { tmdb_id: tmdbId, media_type: mediaType, content, parent_id: id });
      box.value = '';
      await load();
    } catch (err) {
      console.error('Reply failed:', err);
      showError("Couldn't post your reply. Check your connection and try again.");
    } finally {
      setBusy(button, false);
    }
  };
  form.querySelector('textarea').focus();
  if (Number(count.textContent)) showLoading(list, 'person', Math.min(3, Number(count.textContent)));
  await load();
}

function replyCard(reply) {
  const mine = currentUser && reply.user_id === currentUser.uid;
  return `
    <div class="reply">
      <img src="${safeImageUrl(reply.user_photo, defaultAvatar(reply.user_id))}" alt="" referrerpolicy="no-referrer">
      <p><strong>${escapeHtml(reply.user_name)}</strong> <time>${timeAgo(reply.created_at)}</time><span>${escapeHtml(reply.content)}</span></p>
      ${mine ? `<button type="button" class="icon-btn" aria-label="Delete reply" ${actionAttrs('deleteUserComment', reply.id)}>${icon('remove')}</button>`
        : currentUser && reply.user_id !== 'vesper' ? `<button type="button" class="icon-btn" aria-label="More about this reply" ${actionAttrs('openMenu', { uid: reply.user_id, name: reply.user_name, kind: 'commented', id: reply.id })}>${rowIcon('more')}</button>` : ''}
    </div>`;
}

const detailsOpen = () => document.getElementById('detailsPage').style.display !== 'none';

/* Redraw whichever lists of posts are on screen. */
async function postsChanged() {
  if (detailsOpen()) loadTitlePosts();
  redrawProfile();
  loadFeed();
  await loadUserActivity();
  if (currentWatchlistView === 'activity') renderActivity();
}

async function loadTitlePosts() {
  const context = currentDetailsContext;
  let html;
  try {
    const res = await apiFetch(`/api/posts?tmdb_id=${context.id}&type=${encodeURIComponent(context.mediaType)}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const posts = await res.json();
    posts.forEach(post => { post.titles[0].type = context.mediaType; });
    html = posts.map(post => postCard(post, { onTitlePage: true })).join('') || '<p class="quiet">No posts yet. Seen it? Say what you thought.</p>';
  } catch (e) {
    console.error('Loading posts failed:', e);
    html = `<p class="quiet">Couldn't load the posts.</p>`;
  }
  const list = document.getElementById('titlePosts');
  if (list && currentDetailsContext === context) list.innerHTML = html;
}

/* ==========================================================================
   Custom Watch Reminder Modal Logic
   ========================================================================== */
let currentReminderTmdbId = null;
let currentReminderMediaTitle = '';
let currentReminderMediaType = 'movie';
let currentReminderPosterPath = '';
let editingReminderId = null;

function openReminderModal(id, title, mediaType = 'movie', posterPath = '', existingReminderId = null, existingRemindAt = '', existingNote = '') {
  if (!requireAuth("Please sign in to set watch reminders.")) return;
  currentReminderTmdbId = id;
  currentReminderMediaTitle = title;
  currentReminderMediaType = mediaType;
  currentReminderPosterPath = posterPath;
  editingReminderId = existingReminderId;

  const titleEl = document.getElementById('reminderModalTitle');
  if (titleEl) {
    titleEl.textContent = existingReminderId ? 'Change reminder' : 'Remind me';
    document.getElementById('reminderFilm').textContent = `${title}, at 8 pm or whenever you like`;
  }
  
  const dtInput = document.getElementById('reminderDatetimeInput');
  const noteEl = document.getElementById('reminderNoteInput');

  if (existingRemindAt && dtInput) {
    dtInput.value = toLocalInput(existingRemindAt);
  } else {
    setReminderPreset('tonight');
  }

  if (noteEl) {
    noteEl.value = existingNote || '';
  }

  openTypingPane('reminderModal');
}

function closeReminderModal() {
  closeTypingPane('reminderModal');
  editingReminderId = null;
}

function setReminderPreset(preset) {
  const dtInput = document.getElementById('reminderDatetimeInput');
  if (!dtInput) return;

  const now = new Date();
  let target = new Date();

  if (preset === 'tonight') {
    target.setHours(20, 0, 0, 0);
    if (target <= now) target.setDate(target.getDate() + 1);
  } else if (preset === 'tomorrow') {
    target.setDate(target.getDate() + 1);
    target.setHours(20, 0, 0, 0);
  } else if (preset === 'friday') {
    const day = target.getDay(); // 0 is Sun, 5 is Fri
    let daysUntilFriday = (5 - day + 7) % 7;
    if (daysUntilFriday === 0 && target.getHours() >= 20) daysUntilFriday = 7;
    target.setDate(target.getDate() + daysUntilFriday);
    target.setHours(20, 0, 0, 0);
  } else if (preset === 'saturday') {
    const day = target.getDay(); // 6 is Sat
    let daysUntilSat = (6 - day + 7) % 7;
    if (daysUntilSat === 0 && target.getHours() >= 20) daysUntilSat = 7;
    target.setDate(target.getDate() + daysUntilSat);
    target.setHours(20, 0, 0, 0);
  }

  const pad = (n) => String(n).padStart(2, '0');
  const yyyy = target.getFullYear();
  const mm = pad(target.getMonth() + 1);
  const dd = pad(target.getDate());
  const hh = pad(target.getHours());
  const min = pad(target.getMinutes());
  dtInput.value = `${yyyy}-${mm}-${dd}T${hh}:${min}`;
}

function titleLink(id, mediaType) {
  return `${location.origin}/t/${mediaType}-${id}`;
}

function openGoogleCalendarReminderDirect(title, tmdbId, remindAt, note) {
  if (!remindAt) return showError('No reminder date/time found.');
  const startDate = new Date(remindAt);
  if (isNaN(startDate.getTime())) return showError('Invalid date/time.');
  
  const endDate = new Date(startDate.getTime() + 2 * 60 * 60 * 1000);
  const formatGCal = (d) => d.toISOString().replace(/-|:|\.\d\d\d/g, "");
  const dates = `${formatGCal(startDate)}/${formatGCal(endDate)}`;
  const calTitle = `Watch: ${title}`;
  const details = `${note || ''}\n\n${titleLink(tmdbId, currentDetailsContext.mediaType)}`;

  const gcalUrl = `https://calendar.google.com/calendar/render?action=TEMPLATE&text=${encodeURIComponent(calTitle)}&dates=${dates}&details=${encodeURIComponent(details)}`;
  window.open(gcalUrl, '_blank', 'noopener');
}

function openGoogleCalendarReminder() {
  const dtInput = document.getElementById('reminderDatetimeInput');
  const noteInput = document.getElementById('reminderNoteInput');
  if (!dtInput || !dtInput.value) return showError('Please select a date and time first.');

  const startDate = new Date(dtInput.value);
  if (isNaN(startDate.getTime())) return showError('Invalid date/time.');
  
  const endDate = new Date(startDate.getTime() + 2 * 60 * 60 * 1000);

  const formatGCal = (d) => d.toISOString().replace(/-|:|\.\d\d\d/g, "");
  const dates = `${formatGCal(startDate)}/${formatGCal(endDate)}`;
  const title = `Watch: ${currentReminderMediaTitle}`;
  const details = `${noteInput ? noteInput.value : ''}\n\n${titleLink(currentReminderTmdbId, currentReminderMediaType)}`;

  const gcalUrl = `https://calendar.google.com/calendar/render?action=TEMPLATE&text=${encodeURIComponent(title)}&dates=${dates}&details=${encodeURIComponent(details)}`;
  window.open(gcalUrl, '_blank', 'noopener');
}

async function saveReminderFromModal() {
  if (!currentUser) return;
  if (!currentReminderTmdbId) return;

  const dtInput = document.getElementById('reminderDatetimeInput');
  const noteInput = document.getElementById('reminderNoteInput');
  const remindAt = dtInput ? dtInput.value : '';
  const note = noteInput ? noteInput.value.trim() : '';

  if (!remindAt) return showError('Please select a date and time for your reminder.');

  const button = document.getElementById('reminderSave');
  setBusy(button, true);
  try {
    const remindAtUtc = new Date(remindAt).toISOString();
    const res = await apiFetch(editingReminderId ? '/api/reminders/update' : '/api/reminders', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(editingReminderId
        ? { reminder_id: editingReminderId, remind_at: remindAtUtc, note }
        : {
            tmdb_id: currentReminderTmdbId,
            media_title: currentReminderMediaTitle,
            media_type: currentReminderMediaType,
            poster_path: currentReminderPosterPath,
            remind_at: remindAtUtc,
            note
          })
    });

    if (res.ok) {
      const wasEditing = Boolean(editingReminderId);
      closeReminderModal();
      showNotice(wasEditing ? 'Reminder changed' : 'Reminder set');
      await loadUserReminders();
      if (currentWatchlistView === 'activity') renderActivity();
      if (currentDetailsContext && currentDetailsContext.id === currentReminderTmdbId) {
        openDetailsPage(currentDetailsContext.id, currentDetailsContext.mediaType, currentDetailsContext.details);
      }
    } else {
      const data = await res.json().catch(() => ({}));
      showError('Failed to set reminder: ' + (data.error || 'Server error'));
    }
  } catch (e) {
    showError('Error setting reminder: ' + e.message);
  } finally {
    setBusy(button, false);
  }
}

async function deleteUserReminder(reminderId, reloadDetailsTmdbId = null, mediaType = 'movie') {
  if (!currentUser) return;
  if (!(await askToConfirm('Delete this reminder?', 'Delete reminder'))) return;

  try {
    const res = await apiFetch('/api/reminders/delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ reminder_id: reminderId })
    });
    if (res.ok) {
      await loadUserReminders();
      if (currentWatchlistView === 'activity') renderActivity();
      if (reloadDetailsTmdbId && currentDetailsContext && currentDetailsContext.id === reloadDetailsTmdbId) {
        openDetailsPage(reloadDetailsTmdbId, mediaType, currentDetailsContext.details);
      }
    } else {
      const data = await res.json().catch(() => ({}));
      showError('Failed to delete reminder: ' + (data.error || 'Server error'));
    }
  } catch (e) {
    showError('Error deleting reminder: ' + e.message);
  }
}

function renderStarRating(score) {
  const num = Math.min(5, Math.max(0, Math.round(score || 0)));
  let stars = '';
  for (let i = 1; i <= 5; i++) {
    const isFilled = i <= num;
    stars += `<svg width="14" height="14" viewBox="0 0 24 24" fill="${isFilled ? '#f59e0b' : 'var(--g-border)'}" style="vertical-align:middle; margin-right:1px;"><path d="M12 17.27L18.18 21l-1.64-7.03L22 9.24l-7.19-.61L12 2 9.19 8.63 2 9.24l5.46 4.73L5.82 21z"/></svg>`;
  }
  return stars;
}

async function deletePost(path, body) {
  closePane();
  if (!(await askToConfirm('Delete this post?', 'Delete post'))) return;
  try {
    await postJson(path, body);
    postsChanged();
  } catch (e) {
    console.error('Deleting failed:', e);
    showError("Couldn't delete that. Check your connection and try again.");
  }
}

const deleteUserRating = (id) => deletePost('/api/ratings/delete', { rating_id: id });
const deleteUserComment = (id) => deletePost('/api/comments/delete', { comment_id: id });

/* ==========================================================================
   Social & Friends Logic
   ========================================================================== */
let userConnections = [];

async function loadSocialData() {
  showLoading(document.getElementById('friendsList'), 'person', 2, '.person-row');
  showLoading(document.getElementById('userSearchResults'), 'person', 4, '.person-row');
  loadInvite().catch(() => {});
  await loadFriendsList();
  await searchPublicUsers();
}

/* Tap the person to see their profile; the icon adds or removes them. */
function personRow(user, isFriend) {
  const name = escapeHtml(user.display_name);
  const asked = friendRequests.sent.includes(user.uid);
  const [label, look, action] = isFriend ? [`Remove ${name}`, 'person-remove', actionAttrs('disconnectUser', user.uid, user.display_name)]
    : asked ? [`Cancel your request to ${name}`, 'clock', actionAttrs('dropRequest', user.uid)]
      : [`Add ${name}`, 'person-add', actionAttrs('connectUser', user.uid)];
  return `
    <div class="person-row">
      <button type="button" class="person-open" ${actionAttrs('openProfile', user.uid)}>
        <img src="${safeImageUrl(user.photo_url, defaultAvatar(user.uid))}" alt="" referrerpolicy="no-referrer">
        <span>${name}${asked ? '<small>Request sent</small>' : ''}</span>
      </button>
      <button type="button" class="icon-btn" aria-label="${label}" title="${label}" ${action}>${rowIcon(look)}</button>
    </div>`;
}

async function searchPublicUsers() {
  const queryInput = document.getElementById('userSearchInput');
  const query = queryInput ? queryInput.value.trim() : '';

  const resultsDiv = document.getElementById('userSearchResults');
  // A new search starts afresh; reloading the same one leaves the names in place
  showLoading(resultsDiv, 'person', 4, resultsDiv.dataset.query === query && '.person-row');
  resultsDiv.dataset.query = query;

  try {
    const res = await apiFetch(`/api/users/search?query=${encodeURIComponent(query)}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const users = await res.json();
    if (resultsDiv.dataset.query !== query) return;

    // Friends and people who have asked are already listed above
    const availableUsers = users.filter(u => ![...userConnections, ...friendRequests.incoming].some(c => c.uid === u.uid));

    if (availableUsers.length === 0) {
      resultsDiv.innerHTML = `<p style="color:var(--g-subtext); font-size:0.85rem;">Nobody else found.</p>`;
      return;
    }

    resultsDiv.innerHTML = availableUsers.map(u => personRow(u, false)).join('');
  } catch (e) {
    console.error('Finding people failed:', e);
    if (resultsDiv.dataset.query === query) resultsDiv.innerHTML = `<p class="quiet">Couldn't load people. Check your connection and try again.</p>`;
  }
}

async function loadFriendsList() {
  if (!currentUser) return;
  const listDiv = document.getElementById('friendsList');
  const badge = document.getElementById('friendsCountBadge');
  try {
    const [res, asking] = await Promise.all([apiFetch('/api/connections'), apiFetch('/api/requests')]);
    if (!res.ok || !asking.ok) throw new Error(`HTTP ${res.status}`);
    userConnections = await res.json();
    friendRequests = await asking.json();
    drawRequests();

    if (badge) badge.innerText = userConnections.length;

    if (userConnections.length === 0) {
      listDiv.innerHTML = `<p style="color:var(--g-subtext); font-size:0.85rem;">No friends yet. Send your link to someone, or find them below.</p>`;
      return;
    }

    listDiv.innerHTML = userConnections.map(f => personRow(f, true)).join('');
  } catch (e) {
    console.error('Loading friends failed:', e);
    listDiv.innerHTML = `<p class="quiet">Couldn't load your friends. Check your connection and try again.</p>`;
  }
}

const connectUser = (uid) => changeFriend(uid, 'request');

async function disconnectUser(uid, name) {
  if (await askToConfirm(`Remove ${name} from your friends?`, 'Remove')) await changeFriend(uid, 'remove');
}

/* A person's own page: what they posted, liked and saved. */
let shownProfile = null; // whose page is drawn, or null while it loads
let profileRun = 0;

const profileOpen = () => document.getElementById('profilePage').style.display !== 'none';

async function openProfile(uid = currentUser && currentUser.uid, tab = 'posts') {
  if (!requireAuth('Please sign in to see profiles.')) return;
  const box = document.getElementById('profileContent');
  const redrawing = profileOpen() && shownProfile === uid;
  const run = ++profileRun;
  openPage({ name: 'profile', id: uid });
  if (!redrawing) {
    shownProfile = null;
    showLoading(box, 'profile', 1);
  }
  try {
    const res = await apiFetch(`/api/profile?uid=${encodeURIComponent(uid)}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const profile = await res.json();
    if (run !== profileRun) return;
    drawProfile(profile, tab);
    shownProfile = uid;
  } catch (e) {
    console.error('Loading a profile failed:', e);
    if (run !== profileRun) return;
    if (redrawing) return showError("Couldn't refresh this page. Check your connection and try again.");
    box.innerHTML = `<div class="empty-state"><p>Couldn't load this page. Check your connection and try again.</p>
      <button type="button" class="g-btn g-btn-secondary" ${actionAttrs('openProfile', uid, tab)}>Try again</button></div>`;
  }
}

function drawProfile(profile, tab) {
  const { user } = profile;
  const name = user.display_name || 'Someone';
  const button = profile.is_me ? '<button type="button" class="g-btn g-btn-secondary" onclick="openSettings()">Settings</button>'
    : profile.blocked ? `<button type="button" class="g-btn g-btn-secondary" ${actionAttrs('unblockPerson', user.uid, name)}>Unblock</button>`
      : { friends: `<button type="button" class="g-btn g-btn-secondary" ${actionAttrs('disconnectUser', user.uid, name)}>Friends</button>`,
        sent: `<button type="button" class="g-btn g-btn-secondary" title="Cancel request" ${actionAttrs('dropRequest', user.uid)}>Request sent</button>`,
        received: `<button type="button" class="g-btn" ${actionAttrs('acceptFriend', user.uid)}>Accept request</button>`
      }[profile.state] || (profile.private ? '' : `<button type="button" class="g-btn" ${actionAttrs('connectUser', user.uid)}>${rowIcon('person-add')}Add friend</button>`);
  const more = profile.is_me || profile.blocked || user.uid === 'vesper' ? ''
    : `<button type="button" class="icon-btn" aria-label="More about ${escapeHtml(name)}" title="More" ${actionAttrs('openMenu', { uid: user.uid, name })}>${rowIcon('more')}</button>`;
  const joined = profile.joined ? new Date(`${profile.joined}T12:00`).toLocaleDateString(undefined, { month: 'long', year: 'numeric' }) : '';
  const box = document.getElementById('profileContent');
  box.innerHTML = `
    <div class="profile-head">
      <img src="${safeImageUrl(user.photo_url, defaultAvatar(user.uid))}" alt="" referrerpolicy="no-referrer">
      <div>${more}${button}</div>
    </div>
    <h2 class="profile-name">${escapeHtml(name)}</h2>
    ${profile.blocked ? `<p class="quiet">You blocked ${escapeHtml(name)}. You can't see each other.</p>` : profile.private
      ? `<p class="quiet">Only friends can see what ${escapeHtml(name)} posts and saves.</p>`
      : `<p class="profile-facts"><span><strong>${Number(profile.friends)}</strong> ${profile.friends === 1 ? 'friend' : 'friends'}</span><span>Joined ${escapeHtml(joined)}</span></p>
        ${profile.is_friend ? `<button type="button" class="link-btn profile-pick" ${actionAttrs('openPick', user.uid)}>${rowIcon('dice')}Pick something for us</button>` : ''}
        <div class="profile-tabs" role="tablist">
          ${['posts', 'likes', 'films', 'watched'].map(key => `<button type="button" role="tab" id="profileTab-${key}" aria-controls="profileList" ${actionAttrs('showProfileTab', key)}>${{ posts: 'Posts', likes: 'Likes', films: 'Watchlist', watched: 'Watched' }[key]}</button>`).join('')}
        </div>
        <div id="profileList" role="tabpanel"></div>`}`;
  profileData = profile;
  if (!profile.private && !profile.blocked) showProfileTab(tab);
}

let profileData = null;

function showProfileTab(tab) {
  const { is_me: mine, user } = profileData;
  document.querySelectorAll('.profile-tabs button').forEach(button => {
    const on = button.id === `profileTab-${tab}`;
    button.setAttribute('aria-selected', on);
    button.tabIndex = on ? 0 : -1;
  });
  const list = document.getElementById('profileList');
  list.setAttribute('aria-labelledby', `profileTab-${tab}`);
  const posters = tab === 'films' || tab === 'watched';
  list.className = posters ? 'media-grid' : '';
  const items = profileData[tab];
  if (!items.length) {
    const none = {
      posts: mine ? "You haven't posted yet." : 'No posts yet.',
      likes: mine ? 'Posts you like will show here.' : 'No likes yet.',
      films: mine ? 'Films and shows you save will show here.' : 'Nothing saved yet.',
      watched: mine ? 'Films and shows you mark as watched will show here.' : 'Nothing watched yet.'
    };
    list.className = '';
    list.innerHTML = `<p class="quiet profile-none">${none[tab]}</p>`;
  } else if (posters) {
    list.replaceChildren(...items.map(item => createMediaCard(item, mine ? {} : { friendUid: user.uid })));
  } else {
    list.innerHTML = items.map(entry => postCard(entry)).join('');
  }
  updateSaveButtons();
}

/* After a change elsewhere: draw the open profile again, on the same tab. */
function redrawProfile() {
  if (!profileOpen() || !shownProfile) return;
  const on = document.querySelector('.profile-tabs [aria-selected="true"]');
  return openProfile(shownProfile, on ? on.id.replace('profileTab-', '') : 'posts');
}

// Arrow keys move between the tabs, as in other tab lists
document.addEventListener('keydown', e => {
  if (!e.target.closest('.profile-tabs') || !['ArrowLeft', 'ArrowRight'].includes(e.key)) return;
  const tabs = [...document.querySelectorAll('.profile-tabs button')];
  const next = tabs[(tabs.indexOf(e.target) + (e.key === 'ArrowRight' ? 1 : tabs.length - 1)) % tabs.length];
  next.click();
  next.focus();
});

/* ==========================================================================
   Home
   ========================================================================== */
function loadHome() {
  renderUpcoming();
  showHomeStart();
  loadFeed();
}

function showHomeStart() {
  document.getElementById('homeStart').hidden = listState !== 'ready' || watchlist.length > 0;
}

const FIND_FRIENDS = `<p>Add a friend to see what they're saving and watching.</p><button type="button" class="g-btn g-btn-secondary" onclick="switchTab('social')"><svg class="icon" aria-hidden="true"><use href="#i-person-add"/></svg>Find friends</button>`;

function drawFeed() {
  const { entries, hasFriends } = lastFeed;
  document.getElementById('feedList').innerHTML = entries.map(entry => postCard(entry)).join('')
    + (hasFriends ? (entries.length ? '' : '<div class="feed-empty"><p>Nothing from your friends yet.</p></div>') : `<div class="feed-empty">${FIND_FRIENDS}</div>`);
  updateSaveButtons();
}

async function loadFeed() {
  const list = document.getElementById('feedList');
  const message = (text, action = '') => { list.innerHTML = `<div class="feed-empty"><p>${text}</p>${action}</div>`; };
  showLoading(list, 'post', 4, '.post-name');
  const token = signInToken();
  try {
    const [feedRes, friendsRes] = await Promise.all([apiFetch('/api/feed'), apiFetch('/api/connections')]);
    if (!feedRes.ok || !friendsRes.ok) throw new Error(`HTTP ${feedRes.status}`);
    const fresh = { entries: await feedRes.json(), hasFriends: (await friendsRes.json()).length > 0 };
    if (token !== signInToken()) return; // signed out meanwhile
    lastFeed = fresh;
    keepOfflineCopy();
    // Don't wipe a reply that's being written
    if (![...list.querySelectorAll('textarea, input')].some(field => field.value.trim())) drawFeed();
  } catch (e) {
    console.error('Error loading the feed:', e);
    if (list.querySelector('.post')) return; // keep the posts from last time
    message("Couldn't load this. Check your connection and try again.", '<button type="button" class="g-btn g-btn-secondary" onclick="loadFeed()">Try again</button>');
  }
}

async function loadSuggestions() {
  const section = document.getElementById('suggestionsSection');
  section.hidden = !watchlist.length;
  showLoading(document.getElementById('suggestionsRow'), 'card', 8, '.title-card-open');
  try {
    const res = watchlist.length ? await apiFetch('/api/for-you') : null;
    if (res && !res.ok) throw new Error(`HTTP ${res.status}`);
    const suggestions = res ? await res.json() : [];
    section.hidden = !suggestions.length || !document.getElementById('pill-trending').classList.contains('active');
    document.getElementById('suggestionsRow').replaceChildren(...suggestions.map(item => createMediaCard(item)));
  } catch (e) {
    console.error('Error loading suggestions:', e);
    section.hidden = true;
  }
}

/* Buttons built with actionAttrs(). Only functions listed here can be called. */
/* A long description is cut short on a phone until they ask for the rest. */
function showOverview() {
  document.getElementById('titleOverview').classList.add('is-open');
  this.hidden = true;
}

const ACTIONS = {
  openPlace, openDetailsPage, goBack, openProfile, showProfileTab, connectUser, disconnectUser,
  pickFilm, openComposer, setDraftTitle, toggleLike, toggleThread, toggleSaved, deleteUserRating, deleteUserComment,
  toggleWatched, showSpoiler, tickSeason, setEpisodes, acceptFriend, dropRequest, openMenu, chooseReport, sendReport, blockPerson, unblockPerson,
  showOverview, settleReport, closeAccount, shareTitle, openTogether, planTogether, openPick, nextPick, openPicked, askPicked,
  openReminderModal, deleteUserReminder, openGoogleCalendarReminderDirect, aboutBot
};

document.addEventListener('click', (e) => {
  const button = e.target.closest('[data-action]');
  if (!button || !Object.hasOwn(ACTIONS, button.dataset.action) || button.ariaBusy === 'true') return;
  const work = ACTIONS[button.dataset.action].apply(button, JSON.parse(button.dataset.args));
  // Not disabled: that would lose the keyboard's place when a question closes
  if (work instanceof Promise && button.matches('.icon-btn, .g-btn')) {
    button.setAttribute('aria-busy', 'true');
    work.finally(() => button.removeAttribute('aria-busy'));
  }
});

/* Global Modal Dismissal on Outside Backdrop Click & Escape Key */
window.addEventListener('click', (e) => {
  // A stray tap mustn't lose the recovery code: it's only shown once
  if (e.target && e.target.classList.contains('modal-overlay') && e.target.id !== 'codeModal') {
    closeSheet(e.target);
  }
});

window.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    document.querySelectorAll('.modal-overlay:not(#codeModal)').forEach(modal => {
      if (modal.style.display !== 'none') closeSheet(modal);
    });
  }
});

/* Touch Drag Gesture to Dismiss Mobile Modal Bottom Sheets (Header & Handle Only) */
/* On phones, pull a sheet down from anywhere on it to close it, like any other app. */
function initBottomSheetTouchGestures() {
  document.querySelectorAll('.modal-overlay').forEach(overlay => {
    if (overlay.id === 'codeModal') return; // shown once, so a stray swipe mustn't lose it
    const card = overlay.querySelector('.modal-card');
    let start = null;
    let pulled = 0;
    let trail = []; // the last moments of the pull, to tell a flick from a slow drag

    const settle = (closing) => {
      start = null;
      card.style.transition = 'transform 0.2s ease-out';
      card.style.transform = closing ? 'translateY(100%)' : 'translateY(0)';
      setTimeout(() => {
        if (start) return; // caught again on its way back
        if (closing) closeSheet(overlay);
        overlay.classList.remove('is-dragged');
        card.style.transition = '';
        card.style.transform = '';
      }, 200);
    };

    card.addEventListener('touchstart', e => {
      pulled = 0;
      start = null;
      if (window.innerWidth > 900 || e.touches.length > 1) return;
      if (overlay.classList.contains('typing-pane') && window.scrollY > 0) return;
      // Partway down a list, a downward swipe is just scrolling
      for (let part = e.target; part !== card; part = part.parentElement) if (part.scrollTop > 0) return;
      start = { x: e.touches[0].clientX, y: e.touches[0].clientY };
      trail = [{ y: start.y, at: e.timeStamp }];
    }, { passive: true });

    card.addEventListener('touchmove', e => {
      if (!start) return;
      const down = e.touches[0].clientY - start.y;
      const across = Math.abs(e.touches[0].clientX - start.x);
      if (!pulled) {
        if (down < 0 || across > Math.max(down, 8) || e.touches.length > 1) start = null;
        if (!start || down < 6) return;
        overlay.classList.add('is-dragged');
        card.style.transition = 'none';
      }
      if (e.cancelable) e.preventDefault();
      pulled = Math.max(1, down);
      trail = [...trail.filter(point => e.timeStamp - point.at < 100), { y: e.touches[0].clientY, at: e.timeStamp }];
      card.style.transform = `translateY(${pulled}px)`;
    }, { passive: false });

    card.addEventListener('touchend', async e => {
      if (!start || !pulled) return;
      const recent = trail.filter(point => e.timeStamp - point.at < 100);
      // Speed while moving: the gap before the finger lifts isn't part of the flick
      const flicked = pulled > 30 && recent.length > 1 && (recent.at(-1).y - recent[0].y) / (recent.at(-1).at - recent[0].at) > 0.4;
      if (!flicked && pulled < Math.min(140, card.offsetHeight / 3)) return settle(false);
      const written = [...card.querySelectorAll('textarea')].some(box => box.value.trim());
      if (!written) return settle(true);
      settle(false);
      if (await askToConfirm("Discard what you've written?", 'Discard')) closeSheet(overlay);
    });
    card.addEventListener('touchcancel', () => { if (start && pulled) settle(false); });
  });
}

/* However a sheet is closed, do what its own Close button does. */
function closeSheet(overlay) {
  overlay.querySelector('.modal-close-btn').click();
}

/* Pull down at the top of a screen to reload what's on it */
async function refreshScreen() {
  if (isOffline || !navigator.onLine) {
    if (navigator.onLine) await startSession();
    else showNotice("You're offline.");
    return;
  }
  if (document.getElementById('detailsPage').style.display !== 'none') {
    if (currentDetailsContext) await loadTitlePosts();
    return;
  }
  if (profileOpen()) return redrawProfile();
  if (adminOpen()) return loadAdmin();
  const category = document.querySelector('#searchTab .discover-pill.active');
  await {
    home: () => Promise.all([loadWatchlist(), loadFeed()]),
    watchlist: loadWatchlist,
    search: () => document.getElementById('searchInput').value.trim() ? searchMedia() : loadDiscoverCategory(category ? category.id.replace('pill-', '') : 'trending'),
    social: loadSocialData,
    inbox: openInbox
  }[activeTab]();
}

function initPullToRefresh() {
  const view = document.getElementById('mainAppView');
  const spinner = Object.assign(document.createElement('div'), { className: 'pull-refresh', innerHTML: '<span></span>' });
  spinner.setAttribute('aria-hidden', 'true');
  view.append(spinner);
  const ENOUGH = 70;
  let start = null;
  let pulled = 0;
  let loading = false;

  const place = distance => { spinner.style.transform = distance ? `translateY(${distance - 56}px) rotate(${distance * 4}deg)` : ''; };
  const reset = () => {
    start = null;
    pulled = 0;
    spinner.classList.remove('is-pulling', 'is-ready');
    if (!loading) place(0);
  };

  view.addEventListener('touchstart', e => {
    // A reload would wipe a reply that's half written
    const replying = [...view.querySelectorAll('textarea')].some(box => box.value.trim());
    start = !loading && !replying && e.touches.length === 1 && window.scrollY <= 0
      ? { x: e.touches[0].clientX, y: e.touches[0].clientY } : null;
  }, { passive: true });

  view.addEventListener('touchmove', e => {
    if (!start) return;
    const down = e.touches[0].clientY - start.y;
    const across = Math.abs(e.touches[0].clientX - start.x);
    if (!pulled && (down < 0 || across > down || e.touches.length > 1)) { // scrolling, or swiping a row of posters
      start = null;
      return;
    }
    if (down < 8 && !pulled) return;
    if (e.cancelable) e.preventDefault();
    pulled = Math.max(1, Math.min(down * 0.5, 100));
    spinner.classList.add('is-pulling');
    spinner.classList.toggle('is-ready', pulled >= ENOUGH);
    place(pulled);
  }, { passive: false });

  view.addEventListener('touchcancel', reset);
  view.addEventListener('touchend', async () => {
    if (!start) return;
    loading = pulled >= ENOUGH;
    reset();
    if (!loading) return;
    spinner.classList.add('is-loading');
    spinner.style.transform = 'translateY(14px)';
    try {
      // Long enough to be seen, so a quick reload doesn't look like nothing happened
      await Promise.all([refreshScreen(), new Promise(done => setTimeout(done, 500))]);
    } catch (e) {
      console.error('Refresh failed:', e);
      showError("Couldn't refresh. Check your connection and try again.");
    } finally {
      loading = false;
      spinner.classList.remove('is-loading');
      place(0);
    }
  });
}

initPullToRefresh();
