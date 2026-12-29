// Global Application State
let watchlist = [];
let currentUser = null;
let activeTab = 'watchlist';
let currentSelectedFriend = null;
let upcomingTitles = [];
let linkedTitle = titleFromUrl(location.search);

// Live Firebase Configuration for VESPER
const defaultFirebaseConfig = {
  apiKey: "AIzaSyDkEacdASMNvLHHvRMp2g41ckxnT52zJRY",
  authDomain: "swivel-ec2db.firebaseapp.com",
  projectId: "swivel-ec2db",
  storageBucket: "swivel-ec2db.firebasestorage.app",
  messagingSenderId: "47735840508",
  appId: "1:47735840508:web:e40e466c76e8d7b2ea0179",
  measurementId: "G-1DMYTZKRBG"
};

let firebaseInitialized = false;

// Restore cached user session immediately if present
try {
  const cachedUserStr = localStorage.getItem('vesper_current_user');
  if (cachedUserStr) {
    currentUser = JSON.parse(cachedUserStr);
  }
} catch (e) {
  console.warn("Could not parse cached user:", e);
}

window.onload = () => {
  initTheme();
  initBottomSheetTouchGestures();
  watchDialogs();
  // A cached profile only decides what to show while Firebase confirms the
  // sign-in; nothing private loads until it does.
  updateAuthUI(Boolean(currentUser));
  if (currentUser) {
    document.getElementById('landingPage').style.display = 'none';
  } else {
    showLandingPage();
  }
  initFirebase();
};

/* ==========================================================================
   Firebase Authentication & User Management
   ========================================================================== */
function initFirebase() {
  if (typeof firebase === 'undefined') {
    console.warn('Firebase could not be loaded.');
    endSession();
    return;
  }
  if (!firebase.apps.length) firebase.initializeApp(defaultFirebaseConfig);
  firebaseInitialized = true;
  firebase.auth().setPersistence(firebase.auth.Auth.Persistence.LOCAL).catch(() => {});
  setTokenProvider(async (forceRefresh) => {
    const user = firebase.auth().currentUser;
    return user ? user.getIdToken(forceRefresh) : null;
  });
  firebase.auth().onAuthStateChanged((user) => (user ? startSession() : endSession()));
}

function rememberUser(user) {
  currentUser = user;
  localStorage.setItem('vesper_current_user', JSON.stringify(user));
}

async function startSession() {
  try {
    const res = await apiFetch('/api/user/sync', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}'
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    rememberUser(await res.json());
  } catch (e) {
    console.error('Failed to load account:', e);
    endSession();
    showError("You're signed in, but Vesper couldn't load your account. Please try again.");
    return;
  }
  updateAuthUI(true);
  await loadWatchlist();
  enterAppDirectly(activeTab || 'watchlist');
  if (!currentUser.onboarded) openNtfyModal(false);
  if (linkedTitle) {
    openDetailsPage(linkedTitle.id, linkedTitle.type);
    linkedTitle = null;
    history.replaceState(null, '', location.pathname);
  }
}

function endSession() {
  currentUser = null;
  watchlist = [];
  upcomingTitles = [];
  userReminders = [];
  userActivityData = { ratings: [], comments: [] };
  localStorage.removeItem('vesper_current_user');
  updateAuthUI(false);
  showLandingPage();
}

function defaultAvatar(seed) {
  return `https://api.dicebear.com/7.x/avataaars/svg?seed=${encodeURIComponent(seed)}`;
}

function updateAuthUI(isLoggedIn) {
  const loginBtn = document.getElementById('googleLoginBtn');
  const badge = document.getElementById('userProfileBadge');
  const avatar = document.getElementById('userAvatar');
  const userName = document.getElementById('userName');

  // Landing page elements
  const heroCtaBtn = document.getElementById('heroCtaBtn');

  if (isLoggedIn && currentUser) {
    if (loginBtn) loginBtn.style.display = 'none';
    if (badge) badge.style.display = 'inline-flex';
    const avatarUrl = currentUser.photo_url || `https://api.dicebear.com/7.x/avataaars/svg?seed=${encodeURIComponent(currentUser.uid || 'user')}`;
    if (avatar) {
      avatar.src = avatarUrl;
      avatar.onerror = () => {
        avatar.src = `https://api.dicebear.com/7.x/avataaars/svg?seed=${encodeURIComponent(currentUser.uid || 'user')}`;
      };
    }
    const firstName = currentUser.display_name ? currentUser.display_name.trim().split(' ')[0] : 'User';
    if (userName) userName.innerText = firstName;

    // Update modal profile card elements
    const modalAvatar = document.getElementById('modalProfileAvatar');
    const modalName = document.getElementById('modalProfileName');
    const modalEmail = document.getElementById('modalProfileEmail');
    if (modalAvatar) modalAvatar.src = avatarUrl;
    if (modalName) modalName.innerText = currentUser.display_name || 'VESPER Member';
    if (modalEmail) modalEmail.innerText = currentUser.email || '';
    if (heroCtaBtn) {
      heroCtaBtn.textContent = 'Open Vesper';
    }
  } else {
    if (loginBtn) loginBtn.style.display = 'inline-flex';
    if (badge) badge.style.display = 'none';
    if (heroCtaBtn) {
      heroCtaBtn.textContent = 'Sign in with Google';
    }
  }
}

async function loginWithGoogle() {
  if (!firebaseInitialized) {
    showError("Sign-in isn't available right now. Check your connection and reload the page.");
    return;
  }

  const provider = new firebase.auth.GoogleAuthProvider();
  try {
    await firebase.auth().signInWithPopup(provider);
  } catch (e) {
    console.error("Popup sign-in failed, trying redirect:", e);
    try {
      await firebase.auth().signInWithRedirect(provider);
    } catch (err) {
      showError("Sign-in failed: " + err.message);
    }
  }
}

async function logoutFirebase() {
  try {
    if (firebaseInitialized) await firebase.auth().signOut();
  } catch (e) {
    console.warn(e);
  }
  endSession();
}

/* ==========================================================================
   Modals & Onboarding
   ========================================================================== */
function openAboutModal() {
  const modal = document.getElementById('aboutModal');
  if (modal) modal.style.display = 'flex';
}

function closeAboutModal() {
  const modal = document.getElementById('aboutModal');
  if (modal) modal.style.display = 'none';
}

let currentOnboardingStep = 1;

function openNtfyModal(isEdit = false) {
  const modal = document.getElementById('ntfyModal');
  const stepIndicator = document.getElementById('onboardingStepIndicator');
  const wizardView = document.getElementById('onboardingWizardView');
  const settingsView = document.getElementById('accountSettingsView');
  const onboardingFooterNav = document.getElementById('onboardingFooterNav');
  const settingsFooterNav = document.getElementById('settingsFooterNav');
  const modalTitle = document.getElementById('ntfyModalTitle');

  const cleanTopic = sanitizeNtfyTopic(currentUser ? currentUser.ntfy_topic : '');
  const avatarUrl = currentUser ? (currentUser.photo_url || `https://api.dicebear.com/7.x/avataaars/svg?seed=${encodeURIComponent(currentUser.uid || 'user')}`) : 'https://api.dicebear.com/7.x/avataaars/svg?seed=user';
  const firstName = currentUser && currentUser.display_name ? currentUser.display_name.trim().split(' ')[0] : 'there';

  if (!isEdit) {
    // --- ONBOARDING WIZARD MODE ---
    if (modalTitle) modalTitle.innerText = 'Welcome to VESPER';
    if (stepIndicator) stepIndicator.style.display = 'flex';
    if (wizardView) wizardView.style.display = 'block';
    if (settingsView) settingsView.style.display = 'none';
    if (onboardingFooterNav) onboardingFooterNav.style.display = 'block';
    if (settingsFooterNav) settingsFooterNav.style.display = 'none';

    // Step 1 Profile info
    const onboardAvatar = document.getElementById('onboardUserAvatar');
    const onboardGreeting = document.getElementById('onboardGreeting');
    const onboardPublicToggle = document.getElementById('onboardPublicToggle');
    if (onboardAvatar) onboardAvatar.src = avatarUrl;
    if (onboardGreeting) onboardGreeting.innerText = `Welcome, ${firstName}!`;
    if (onboardPublicToggle && currentUser) onboardPublicToggle.checked = currentUser.is_public !== false;

    // Step 2 Setup info
    const topicInput = document.getElementById('ntfyTopicInput');
    if (topicInput) {
      topicInput.value = cleanTopic;
      topicInput.oninput = () => {
        const t = sanitizeNtfyTopic(topicInput.value);
        updateNtfyQRCode(t);
      };
    }
    updateNtfyQRCode(cleanTopic);

    goToOnboardingStep(1);

  } else {
    // --- STANDARD SETTINGS MODE ---
    if (modalTitle) modalTitle.innerText = 'Account & Settings';
    if (stepIndicator) stepIndicator.style.display = 'none';
    if (wizardView) wizardView.style.display = 'none';
    if (settingsView) settingsView.style.display = 'block';
    if (onboardingFooterNav) onboardingFooterNav.style.display = 'none';
    if (settingsFooterNav) settingsFooterNav.style.display = 'flex';

    // Update profile card elements
    const modalAvatar = document.getElementById('modalProfileAvatar');
    const modalName = document.getElementById('modalProfileName');
    const modalEmail = document.getElementById('modalProfileEmail');
    const publicToggle = document.getElementById('publicProfileToggle');
    const settingsTopicInput = document.getElementById('settingsNtfyTopicInput');

    if (modalAvatar) modalAvatar.src = avatarUrl;
    if (modalName) modalName.innerText = (currentUser ? currentUser.display_name : null) || 'VESPER Member';
    if (modalEmail) modalEmail.innerText = (currentUser ? currentUser.email : null) || '';
    if (publicToggle && currentUser) publicToggle.checked = currentUser.is_public !== false;
    if (settingsTopicInput) {
      settingsTopicInput.value = cleanTopic;
      settingsTopicInput.oninput = () => {
        updateNtfySubscribeLink(settingsTopicInput.value.trim());
      };
    }
    updateNtfySubscribeLink(cleanTopic);
    document.getElementById('topicPrivacyNotice').style.display = hasGuessableTopic() ? 'block' : 'none';
  }

  if (modal) modal.style.display = 'flex';
}

function closeNtfyModal() {
  const modal = document.getElementById('ntfyModal');
  if (modal) modal.style.display = 'none';
}

function goToOnboardingStep(stepNum) {
  currentOnboardingStep = stepNum;

  // Step views
  const step1 = document.getElementById('onboardStep1');
  const step2 = document.getElementById('onboardStep2');
  const step3 = document.getElementById('onboardStep3');

  if (step1) step1.style.display = (stepNum === 1) ? 'block' : 'none';
  if (step2) step2.style.display = (stepNum === 2) ? 'block' : 'none';
  if (step3) step3.style.display = (stepNum === 3) ? 'block' : 'none';

  // Step indicators
  const p1 = document.getElementById('stepPill1');
  const p2 = document.getElementById('stepPill2');
  const p3 = document.getElementById('stepPill3');

  if (p1 && p2 && p3) {
    p1.className = 'onboarding-step-pill' + (stepNum === 1 ? ' active' : (stepNum > 1 ? ' completed' : ''));
    p2.className = 'onboarding-step-pill' + (stepNum === 2 ? ' active' : (stepNum > 2 ? ' completed' : ''));
    p3.className = 'onboarding-step-pill' + (stepNum === 3 ? ' active' : '');
  }

  // Footer nav
  const nav1 = document.getElementById('onboardNavStep1');
  const nav2 = document.getElementById('onboardNavStep2');
  const nav3 = document.getElementById('onboardNavStep3');

  if (nav1) nav1.style.display = (stepNum === 1) ? 'flex' : 'none';
  if (nav2) nav2.style.display = (stepNum === 2) ? 'flex' : 'none';
  if (nav3) nav3.style.display = (stepNum === 3) ? 'flex' : 'none';

  // Update QR code if on step 2
  if (stepNum === 2) {
    const topicInput = document.getElementById('ntfyTopicInput');
    const topic = sanitizeNtfyTopic(topicInput ? topicInput.value : '');
    updateNtfyQRCode(topic || myTopic());
  }
}

function updateNtfyQRCode(topic) {
  const clean = sanitizeNtfyTopic(topic);
  const qrBox = document.getElementById('onboardQrImage');
  const subscribeBtn = document.getElementById('onboardSubscribeBtn');
  const ntfyUrl = `https://ntfy.sh/${encodeURIComponent(clean)}`;

  // Drawn here rather than by a web service, so the topic stays private
  if (qrBox) {
    const qr = qrcode(0, 'M');
    qr.addData(ntfyUrl);
    qr.make();
    qrBox.innerHTML = qr.createSvgTag({ cellSize: 4, margin: 8, scalable: true });
  }
  if (subscribeBtn) {
    subscribeBtn.href = ntfyUrl;
  }
}

function copyNtfyLink() {
  const topicInput = document.getElementById('ntfyTopicInput');
  const topic = sanitizeNtfyTopic(topicInput ? topicInput.value : '') || myTopic();
  const url = `https://ntfy.sh/${topic}`;

  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(url).then(() => {
      showCopyLinkFeedback();
    }).catch(() => {
      prompt("Copy your topic link below:", url);
    });
  } else {
    prompt("Copy your topic link below:", url);
  }
}

function showCopyLinkFeedback() {
  const btnText = document.getElementById('copyLinkBtnText');
  if (btnText) {
    const original = btnText.innerText;
    btnText.innerText = 'Copied Link!';
    setTimeout(() => {
      btnText.innerText = original;
    }, 2500);
  }
}

async function skipOnboarding() {
  if (currentUser) {
    try {
      const res = await apiFetch('/api/user/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          onboarded: true
        })
      });
      if (res.ok) {
        rememberUser(await res.json());
      }
    } catch (e) {
      console.warn("Could not save skip state:", e);
    }
  }
  closeNtfyModal();
  enterAppDirectly('watchlist');
}

async function finishOnboarding(preferredTab = 'watchlist') {
  const topicInput = document.getElementById('ntfyTopicInput');
  const publicToggle = document.getElementById('onboardPublicToggle');

  const rawTopic = topicInput ? topicInput.value.trim() : '';
  const ntfy_topic = sanitizeNtfyTopic(rawTopic) || myTopic();
  const is_public = publicToggle ? publicToggle.checked : true;

  if (currentUser) {
    try {
      const res = await apiFetch('/api/user/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ntfy_topic: ntfy_topic,
          is_public: is_public,
          onboarded: true
        })
      });
      if (res.ok) {
        rememberUser(await res.json());
      }
    } catch (e) {
      console.error("Error saving onboarding settings:", e);
    }
  }
  closeNtfyModal();
  enterAppDirectly(preferredTab);
}

async function saveNtfySettings() {
  const topicInput = document.getElementById('settingsNtfyTopicInput');
  const publicToggle = document.getElementById('publicProfileToggle');

  const rawTopic = topicInput ? topicInput.value.trim() : '';
  const ntfy_topic = sanitizeNtfyTopic(rawTopic) || myTopic();
  const is_public = publicToggle ? publicToggle.checked : true;

  if (currentUser) {
    try {
      const res = await apiFetch('/api/user/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ntfy_topic: ntfy_topic,
          is_public: is_public,
          onboarded: true
        })
      });
      if (res.ok) {
        rememberUser(await res.json());
        showNotice('Settings saved');
      } else {
        const data = await res.json().catch(() => ({}));
        showError('Failed to save settings: ' + (data.error || 'Server error'));
        return;
      }
    } catch (e) {
      console.error(e);
      showError('Failed to save settings: ' + e.message);
    }
  }
  closeNtfyModal();
}

function myTopic() {
  return (currentUser && currentUser.ntfy_topic) || '';
}

/* Older accounts got a topic made from their user ID, which others can guess. */
function hasGuessableTopic() {
  return Boolean(currentUser) && myTopic() === `vesper-${currentUser.uid.substring(0, 8)}`;
}

function generatePrivateTopic() {
  const topic = randomTopic();
  document.getElementById('settingsNtfyTopicInput').value = topic;
  updateNtfySubscribeLink(topic);
}

function sanitizeNtfyTopic(val) {
  if (!val) return '';
  let topic = String(val).trim();
  if (topic.includes('ntfy.sh/')) {
    topic = topic.split('ntfy.sh/').pop();
  }
  return topic.replace(/^\/+|\/+$/g, '').replace(/\s+/g, '-');
}

function updateNtfySubscribeLink(topic) {
  const clean = sanitizeNtfyTopic(topic);
  const link = document.getElementById('ntfySubscribeLink');
  if (link && clean) {
    link.href = `https://ntfy.sh/${encodeURIComponent(clean)}`;
  }
}

async function sendTestPushAlert(isOnboarding = false) {
  const inputId = isOnboarding ? 'ntfyTopicInput' : 'settingsNtfyTopicInput';
  const topicInput = document.getElementById(inputId);
  const rawTopic = topicInput ? topicInput.value.trim() : '';
  const topic = sanitizeNtfyTopic(rawTopic) || myTopic();
  if (topicInput) topicInput.value = topic;

  const statusEl = isOnboarding ? document.getElementById('onboardTestStatus') : null;
  const testBtn = isOnboarding ? document.getElementById('onboardTestBtn') : null;

  if (statusEl) {
    statusEl.className = 'onboard-test-status';
    statusEl.innerText = 'Dispatching test alert...';
  }
  if (testBtn) testBtn.disabled = true;

  let delivered = false;

  try {
    const res = await apiFetch('/api/ntfy/test', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ntfy_topic: topic })
    });
    delivered = res.ok;
  } catch (e) {
    console.error(e);
  }

  if (testBtn) testBtn.disabled = false;

  if (delivered) {
    if (statusEl) {
      statusEl.className = 'onboard-test-status success';
      statusEl.innerText = '✅ Delivered! Check your ntfy app.';
    } else {
      showNotice('Test notification sent. Check your ntfy app.');
    }
  } else {
    if (statusEl) {
      statusEl.className = 'onboard-test-status error';
      statusEl.innerText = '⚠️ Could not reach ntfy.sh. Check topic.';
    } else {
      showError('Test push notification could not be delivered. Please verify topic.');
    }
  }
}

/* ==========================================================================
   Tab Navigation & Landing Page Routing
   ========================================================================== */
function requireAuth(customMessage = "Please sign in with Google to access the dashboard and perform actions.") {
  if (!currentUser) {
    showLandingPage();
    showNotice(customMessage);
    loginWithGoogle();
    return false;
  }
  return true;
}

function showLandingPage() {
  const landing = document.getElementById('landingPage');
  const mainApp = document.getElementById('mainAppView');
  if (landing) landing.style.display = 'flex';
  if (mainApp) mainApp.style.display = 'none';
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

function enterAppDirectly(preferredTab = 'watchlist') {
  if (!currentUser) {
    loginWithGoogle();
    return;
  }
  const landing = document.getElementById('landingPage');
  const mainApp = document.getElementById('mainAppView');
  if (landing) landing.style.display = 'none';
  if (mainApp) mainApp.style.display = 'block';
  switchTab(preferredTab);
}

function switchTab(tabName) {
  if (!currentUser) {
    showLandingPage();
    loginWithGoogle();
    return;
  }
  const landing = document.getElementById('landingPage');
  const mainApp = document.getElementById('mainAppView');
  if (landing) landing.style.display = 'none';
  if (mainApp) mainApp.style.display = 'block';

  activeTab = tabName;
  document.querySelectorAll('.tab-page').forEach(el => el.classList.remove('active'));
  document.querySelectorAll('.nav-tab').forEach(el => el.classList.remove('active'));

  if (tabName === 'watchlist') {
    document.getElementById('watchlistTab').classList.add('active');
    document.getElementById('tabWatchlist').classList.add('active');
    renderWatchlist();
  } else if (tabName === 'search') {
    document.getElementById('searchTab').classList.add('active');
    document.getElementById('tabSearch').classList.add('active');
    const container = document.getElementById('searchResults');
    if (!container || !container.children.length || container.querySelector('.empty-state')) {
      loadDiscoverCategory('trending');
    }
  } else if (tabName === 'social') {
    document.getElementById('socialTab').classList.add('active');
    document.getElementById('tabSocial').classList.add('active');
    loadSocialData();
  } else if (tabName === 'recs') {
    document.getElementById('recsTab').classList.add('active');
    document.getElementById('tabRecs').classList.add('active');
    loadRecommendations();
  }

  closeDetailsPage();
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

function closeDetailsPage() {
  document.getElementById('detailsPage').style.display = 'none';
  document.querySelector('.main-content-wrapper').style.display = 'block';
}

function openDetailsView() {
  document.querySelector('.main-content-wrapper').style.display = 'none';
  document.getElementById('detailsPage').style.display = 'block';
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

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
  const iconSun = document.getElementById('themeIconSun');
  const iconMoon = document.getElementById('themeIconMoon');
  const toggleBtn = document.getElementById('themeToggleBtn');
  if (iconSun && iconMoon) {
    if (theme === 'light') {
      iconSun.style.display = 'block';
      iconMoon.style.display = 'none';
      if (toggleBtn) toggleBtn.setAttribute('title', 'Switch to Dark Mode');
    } else {
      iconSun.style.display = 'none';
      iconMoon.style.display = 'block';
      if (toggleBtn) toggleBtn.setAttribute('title', 'Switch to Light Mode');
    }
  }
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
      const remCount = document.getElementById('userRemindersCount');
      if (remCount) remCount.innerText = (userReminders || []).length;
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
      const rCount = document.getElementById('userRatingsCount');
      const cCount = document.getElementById('userCommentsCount');
      if (rCount) rCount.innerText = (userActivityData.ratings || []).length;
      if (cCount) cCount.innerText = (userActivityData.comments || []).length;
    }
  } catch (e) {
    console.error("Error loading user activity:", e);
  }
  return userActivityData;
}

function filterWatchlistView(viewType) {
  currentWatchlistView = viewType;
  
  // Update active pill styling
  ['all', 'movie', 'tv', 'reminders', 'rated', 'commented'].forEach(type => {
    const pill = document.getElementById(`pill-watch-${type}`);
    if (pill) {
      if (type === viewType) pill.classList.add('active');
      else pill.classList.remove('active');
    }
  });

  renderUpcoming();
  const titleEl = document.getElementById('watchlistSectionTitle');

  if (viewType === 'reminders') {
    if (titleEl) titleEl.innerText = 'Scheduled Watch Reminders';
    renderUserReminders();
  } else if (viewType === 'rated') {
    if (titleEl) titleEl.innerText = 'My Rated Movies & Shows';
    renderUserRatings();
  } else if (viewType === 'commented') {
    if (titleEl) titleEl.innerText = 'My Comments & Discussions';
    renderUserComments();
  } else {
    if (titleEl) titleEl.innerText = 'My Watchlist';
    renderWatchlist();
  }
}

async function loadWatchlist() {
  try {
    const res = await apiFetch('/api/watchlist');
    if (res.ok) {
      watchlist = await res.json();
    }
  } catch (e) {
    console.warn("Could not load watchlist from server:", e);
  }
  loadUpcoming();
  await Promise.all([loadUserActivity(), loadUserReminders()]);
  if (currentWatchlistView === 'reminders') renderUserReminders();
  else if (currentWatchlistView === 'rated') renderUserRatings();
  else if (currentWatchlistView === 'commented') renderUserComments();
  else renderWatchlist();
}

async function loadUpcoming() {
  try {
    const res = await apiFetch('/api/upcoming');
    if (res.ok) upcomingTitles = await res.json();
  } catch (e) {
    console.warn('Could not load upcoming releases:', e);
  }
  renderUpcoming();
}

function renderUpcoming() {
  const section = document.getElementById('upcomingSection');
  section.hidden = currentWatchlistView !== 'all' || upcomingTitles.length === 0;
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
  container.innerHTML = '';

  let filtered = watchlist;
  if (currentWatchlistView === 'movie') {
    filtered = watchlist.filter(i => (i.type || i.media_type) === 'movie');
  } else if (currentWatchlistView === 'tv') {
    filtered = watchlist.filter(i => (i.type || i.media_type) === 'tv');
  }

  const countBadge = document.getElementById('count');
  if (countBadge) countBadge.innerText = filtered.length;

  if (filtered.length === 0) {
    container.innerHTML = `
      <div class="empty-state">
        <svg width="48" height="48" viewBox="0 0 24 24"><path d="M17 3H7c-1.1 0-1.99.9-1.99 2L5 21l7-3 7 3V5c0-1.1-.9-2-2-2z"/></svg>
        <p>${currentWatchlistView === 'all' ? 'Nothing saved yet. Find something to watch and tap the bookmark on its poster.' : 'Nothing saved here yet.'}</p>
        <button type="button" class="g-btn" onclick="switchTab('search')">Find titles</button>
      </div>
    `;
    return;
  }

  filtered.forEach(item => {
    const card = createMediaCard(item);
    container.appendChild(card);
  });
}

/* The list redraws its own filter box, so put the cursor back in the new one. */
function filterActivity(input, render) {
  const cursor = input.selectionStart;
  render(input.value);
  const redrawn = document.querySelector('.activity-search-box input');
  redrawn.focus();
  redrawn.setSelectionRange(cursor, cursor);
}

function renderUserRatings(searchQuery = '') {
  const container = document.getElementById('watchlist');
  if (!container) return;
  container.classList.add('activity-list-mode');
  container.innerHTML = '';

  let ratings = userActivityData.ratings || [];
  if (searchQuery) {
    const q = searchQuery.toLowerCase();
    ratings = ratings.filter(r => (r.title || '').toLowerCase().includes(q) || (r.review || '').toLowerCase().includes(q));
  }

  const countBadge = document.getElementById('count');
  if (countBadge) countBadge.innerText = (userActivityData.ratings || []).length;

  if (ratings.length === 0 && !searchQuery) {
    container.innerHTML = `
      <div class="empty-state">
        <svg width="48" height="48" viewBox="0 0 24 24" fill="#f59e0b"><path d="M12 17.27L18.18 21l-1.64-7.03L22 9.24l-7.19-.61L12 2 9.19 8.63 2 9.24l5.46 4.73L5.82 21z"/></svg>
        <p>You haven't rated any movies or TV shows yet.<br>Click on any title in Discover or Watchlist to leave a rating!</p>
      </div>
    `;
    return;
  }

  const feedWrapper = document.createElement('div');
  feedWrapper.className = 'activity-feed-container';

  // Search filter bar
  const headerRow = document.createElement('div');
  headerRow.className = 'activity-feed-header';
  headerRow.innerHTML = `
    <div style="font-size:0.85rem; color:var(--g-subtext); font-weight:600;">
      Showing ${ratings.length} rated title${ratings.length !== 1 ? 's' : ''}
    </div>
    <div class="activity-search-box">
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
      <input type="text" placeholder="Filter reviews by title or keyword..." value="${escapeHtml(searchQuery)}" aria-label="Filter this list" oninput="filterActivity(this, renderUserRatings)">
    </div>
  `;
  feedWrapper.appendChild(headerRow);

  if (ratings.length === 0 && searchQuery) {
    feedWrapper.innerHTML += `<div class="empty-state" style="padding:2rem;"><p>No reviews match "${escapeHtml(searchQuery)}".</p></div>`;
    container.appendChild(feedWrapper);
    return;
  }

  ratings.forEach(r => {
    const row = document.createElement('div');
    row.className = 'activity-row-item';
    const posterUrl = tmdbImage(r.poster_path, 'w500');
    const mediaType = r.type || 'movie';
    const badgeLabel = mediaType === 'tv' ? 'TV SHOW' : 'MOVIE';
    const dateStr = r.updated_at ? r.updated_at.substring(0, 10) : '';

    row.onclick = (e) => {
      if (!e.target.closest('.activity-row-actions')) openDetailsPage(r.tmdb_id, mediaType);
    };

    row.innerHTML = `
      <div class="activity-row-left">
        ${posterUrl ? `<img src="${posterUrl}" class="activity-poster-thumb" alt="Poster">` : `<div class="activity-poster-thumb" style="display:flex;align-items:center;justify-content:center;color:var(--g-subtext);font-size:0.7rem;">No Img</div>`}
        <div class="activity-row-info">
          <div class="activity-row-title-row">
            <h4 class="activity-row-title">${escapeHtml(r.title || `Media #${r.tmdb_id}`)}</h4>
            <span class="activity-row-badge">${badgeLabel}</span>
          </div>
          <div class="activity-row-content">
            <span class="activity-row-score">${renderStarRating(r.score)} ${r.score}/5</span>
            ${r.review ? `<span class="activity-row-snippet">"${escapeHtml(r.review)}"</span>` : ''}
          </div>
          <span class="activity-row-date">${dateStr}</span>
        </div>
      </div>
      <div class="activity-row-actions">
        <button class="activity-pill-btn" ${actionAttrs('openDetailsPage', r.tmdb_id, mediaType)}>
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>
          Details
        </button>
        <button class="activity-icon-btn" ${actionAttrs('deleteUserRating', r.id, r.tmdb_id)} title="Delete Rating">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
        </button>
      </div>
    `;
    feedWrapper.appendChild(row);
  });

  container.appendChild(feedWrapper);
}

function renderUserComments(searchQuery = '') {
  const container = document.getElementById('watchlist');
  if (!container) return;
  container.classList.add('activity-list-mode');
  container.innerHTML = '';

  let comments = userActivityData.comments || [];
  if (searchQuery) {
    const q = searchQuery.toLowerCase();
    comments = comments.filter(c => (c.title || '').toLowerCase().includes(q) || (c.content || '').toLowerCase().includes(q));
  }

  const countBadge = document.getElementById('count');
  if (countBadge) countBadge.innerText = (userActivityData.comments || []).length;

  if (comments.length === 0 && !searchQuery) {
    container.innerHTML = `
      <div class="empty-state">
        <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>
        <p>You haven't posted any comments or replies yet.<br>Join the discussion on any movie or TV show!</p>
      </div>
    `;
    return;
  }

  const feedWrapper = document.createElement('div');
  feedWrapper.className = 'activity-feed-container';

  // Search filter bar
  const headerRow = document.createElement('div');
  headerRow.className = 'activity-feed-header';
  headerRow.innerHTML = `
    <div style="font-size:0.85rem; color:var(--g-subtext); font-weight:600;">
      Showing ${comments.length} comment${comments.length !== 1 ? 's' : ''}
    </div>
    <div class="activity-search-box">
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
      <input type="text" placeholder="Filter comments by title or message..." value="${escapeHtml(searchQuery)}" aria-label="Filter this list" oninput="filterActivity(this, renderUserComments)">
    </div>
  `;
  feedWrapper.appendChild(headerRow);

  if (comments.length === 0 && searchQuery) {
    feedWrapper.innerHTML += `<div class="empty-state" style="padding:2rem;"><p>No comments match "${escapeHtml(searchQuery)}".</p></div>`;
    container.appendChild(feedWrapper);
    return;
  }

  comments.forEach(c => {
    const row = document.createElement('div');
    row.className = 'activity-row-item';
    const posterUrl = tmdbImage(c.poster_path, 'w500');
    const mediaType = c.type || 'movie';
    const badgeLabel = mediaType === 'tv' ? 'TV SHOW' : 'MOVIE';
    const dateStr = c.created_at ? c.created_at.substring(0, 16) : '';

    row.onclick = (e) => {
      if (!e.target.closest('.activity-row-actions')) openDetailsPage(c.tmdb_id, mediaType);
    };

    row.innerHTML = `
      <div class="activity-row-left">
        ${posterUrl ? `<img src="${posterUrl}" class="activity-poster-thumb" alt="Poster">` : `<div class="activity-poster-thumb" style="display:flex;align-items:center;justify-content:center;color:var(--g-subtext);font-size:0.7rem;">No Img</div>`}
        <div class="activity-row-info">
          <div class="activity-row-title-row">
            <h4 class="activity-row-title">${escapeHtml(c.title || `Media #${c.tmdb_id}`)}</h4>
            <span class="activity-row-badge">${badgeLabel}</span>
          </div>
          <div class="activity-row-content">
            <span style="color:var(--g-text); line-height:1.4;">"${escapeHtml(c.content)}"</span>
          </div>
          <span class="activity-row-date">${dateStr}</span>
        </div>
      </div>
      <div class="activity-row-actions">
        <button class="activity-pill-btn" ${actionAttrs('openDetailsPage', c.tmdb_id, mediaType)}>
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>
          Discussion
        </button>
        <button class="activity-icon-btn" ${actionAttrs('deleteUserComment', c.id, c.tmdb_id)} title="Delete Comment">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
        </button>
      </div>
    `;
    feedWrapper.appendChild(row);
  });

  container.appendChild(feedWrapper);
}

function renderUserReminders(searchQuery = '') {
  const container = document.getElementById('watchlist');
  if (!container) return;
  container.classList.add('activity-list-mode');
  container.innerHTML = '';

  let reminders = userReminders || [];
  if (searchQuery) {
    const q = searchQuery.toLowerCase();
    reminders = reminders.filter(r => (r.media_title || '').toLowerCase().includes(q) || (r.note || '').toLowerCase().includes(q));
  }

  const countBadge = document.getElementById('count');
  if (countBadge) countBadge.innerText = (userReminders || []).length;

  if (reminders.length === 0 && !searchQuery) {
    container.innerHTML = `
      <div class="empty-state">
        <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" style="color:var(--g-subtext); margin-bottom:0.75rem;"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
        <p>You don't have any scheduled watch reminders yet.<br>Open a title and choose Remind me to pick a time.</p>
      </div>
    `;
    return;
  }

  const feedWrapper = document.createElement('div');
  feedWrapper.className = 'activity-feed-container';

  // Search filter bar
  const headerRow = document.createElement('div');
  headerRow.className = 'activity-feed-header';
  headerRow.innerHTML = `
    <div style="font-size:0.85rem; color:var(--g-subtext); font-weight:600;">
      Showing ${reminders.length} scheduled reminder${reminders.length !== 1 ? 's' : ''}
    </div>
    <div class="activity-search-box">
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
      <input type="text" placeholder="Filter reminders by title or note..." value="${escapeHtml(searchQuery)}" aria-label="Filter this list" oninput="filterActivity(this, renderUserReminders)">
    </div>
  `;
  feedWrapper.appendChild(headerRow);

  if (reminders.length === 0 && searchQuery) {
    feedWrapper.innerHTML += `<div class="empty-state" style="padding:2rem;"><p>No reminders match "${escapeHtml(searchQuery)}".</p></div>`;
    container.appendChild(feedWrapper);
    return;
  }

  reminders.forEach(r => {
    const row = document.createElement('div');
    row.className = 'activity-row-item';
    const posterUrl = tmdbImage(r.poster_path, 'w500');
    const mediaType = r.media_type || 'movie';
    const badgeLabel = mediaType === 'tv' ? 'TV SHOW' : 'MOVIE';
    
    // Format remind_at date nicely
    let formattedTime = r.remind_at || '';
    try {
      const d = new Date(r.remind_at);
      if (!isNaN(d.getTime())) {
        formattedTime = d.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' }) + ' at ' + d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
      }
    } catch (e) {}

    row.onclick = (e) => {
      if (!e.target.closest('.activity-row-actions')) openDetailsPage(r.tmdb_id, mediaType);
    };

    row.innerHTML = `
      <div class="activity-row-left">
        ${posterUrl ? `<img src="${posterUrl}" class="activity-poster-thumb" alt="Poster">` : `<div class="activity-poster-thumb" style="display:flex;align-items:center;justify-content:center;color:var(--g-subtext);font-size:0.7rem;">No Img</div>`}
        <div class="activity-row-info">
          <div class="activity-row-title-row">
            <h4 class="activity-row-title">${escapeHtml(r.media_title || `Media #${r.tmdb_id}`)}</h4>
            <span class="activity-row-badge">${badgeLabel}</span>
          </div>
          <div class="activity-row-content">
            <span class="reminder-scheduled-badge">⏰ ${escapeHtml(formattedTime)}</span>
            ${r.note ? `<span class="activity-row-snippet">"${escapeHtml(r.note)}"</span>` : ''}
          </div>
        </div>
      </div>
      <div class="activity-row-actions">
        <button class="activity-pill-btn" ${actionAttrs('openDetailsPage', r.tmdb_id, mediaType)}>
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>
          Details
        </button>
        <button class="activity-icon-btn" ${actionAttrs('deleteUserReminder', r.id)} title="Delete Reminder">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
        </button>
      </div>
    `;
    feedWrapper.appendChild(row);
  });

  container.appendChild(feedWrapper);
}

function isSaved(id) {
  return watchlist.some(i => parseInt(i.tmdb_id) === parseInt(id));
}

/* Redraw whatever shows saved titles after the list changes. */
function watchlistChanged() {
  if (['all', 'movie', 'tv'].includes(currentWatchlistView)) renderWatchlist();
  updateSaveButtons();
}

/* Every save button carries data-save-id, so they all stay in step. */
function updateSaveButtons() {
  document.querySelectorAll('[data-save-id]').forEach(button => {
    const saved = isSaved(button.dataset.saveId);
    button.setAttribute('aria-pressed', saved);
    if (button.dataset.saveText) button.textContent = saved ? 'Saved' : 'Save to watchlist';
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
    'trending': 'Trending This Week',
    'popular_movies': 'Popular Movies',
    'popular_tv': 'Popular TV Series',
    'upcoming': 'Upcoming Releases',
    'now_playing': 'Now In Theaters'
  };

  if (sectionTitle) {
    sectionTitle.innerText = titles[category] || 'Discover';
  }

  document.querySelectorAll('.discover-pill').forEach(pill => pill.classList.remove('active'));
  const activePill = document.getElementById(`pill-${category}`);
  if (activePill) activePill.classList.add('active');

  if (!resultsContainer) return;
  resultsContainer.innerHTML = `
    <div class="empty-state">
      <div class="spinner" style="margin-bottom:1rem;"></div>
      <p>Loading ${titles[category] || 'titles'}...</p>
    </div>
  `;

  try {
    const res = await fetch(`/api/discover?category=${encodeURIComponent(category)}`);
    const data = await res.json();

    if (!res.ok || data.error) {
      resultsContainer.innerHTML = `
        <div class="empty-state">
          <p style="color: var(--g-red);">${escapeHtml(data.error || 'Server error loading discover titles.')}</p>
        </div>
      `;
      return;
    }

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
    resultsContainer.innerHTML = `
      <div class="empty-state">
        <p style="color: var(--g-red);">Error connecting to discover API.</p>
      </div>
    `;
  }
}

/* ==========================================================================
   Backend Proxy Search & Media Cards
   ========================================================================== */
async function searchMedia() {
  const query = document.getElementById('searchInput').value.trim();
  const resultsContainer = document.getElementById('searchResults');
  const sectionTitle = document.getElementById('discoverSectionTitle');

  if (!query) {
    loadDiscoverCategory('trending');
    return;
  }

  document.querySelectorAll('.discover-pill').forEach(pill => pill.classList.remove('active'));
  if (sectionTitle) sectionTitle.innerText = `Search Results for "${query}"`;

  resultsContainer.innerHTML = `
    <div class="loading-box">
      <div class="spinner"></div>
      <p>Searching TMDb for "${escapeHtml(query)}"...</p>
    </div>
  `;

  try {
    const res = await fetch(`/api/search?query=${encodeURIComponent(query)}`);
    const data = await res.json();

    if (!res.ok || data.error) {
      resultsContainer.innerHTML = `
        <div class="empty-state">
          <p style="color: var(--g-red);">${escapeHtml(data.error || 'Server error searching TMDb.')}</p>
        </div>
      `;
      return;
    }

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
    resultsContainer.innerHTML = `
      <div class="empty-state">
        <p style="color: var(--g-red);">Error connecting to backend API. Please check server logs.</p>
      </div>
    `;
  }
}

const BOOKMARK_ICON = '<svg width="18" height="18" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>';

function createMediaCard(item, { friendUid = null } = {}) {
  const id = parseInt(item.tmdb_id || item.id);
  const title = item.title || item.name || 'Untitled';
  const mediaType = item.media_type || item.type || 'movie';
  const year = String(item.release_date || item.first_air_date || item.release_year || '').substring(0, 4);
  const rating = parseFloat(item.vote_average);
  const poster = tmdbImage(item.poster_path, 'w500');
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
      ${because.length ? `<span class="title-card-because">Because you saved ${escapeHtml(because.slice(0, 2).join(' and '))}</span>` : ''}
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

async function openDetailsPage(id, mediaType, localItem = {}) {
  if (!currentUser) {
    showLandingPage();
    loginWithGoogle();
    return;
  }
  openDetailsView();
  const pageContent = document.getElementById('detailsPageContent');
  pageContent.innerHTML = `
    <div class="loading-box">
      <div class="spinner"></div>
      <p>Loading...</p>
    </div>
  `;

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

  currentDetailsContext = { id: parseInt(id), mediaType, details };

  try {
    renderDetailsPage(details, id, mediaType);
  } catch (err) {
    console.error("Error rendering details page:", err);
    pageContent.innerHTML = `
      <div class="empty-state" style="padding:2rem;">
        <p style="color:var(--g-red);">Error loading media details. (${escapeHtml(err.message)})</p>
        <button class="g-btn g-btn-secondary" ${actionAttrs('closeDetailsPage')} style="margin-top:1rem;">Back to Dashboard</button>
      </div>
    `;
  }
}

async function renderDetailsPage(details, id, mediaType) {
  const pageContent = document.getElementById('detailsPageContent');
  const title = details.title || details.name || 'Untitled';
  const tagline = details.tagline || '';
  const overview = details.overview || 'No description available.';
  const posterPath = details.poster_path || '';
  const posterUrl = tmdbImage(posterPath, 'w500');
  const backdropPath = details.backdrop_path || '';
  const backdropUrl = tmdbImage(backdropPath, 'w1280') || posterUrl;
  const rating = details.vote_average ? parseFloat(details.vote_average).toFixed(1) : '';
  const voteCount = details.vote_count ? details.vote_count.toLocaleString() : '';
  const releaseDate = String(details.release_date || details.first_air_date || details.release_year || 'Unknown');
  const genres = details.genres ? details.genres.map(g => g.name) : [];
  const status = details.status || 'N/A';
  const runtime = details.runtime ? `${details.runtime} mins` : (details.number_of_seasons ? `${details.number_of_seasons} Season(s)` : 'N/A');
  const createdBy = (details.created_by && details.created_by.length > 0) ? details.created_by.map(c => c.name).join(', ') : 'N/A';

  // Parse theatrical, digital & physical release dates from TMDB release_dates
  let theatricalDate = '';
  let digitalDate = '';
  let physicalDate = '';
  if (details.release_dates && details.release_dates.results) {
    const usRelease = details.release_dates.results.find(r => r.iso_3166_1 === 'US')
      || details.release_dates.results[0];
    if (usRelease && usRelease.release_dates) {
      // TMDB types: 1=Premiere, 2=Theatrical (limited), 3=Theatrical, 4=Digital, 5=Physical, 6=TV
      const theatrical = usRelease.release_dates.find(d => d.type === 3)
        || usRelease.release_dates.find(d => d.type === 2);
      const digital = usRelease.release_dates.find(d => d.type === 4);
      const physical = usRelease.release_dates.find(d => d.type === 5);
      if (theatrical) theatricalDate = theatrical.release_date.substring(0, 10);
      if (digital) digitalDate = digital.release_date.substring(0, 10);
      if (physical) physicalDate = physical.release_date.substring(0, 10);
    }
  }

  // Build Release Dates Breakdown section (only for movies)
  const releaseDatesHTML = (mediaType === 'movie') ? `
    <div class="details-section-header"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="margin-right:8px; vertical-align:text-bottom;"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>Release Dates Breakdown</div>
    <div class="schedule-list">
      <div class="schedule-row-item">
        <div class="schedule-row-label">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor"><path d="M18 4l2 4h-3l-2-4h-2l2 4h-3l-2-4H9l2 4H8L6 4H4c-1.1 0-1.99.9-1.99 2L2 18c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V4h-4z"/></svg>
          Cinema / Theatrical Release
        </div>
        <span class="schedule-date-pill">${theatricalDate || 'Not announced'}</span>
      </div>
      <div class="schedule-row-item">
        <div class="schedule-row-label">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor"><path d="M21 3H3c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h5v2h8v-2h5c1.1 0 1.99-.9 1.99-2L23 5c0-1.1-.9-2-2-2zm0 14H3V5h18v12z"/></svg>
          Digital / Streaming Release
        </div>
        <span class="schedule-date-pill">${digitalDate || 'Not announced'}</span>
      </div>
      <div class="schedule-row-item">
        <div class="schedule-row-label">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm0 14.5c-2.49 0-4.5-2.01-4.5-4.5S9.51 7.5 12 7.5s4.5 2.01 4.5 4.5-2.01 4.5-4.5 4.5zm0-5.5c-.55 0-1 .45-1 1s.45 1 1 1 1-.45 1-1-.45-1-1-1z"/></svg>
          Physical Disc Release
        </div>
        <span class="schedule-date-pill">${physicalDate || 'Not announced'}</span>
      </div>
    </div>
  ` : '';


  const nextEp = details.next_episode_to_air;
  const lastEp = details.last_episode_to_air;

  // Upcoming Release Notification Box
  const notificationHTML = nextEp ? `
    <div class="upcoming-release-box">
      <div class="upcoming-release-title">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor"><path d="M12 22c1.1 0 2-.9 2-2h-4c0 1.1.9 2 2 2zm6-6v-5c0-3.07-1.63-5.64-4.5-6.32V4c0-.83-.67-1.5-1.5-1.5s-1.5.67-1.5 1.5v.68C7.64 5.36 6 7.92 6 11v5l-2 2v1h16v-1l-2-2z"/></svg>
        UPCOMING RELEASE NOTIFICATION
      </div>
      <div class="upcoming-release-text">
        Season ${nextEp.season_number} Episode ${nextEp.episode_number} ("${escapeHtml(nextEp.name || '')}") is scheduled to air on <strong>${nextEp.air_date}</strong>.
      </div>
    </div>
  ` : '';

  // Season & Release Schedule Rows
  let scheduleRowsHTML = '';
  if (nextEp) {
    scheduleRowsHTML += `
      <div class="schedule-row-item">
        <div class="schedule-row-label">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor"><path d="M21 3H3c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h5v2h8v-2h5c1.1 0 1.99-.9 1.99-2L23 5c0-1.1-.9-2-2-2zm0 14H3V5h18v12z"/></svg>
          Next Episode (Season ${nextEp.season_number} Ep ${nextEp.episode_number})
        </div>
        <span class="schedule-date-pill">${nextEp.air_date}</span>
      </div>
    `;
  }
  if (lastEp) {
    scheduleRowsHTML += `
      <div class="schedule-row-item">
        <div class="schedule-row-label">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor"><path d="M19 4h-1V2h-2v2H8V2H6v2H5c-1.11 0-1.99.9-1.99 2L3 20c0 1.1.89 2 2 2h14c1.1 0 2-.9 2-2V6c0-1.1-.9-2-2-2zm0 16H5V10h14v10z"/></svg>
          Latest Aired (Season ${lastEp.season_number} Ep ${lastEp.episode_number})
        </div>
        <span class="schedule-date-pill">${lastEp.air_date}</span>
      </div>
    `;
  }
  if (details.seasons && details.seasons.length > 0) {
    details.seasons.forEach(s => {
      scheduleRowsHTML += `
        <div class="schedule-row-item">
          <div class="schedule-row-label">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor"><path d="M4 6H2v14c0 1.1.9 2 2 2h14v-2H4V6zm16-4H8c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h12c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2z"/></svg>
            ${escapeHtml(s.name)} (${s.episode_count || 0} episodes)
          </div>
          <span class="schedule-date-pill">${s.air_date || 'TBA'}</span>
        </div>
      `;
    });
  }

  // Featured Cast Avatars (Screenshots 1, 2, 3)
  const castList = (details.credits && details.credits.cast) ? details.credits.cast.slice(0, 10) : [];
  const castHTML = castList.length > 0 ? `
    <div class="details-section-header"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="margin-right:8px; vertical-align:text-bottom;"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>Featured Cast</div>
    <div class="cast-avatar-row">
      ${castList.map(c => `
        <div class="cast-avatar-card">
          <img src="${tmdbImage(c.profile_path, 'w185') || defaultAvatar(c.name)}" class="cast-avatar-img" alt="${escapeHtml(c.name)}">
          <div class="cast-avatar-name">${escapeHtml(c.name)}</div>
          <div class="cast-avatar-role">${escapeHtml(c.character || '')}</div>
        </div>
      `).join('')}
    </div>
  ` : '';

  currentMediaTitle = title;

  // Check if active watch reminder exists for this media
  const existingReminder = (userReminders || []).find(r => parseInt(r.tmdb_id) === parseInt(id));
  const reminderArgs = [id, title, mediaType, posterPath,
    ...(existingReminder ? [existingReminder.id, existingReminder.remind_at, existingReminder.note] : [])];
  let formattedReminderTime = '';
  if (existingReminder) {
    try {
      const d = new Date(existingReminder.remind_at);
      if (!isNaN(d.getTime())) {
        formattedReminderTime = d.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' }) + ' at ' + d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
      } else {
        formattedReminderTime = existingReminder.remind_at;
      }
    } catch (e) {
      formattedReminderTime = existingReminder.remind_at;
    }
  }

  const reminderCardHTML = existingReminder ? `
    <div class="details-reminder-card">
      <div style="display:flex; align-items:center; justify-content:space-between; gap:0.75rem; flex-wrap:wrap;">
        <div style="display:flex; align-items:center; gap:0.75rem; min-width:220px;">
          <div class="details-reminder-icon">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
          </div>
          <div>
            <div style="font-weight:700; font-size:0.95rem; color:var(--g-text);">
              Scheduled Watch Time: <span style="color:var(--g-blue);">${escapeHtml(formattedReminderTime)}</span>
            </div>
            ${existingReminder.note ? `<div style="font-size:0.85rem; color:var(--g-subtext); margin-top:0.2rem; font-style:italic;">"${escapeHtml(existingReminder.note)}"</div>` : '<div style="font-size:0.8rem; color:var(--g-subtext); margin-top:0.2rem;">Push notification alert will be sent automatically.</div>'}
          </div>
        </div>
        <div style="display:flex; align-items:center; gap:0.5rem; flex-wrap:wrap;">
          <button class="activity-pill-btn" ${actionAttrs('openGoogleCalendarReminderDirect', title, id, existingReminder.remind_at, existingReminder.note)} title="Sync / Add event to Google Calendar">
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="margin-right:4px;"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>
            Google Calendar
          </button>
          <button class="activity-pill-btn" ${actionAttrs('openReminderModal', ...reminderArgs)} title="Edit reminder time">
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="margin-right:4px;"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>
            Edit
          </button>
          <button class="activity-icon-btn" ${actionAttrs('deleteUserReminder', existingReminder.id, Number(id), mediaType)} title="Delete Reminder">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
          </button>
        </div>
      </div>
    </div>
  ` : '';

  pageContent.innerHTML = `
    <!-- Main Card Container Frame (Screenshots 1, 2, 3) -->
    <div class="details-main-card">
      
      <!-- Top Card Header & Backdrop -->
      <div class="details-card-header">
        <div class="details-card-backdrop" style="${backdropUrl ? `background-image: url('${backdropUrl}');` : ''}"></div>
        <div class="details-card-hero-info">
          ${posterUrl ? `<img src="${posterUrl}" alt="${escapeHtml(title)}" class="details-card-poster">` : ''}
          <div class="details-card-meta">
            <h2 class="title-heading">${escapeHtml(title)}</h2>
            ${tagline ? `<p class="title-tagline">"${escapeHtml(tagline)}"</p>` : ''}
            <div style="display:flex; align-items:center; gap:0.6rem; flex-wrap:wrap;">
              <span class="media-badge ${mediaType === 'tv' ? 'badge-tv' : 'badge-movie'}" style="position:static;">${mediaType === 'tv' ? 'TV SHOW' : 'MOVIE'}</span>
              ${rating ? `<span style="background:#fbbc04; color:#000; font-weight:700; padding:0.2rem 0.55rem; border-radius:12px; font-size:0.85rem; display:inline-flex; align-items:center; gap:3px;"><svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor"><path d="M12 17.27L18.18 21l-1.64-7.03L22 9.24l-7.19-.61L12 2 9.19 8.63 2 9.24l5.46 4.73L5.82 21z"/></svg>${rating}</span> ${voteCount ? `<span style="color:var(--g-subtext); font-size:0.8rem;">(${voteCount} votes)</span>` : ''}` : ''}
              ${genres.map(g => `<span class="genre-chip">${escapeHtml(g)}</span>`).join('')}
            </div>
          </div>
        </div>
      </div>

      <!-- Card Inner Body -->
      <div class="details-card-body">
        
        <!-- Upcoming Release Notification -->
        ${notificationHTML}

        <!-- Overview Synopsis -->
        <p style="font-size:1rem; line-height:1.65; color:var(--g-text); margin-bottom:1.75rem;">${escapeHtml(overview)}</p>

        <!-- Scheduled Watch Reminder Banner (Placed right here above the Action Row) -->
        ${reminderCardHTML}

        <!-- Action Row Buttons -->
        <div class="details-action-row" style="margin:1.5rem 0 1.5rem 0;">
          <button class="g-btn" id="detailsSaveBtn" data-save-id="${id}" data-save-text="1"></button>
          <button class="g-btn g-btn-secondary" ${actionAttrs('openReminderModal', ...reminderArgs)}>
            ${existingReminder ? 'Change reminder' : 'Remind me'}
          </button>
          <button class="g-btn g-btn-secondary" ${actionAttrs('openRatingModal', id, title)}>Rate and review</button>
          <button class="g-btn g-btn-secondary" ${actionAttrs('openCommentModal', id, title)}>Comment</button>
        </div>

        <section id="watchSection" class="watch-section" aria-labelledby="watchHeading"></section>

        <!-- Release Dates Breakdown (Movies only) -->
        ${releaseDatesHTML}

        <!-- Season & Release Schedule -->
        ${scheduleRowsHTML ? `
          <div class="details-section-header"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="margin-right:8px; vertical-align:text-bottom;"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>Season & Release Schedule</div>
          <div class="schedule-list">
            ${scheduleRowsHTML}
          </div>
        ` : ''}

        <!-- Featured Cast Gallery -->
        ${castHTML}

        <!-- Overview Details Box -->
        <div class="details-section-header"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="margin-right:8px; vertical-align:text-bottom;"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>Overview Details</div>
        <div class="overview-details-box">
          <div class="overview-details-grid">
            <div class="overview-cell">
              <label>RELEASE / FIRST AIR</label>
              <div>${escapeHtml(releaseDate)}</div>
            </div>
            <div class="overview-cell">
              <label>RUNTIME / FORMAT</label>
              <div>${escapeHtml(runtime)}</div>
            </div>
            <div class="overview-cell">
              <label>STATUS</label>
              <div>${escapeHtml(status)}</div>
            </div>
            <div class="overview-cell">
              <label>CREATED BY</label>
              <div>${escapeHtml(createdBy)}</div>
            </div>
          </div>
        </div>

        <!-- Added Reviews & Comments Feed -->
        <div class="comments-section" style="margin-top:2rem;">
          <div class="details-section-header" style="margin-bottom:1rem;">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="margin-right:8px; vertical-align:text-bottom;"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>Community Reviews & Comments
          </div>
          <div id="commentsFeed" class="comments-feed"></div>
        </div>

      </div>
    </div>
  `;

  document.getElementById('detailsSaveBtn').onclick = () => toggleSaved({
    tmdb_id: parseInt(id), type: mediaType, title, poster_path: posterPath,
    vote_average: details.vote_average, release_year: releaseDate === 'Unknown' ? '' : releaseDate, overview
  });
  updateSaveButtons();
  renderWatchSection(details);
  loadCommentsAndRatings(id);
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

  section.innerHTML = `
    <div class="watch-head">
      <h3 id="watchHeading">Where to watch</h3>
      <label>Country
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
          return `<li>${logo ? `<img src="${logo}" alt="" loading="lazy">` : ''}${escapeHtml(s.name)}</li>`;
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
  document.getElementById('watchCountrySelect').onchange = (e) => {
    localStorage.setItem('vesper_country', e.target.value);
    renderWatchSection(details);
    document.getElementById('watchCountrySelect').focus();
  };
}

/* ==========================================================================
   Rating & Review Modal Logic
   ========================================================================== */
let currentRatingTmdbId = null;
let currentCommentTmdbId = null;
let currentReplyParentId = null;
let currentMediaTitle = '';
let selectedScore = 5;

const SCORE_LABELS = {
  1: '1 / 5 — Terrible',
  2: '2 / 5 — Poor',
  3: '3 / 5 — Average',
  4: '4 / 5 — Great',
  5: '5 / 5 — Masterpiece'
};

function previewRatingScore(score) {
  const stars = document.querySelectorAll('#modalStarInput button');
  stars.forEach((star, index) => {
    if (index < score) star.classList.add('active');
    else star.classList.remove('active');
  });
  const label = document.getElementById('modalRatingScoreLabel');
  if (label) label.innerText = SCORE_LABELS[score] || `${score} / 5`;
}

function resetRatingPreview() {
  setRatingScore(selectedScore);
}

function setRatingScore(score) {
  selectedScore = score;
  const stars = document.querySelectorAll('#modalStarInput button');
  stars.forEach((star, index) => {
    if (index < score) star.classList.add('active');
    else star.classList.remove('active');
  });
  const label = document.getElementById('modalRatingScoreLabel');
  if (label) label.innerText = SCORE_LABELS[score] || `${score} / 5`;
}

function openRatingModal(id, title) {
  if (!requireAuth("Please sign in with Google to rate titles.")) return;
  currentRatingTmdbId = id;
  currentMediaTitle = title;
  const modal = document.getElementById('ratingModal');
  const titleEl = document.getElementById('ratingModalTitle');
  if (titleEl) titleEl.innerText = `Rate & Review "${title}"`;
  if (modal) modal.style.display = 'flex';
  setRatingScore(5);
  const reviewEl = document.getElementById('modalReviewText');
  if (reviewEl) reviewEl.value = '';
}

function closeRatingModal() {
  const modal = document.getElementById('ratingModal');
  if (modal) modal.style.display = 'none';
}

async function saveRatingFromModal() {
  if (!currentRatingTmdbId) return;
  if (!requireAuth("Please sign in with Google to rate movies.")) return;
  const reviewText = document.getElementById('modalReviewText').value.trim();

  try {
    const res = await apiFetch('/api/ratings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        tmdb_id: currentRatingTmdbId,
        score: selectedScore,
        review: reviewText
      })
    });
    if (res.ok) {
      closeRatingModal();
      loadCommentsAndRatings(currentRatingTmdbId);
      loadUserActivity();
    } else {
      const data = await res.json();
      showError('Failed to submit rating: ' + (data.error || 'Server error'));
    }
  } catch (e) {
    showError('Failed to submit rating: ' + e.message);
  }
}

/* ==========================================================================
   Comment & Threaded Reply Logic
   ========================================================================== */
function openCommentModal(id, title, parentId = null, replyingToUser = null) {
  if (!requireAuth("Please sign in with Google to post comments.")) return;
  currentCommentTmdbId = id;
  currentReplyParentId = parentId;
  currentMediaTitle = title;
  const modal = document.getElementById('commentModal');
  const titleEl = document.getElementById('commentModalTitle');
  if (titleEl) {
    titleEl.innerText = replyingToUser 
      ? `Reply to @${replyingToUser}`
      : `Post a Comment on "${title}"`;
  }
  if (modal) modal.style.display = 'flex';
  const commentEl = document.getElementById('modalCommentText');
  if (commentEl) {
    commentEl.value = '';
    commentEl.placeholder = replyingToUser 
      ? `Write a reply to @${replyingToUser}...` 
      : `Write a comment or start a discussion...`;
    commentEl.focus();
  }
}

function closeCommentModal() {
  const modal = document.getElementById('commentModal');
  if (modal) modal.style.display = 'none';
  currentReplyParentId = null;
}

async function saveCommentFromModal() {
  if (!currentCommentTmdbId) return;
  if (!requireAuth("Please sign in with Google to post comments.")) return;
  const content = document.getElementById('modalCommentText').value.trim();
  if (!content) return showError('Please enter a comment.');

  try {
    const res = await apiFetch('/api/comments', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        tmdb_id: currentCommentTmdbId,
        content: content,
        parent_id: currentReplyParentId,
        media_title: currentMediaTitle
      })
    });
    if (res.ok) {
      closeCommentModal();
      loadCommentsAndRatings(currentCommentTmdbId);
      loadUserActivity();
    } else {
      const data = await res.json();
      showError('Failed to post comment: ' + (data.error || 'Server error'));
    }
  } catch (e) {
    showError('Failed to post comment: ' + e.message);
  }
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
  if (!requireAuth("Please sign in with Google to set watch reminders.")) return;
  currentReminderTmdbId = id;
  currentReminderMediaTitle = title;
  currentReminderMediaType = mediaType;
  currentReminderPosterPath = posterPath;
  editingReminderId = existingReminderId;

  const modal = document.getElementById('reminderModal');
  const titleEl = document.getElementById('reminderModalTitle');
  if (titleEl) {
    titleEl.innerText = existingReminderId ? `Edit Watch Reminder for "${title}"` : `Set Watch Reminder for "${title}"`;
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

  if (modal) modal.style.display = 'flex';
}

function closeReminderModal() {
  const modal = document.getElementById('reminderModal');
  if (modal) modal.style.display = 'none';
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
  return `${location.origin}/?title=${mediaType}-${id}`;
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
      if (currentWatchlistView === 'reminders') renderUserReminders();
      if (currentDetailsContext && currentDetailsContext.id === currentReminderTmdbId) {
        openDetailsPage(currentDetailsContext.id, currentDetailsContext.mediaType, currentDetailsContext.details);
      }
    } else {
      const data = await res.json().catch(() => ({}));
      showError('Failed to set reminder: ' + (data.error || 'Server error'));
    }
  } catch (e) {
    showError('Error setting reminder: ' + e.message);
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
      if (currentWatchlistView === 'reminders') renderUserReminders();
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

function toggleInlineReplyBox(commentId, userName) {
  if (!requireAuth("Please sign in with Google to reply.")) return;
  const box = document.getElementById(`reply-box-${commentId}`);
  if (!box) return;
  if (box.style.display === 'none' || !box.style.display) {
    box.style.display = 'block';
    const input = box.querySelector('textarea');
    if (input) input.focus();
  } else {
    box.style.display = 'none';
  }
}

async function submitInlineReply(parentId, tmdbId, targetUserId) {
  if (!requireAuth("Please sign in with Google to reply.")) return;
  const box = document.getElementById(`reply-box-${parentId}`);
  const input = box ? box.querySelector('textarea') : null;
  const content = input ? input.value.trim() : '';
  if (!content) return showError('Please enter a reply.');

  try {
    const res = await apiFetch('/api/comments', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        tmdb_id: tmdbId,
        content: content,
        parent_id: parentId,
        target_user_id: targetUserId,
        media_title: currentMediaTitle || 'Media'
      })
    });
    if (res.ok) {
      if (input) input.value = '';
      if (box) box.style.display = 'none';
      loadCommentsAndRatings(tmdbId);
      loadUserActivity();
    } else {
      const data = await res.json();
      showError('Failed to post reply: ' + (data.error || 'Server error'));
    }
  } catch (e) {
    showError('Failed to post reply: ' + e.message);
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

async function loadCommentsAndRatings(tmdbId) {
  const feed = document.getElementById('commentsFeed');
  if (!feed) return;

  try {
    const [ratingsRes, commentsRes] = await Promise.all([
      apiFetch(`/api/ratings?tmdb_id=${tmdbId}`).then(r => r.json()).catch(() => []),
      apiFetch(`/api/comments?tmdb_id=${tmdbId}`).then(r => r.json()).catch(() => [])
    ]);

    const ratings = Array.isArray(ratingsRes) ? ratingsRes : [];
    const comments = Array.isArray(commentsRes) ? commentsRes : [];

    let avgScore = 0;
    if (ratings.length > 0) {
      const sum = ratings.reduce((acc, r) => acc + (parseFloat(r.score) || 0), 0);
      avgScore = (sum / ratings.length).toFixed(1);
    }

    let ratingSummaryHTML = '';
    if (ratings.length > 0) {
      ratingSummaryHTML = `
        <div class="community-rating-card">
          <div class="community-rating-score">
            <span class="score-number">${avgScore}</span>
            <div class="score-stars">
              <div>${renderStarRating(Math.round(avgScore))}</div>
              <span class="score-count">${ratings.length} community review${ratings.length > 1 ? 's' : ''}</span>
            </div>
          </div>
          <button class="g-btn g-btn-secondary" style="font-size:0.8rem; padding:0.35rem 0.85rem;" ${actionAttrs('openRatingModal', tmdbId, currentMediaTitle || 'Media')}>
            <svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor" style="margin-right:4px;"><path d="M12 17.27L18.18 21l-1.64-7.03L22 9.24l-7.19-.61L12 2 9.19 8.63 2 9.24l5.46 4.73L5.82 21z"/></svg>Rate / Edit Your Review
          </button>
        </div>
      `;
    }

    let reviewsHTML = '';
    if (ratings.length > 0) {
      reviewsHTML = `
        <div class="feed-subheading">Community Reviews (${ratings.length})</div>
        <div class="reviews-list" style="display:flex; flex-direction:column; gap:0.75rem; margin-bottom:1.5rem;">
          ${ratings.map(r => {
            const isMyReview = currentUser && (r.user_id === currentUser.uid);
            return `
              <div class="review-card">
                <div class="review-header">
                  <div class="review-user">
                    <img src="${safeImageUrl(r.user_photo, defaultAvatar(r.user_id))}" class="user-avatar-img" style="width:28px; height:28px;">
                    <span class="review-author">${escapeHtml(r.user_name)}</span>
                  </div>
                  <div style="display:flex; align-items:center; gap:0.6rem;">
                    <div class="review-score-stars">
                      ${renderStarRating(r.score)}
                      <span class="review-score-val">${r.score}/5</span>
                    </div>
                    ${isMyReview ? `
                      <button class="item-delete-btn" ${actionAttrs('deleteUserRating', r.id, tmdbId)} title="Delete your review">
                        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
                        Delete
                      </button>
                    ` : ''}
                  </div>
                </div>
                ${r.review ? `<p class="review-content">${escapeHtml(r.review)}</p>` : ''}
                <div class="review-date">${r.updated_at ? r.updated_at.substring(0, 10) : ''}</div>
              </div>
            `;
          }).join('')}
        </div>
      `;
    }

    const topLevelComments = comments.filter(c => !c.parent_id);
    const replyMap = {};
    comments.filter(c => c.parent_id).forEach(reply => {
      if (!replyMap[reply.parent_id]) replyMap[reply.parent_id] = [];
      replyMap[reply.parent_id].push(reply);
    });

    let commentsHTML = '';
    if (topLevelComments.length === 0 && ratings.length === 0) {
      feed.innerHTML = `
        <div class="empty-state" style="padding:2rem 1rem;">
          <p>No reviews or comments yet. Be the first to start the conversation!</p>
        </div>
      `;
      return;
    }

    if (topLevelComments.length > 0) {
      commentsHTML = `
        <div class="feed-subheading">Discussions & Comments (${comments.length})</div>
        <div class="comments-thread-list" style="display:flex; flex-direction:column; gap:1rem;">
          ${topLevelComments.map(c => {
            const replies = replyMap[c.id] || [];
            const isMyComment = currentUser && (c.user_id === currentUser.uid);
            return `
              <div class="comment-card-container">
                <div class="comment-card">
                  <div class="comment-header">
                    <div class="comment-user">
                      <img src="${safeImageUrl(c.user_photo, defaultAvatar(c.user_id))}" class="user-avatar-img" style="width:28px; height:28px;">
                      <span class="comment-author">${escapeHtml(c.user_name)}</span>
                    </div>
                    <span class="comment-date">${c.created_at ? c.created_at.substring(0, 16) : ''}</span>
                  </div>
                  <p class="comment-body">${escapeHtml(c.content)}</p>
                  <div class="comment-actions">
                    <button class="comment-reply-btn" ${actionAttrs('toggleInlineReplyBox', c.id)}>
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 17 4 12 9 7"/><path d="M20 18v-2a4 4 0 0 0-4-4H4"/></svg>
                      Reply ${replies.length > 0 ? `(${replies.length})` : ''}
                    </button>
                    ${isMyComment ? `
                      <button class="comment-delete-btn" ${actionAttrs('deleteUserComment', c.id, tmdbId)} title="Delete comment">
                        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
                        Delete
                      </button>
                    ` : ''}
                  </div>
                  
                  <div class="inline-reply-box" id="reply-box-${c.id}" style="display:none; margin-top:0.75rem;">
                    <textarea class="inline-reply-textarea" placeholder="Write a reply to @${escapeHtml(c.user_name)}..."></textarea>
                    <div style="display:flex; gap:0.4rem; justify-content:flex-end; margin-top:0.4rem;">
                      <button class="g-btn g-btn-secondary" style="font-size:0.75rem; padding:0.25rem 0.65rem; min-height:28px;" ${actionAttrs('toggleInlineReplyBox', c.id)}>Cancel</button>
                      <button class="g-btn" style="font-size:0.75rem; padding:0.25rem 0.75rem; min-height:28px;" ${actionAttrs('submitInlineReply', c.id, tmdbId, c.user_id)}>Post Reply</button>
                    </div>
                  </div>
                </div>

                ${replies.length > 0 ? `
                  <div class="replies-thread">
                    ${replies.map(r => {
                      const isMyReply = currentUser && (r.user_id === currentUser.uid);
                      return `
                        <div class="reply-card">
                          <div class="comment-header">
                            <div class="comment-user">
                              <img src="${safeImageUrl(r.user_photo, defaultAvatar(r.user_id))}" class="user-avatar-img" style="width:24px; height:24px;">
                              <span class="comment-author">${escapeHtml(r.user_name)}</span>
                              <span class="replying-to-tag">replied to @${escapeHtml(c.user_name)}</span>
                            </div>
                            <span class="comment-date">${r.created_at ? r.created_at.substring(0, 16) : ''}</span>
                          </div>
                          <p class="comment-body">${escapeHtml(r.content)}</p>
                          ${isMyReply ? `
                            <div class="comment-actions" style="margin-top:0.35rem;">
                              <button class="comment-delete-btn" ${actionAttrs('deleteUserComment', r.id, tmdbId)} title="Delete reply">
                                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
                                Delete
                              </button>
                            </div>
                          ` : ''}
                        </div>
                      `;
                    }).join('')}
                  </div>
                ` : ''}
              </div>
            `;
          }).join('')}
        </div>
      `;
    }

    feed.innerHTML = ratingSummaryHTML + reviewsHTML + commentsHTML;
  } catch (e) {
    console.error("Error loading comments and ratings:", e);
  }
}

async function deleteUserRating(ratingId, tmdbId) {
  if (!currentUser) return;
  if (!(await askToConfirm('Delete your review and rating?', 'Delete review'))) return;

  try {
    const res = await apiFetch('/api/ratings/delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ rating_id: ratingId })
    });
    if (res.ok) {
      loadCommentsAndRatings(tmdbId);
      await loadUserActivity();
      if (currentWatchlistView === 'rated') renderUserRatings();
    } else {
      const data = await res.json();
      showError('Failed to delete rating: ' + (data.error || 'Server error'));
    }
  } catch (e) {
    showError('Error deleting rating: ' + e.message);
  }
}

async function deleteUserComment(commentId, tmdbId) {
  if (!currentUser) return;
  if (!(await askToConfirm('Delete this comment?', 'Delete comment'))) return;

  try {
    const res = await apiFetch('/api/comments/delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ comment_id: commentId })
    });
    if (res.ok) {
      loadCommentsAndRatings(tmdbId);
      await loadUserActivity();
      if (currentWatchlistView === 'commented') renderUserComments();
    } else {
      const data = await res.json();
      showError('Failed to delete comment: ' + (data.error || 'Server error'));
    }
  } catch (e) {
    showError('Error deleting comment: ' + e.message);
  }
}

/* ==========================================================================
   Social & Friends Logic
   ========================================================================== */
let userConnections = [];

async function loadSocialData() {
  await loadFriendsList();
  await searchPublicUsers();
}

async function searchPublicUsers() {
  const queryInput = document.getElementById('userSearchInput');
  const query = queryInput ? queryInput.value.trim() : '';

  const resultsDiv = document.getElementById('userSearchResults');
  resultsDiv.innerHTML = `<p style="color:var(--g-subtext); font-size:0.85rem;">Searching public profiles...</p>`;

  try {
    const res = await apiFetch(`/api/users/search?query=${encodeURIComponent(query)}`);
    const users = await res.json();

    // Filter out users who are already connected friends so they only appear once under Connected Friends
    const availableUsers = users.filter(u => !userConnections.some(c => c.uid === u.uid));

    if (availableUsers.length === 0) {
      resultsDiv.innerHTML = `<p style="color:var(--g-subtext); font-size:0.85rem;">No other public users found.</p>`;
      return;
    }

    resultsDiv.innerHTML = availableUsers.map(u => {
      return `
        <div class="user-card">
          <div class="user-card-info">
            <img src="${safeImageUrl(u.photo_url, defaultAvatar(u.uid))}" class="user-avatar-img">
            <span class="user-card-name" title="${escapeHtml(u.display_name)}">${escapeHtml(u.display_name)}</span>
          </div>
          <div class="user-card-actions">
            <button class="g-btn g-btn-secondary" ${actionAttrs('viewFriendWishlist', u.uid, u.display_name)}>View Watchlist</button>
            <button class="g-btn" ${actionAttrs('connectUser', u.uid)}>Connect</button>
          </div>
        </div>
      `;
    }).join('');
  } catch (e) {
    console.error(e);
  }
}

async function loadFriendsList() {
  if (!currentUser) return;
  const listDiv = document.getElementById('friendsList');
  const badge = document.getElementById('friendsCountBadge');
  try {
    const res = await apiFetch('/api/connections');
    userConnections = await res.json();

    if (badge) badge.innerText = userConnections.length;

    if (userConnections.length === 0) {
      listDiv.innerHTML = `<p style="color:var(--g-subtext); font-size:0.85rem;">No connections yet. Search users above to connect!</p>`;
      return;
    }

    listDiv.innerHTML = userConnections.map(f => `
      <div class="user-card">
        <div class="user-card-info">
          <img src="${safeImageUrl(f.photo_url, defaultAvatar(f.uid))}" class="user-avatar-img">
          <span class="user-card-name" title="${escapeHtml(f.display_name)}">${escapeHtml(f.display_name)}</span>
        </div>
        <div class="user-card-actions">
          <button class="g-btn g-btn-secondary" ${actionAttrs('viewFriendWishlist', f.uid, f.display_name)}>View Watchlist</button>
          <button class="g-btn g-btn-danger" ${actionAttrs('disconnectUser', f.uid)}>Disconnect</button>
        </div>
      </div>
    `).join('');
  } catch (e) {
    console.error(e);
  }
}

function toggleSidebarAccordion(accordionId) {
  const el = document.getElementById(accordionId);
  if (el) {
    el.classList.toggle('active');
  }
}

async function connectUser(receiverUid) {
  if (!requireAuth("Please sign in with Google to connect with users.")) return;

  try {
    const res = await apiFetch('/api/connections', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ receiver_id: receiverUid, action: 'request' })
    });
    if (res.ok) {
      await loadSocialData();
    }
  } catch (e) {
    showError('Failed to connect: ' + e.message);
  }
}

async function disconnectUser(targetUid) {
  if (!requireAuth("Please sign in with Google to manage connections.")) return;
  try {
    const res = await apiFetch('/api/connections', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ receiver_id: targetUid, action: 'remove' })
    });
    if (res.ok) {
      await loadSocialData();
    }
  } catch (e) {
    showError('Failed to disconnect: ' + e.message);
  }
}

async function viewFriendWishlist(uid, name) {
  currentSelectedFriend = uid;
  const titleEl = document.getElementById('friendWatchlistTitle');
  const gridEl = document.getElementById('friendWatchlistGrid');

  if (titleEl) titleEl.innerText = `${name}'s Watchlist`;
  if (gridEl) gridEl.innerHTML = `<div class="loading-box"><div class="spinner"></div><p>Loading watchlist...</p></div>`;

  try {
    const res = await apiFetch(`/api/watchlist?user_id=${encodeURIComponent(uid)}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const items = await res.json();

    if (items.length === 0) {
      gridEl.innerHTML = `<div class="empty-state"><p>${escapeHtml(name)}'s watchlist is currently empty.</p></div>`;
      return;
    }

    gridEl.innerHTML = '';
    items.forEach(item => {
      const card = createMediaCard(item, { friendUid: uid });
      gridEl.appendChild(card);
    });
    // On phones the list sits below the friends panel, out of sight
    if (matchMedia('(max-width: 900px)').matches) titleEl.scrollIntoView();
  } catch (e) {
    gridEl.innerHTML = `<div class="empty-state"><p style="color:var(--g-red);">Could not fetch user's watchlist.</p></div>`;
  }
}

/* ==========================================================================
   Recommendations Logic
   ========================================================================== */
async function loadRecommendations() {
  const container = document.getElementById('recsResults');
  if (!container) return;

  if (watchlist.length === 0) {
    container.innerHTML = `<div class="empty-state"><p>Save a few titles you like and suggestions will show up here.</p></div>`;
    return;
  }

  container.innerHTML = `<div class="loading-box"><div class="spinner"></div><p>Finding suggestions...</p></div>`;
  try {
    const res = await apiFetch('/api/for-you');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const suggestions = await res.json();
    if (suggestions.length === 0) {
      container.innerHTML = `<div class="empty-state"><p>No suggestions yet. Save a few more titles you like.</p></div>`;
      return;
    }
    container.replaceChildren(...suggestions.map(item => createMediaCard(item)));
  } catch (e) {
    console.error('Error loading suggestions:', e);
    container.innerHTML = `<div class="empty-state"><p>Couldn't load suggestions. Check your connection, then open this tab again.</p></div>`;
  }
}

/* Buttons built with actionAttrs(). Only functions listed here can be called. */
const ACTIONS = {
  openDetailsPage, closeDetailsPage, viewFriendWishlist, connectUser, disconnectUser,
  openRatingModal, deleteUserRating, openCommentModal, deleteUserComment,
  toggleInlineReplyBox, submitInlineReply,
  openReminderModal, deleteUserReminder, openGoogleCalendarReminderDirect
};

document.addEventListener('click', (e) => {
  const button = e.target.closest('[data-action]');
  if (!button || !Object.hasOwn(ACTIONS, button.dataset.action)) return;
  ACTIONS[button.dataset.action](...JSON.parse(button.dataset.args));
});

/* Global Modal Dismissal on Outside Backdrop Click & Escape Key */
window.addEventListener('click', (e) => {
  if (e.target && e.target.classList.contains('modal-overlay')) {
    e.target.style.display = 'none';
  }
});

window.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    document.querySelectorAll('.modal-overlay').forEach(modal => {
      modal.style.display = 'none';
    });
  }
});

/* Touch Drag Gesture to Dismiss Mobile Modal Bottom Sheets (Header & Handle Only) */
function initBottomSheetTouchGestures() {
  document.querySelectorAll('.modal-card').forEach(card => {
    const handle = card.querySelector('.modal-sheet-handle');
    const header = card.querySelector('.modal-header');

    let startY = 0;
    let currentY = 0;
    let isDragging = false;

    const onTouchStart = (e) => {
      if (window.innerWidth > 768) return;
      startY = e.touches[0].clientY;
      currentY = startY;
      isDragging = true;
      card.style.transition = 'none';
    };

    if (handle) handle.addEventListener('touchstart', onTouchStart, { passive: true });
    if (header) header.addEventListener('touchstart', onTouchStart, { passive: true });

    window.addEventListener('touchmove', (e) => {
      if (!isDragging || window.innerWidth > 768) return;
      currentY = e.touches[0].clientY;
      const diffY = currentY - startY;
      if (diffY > 0) {
        card.style.transform = `translateY(${diffY}px)`;
      }
    }, { passive: true });

    window.addEventListener('touchend', () => {
      if (!isDragging || window.innerWidth > 768) return;
      isDragging = false;
      const diffY = currentY - startY;
      card.style.transition = 'transform 0.25s cubic-bezier(0.16, 1, 0.3, 1)';
      if (diffY > 90) {
        const modalOverlay = card.closest('.modal-overlay');
        if (modalOverlay) {
          card.style.transform = 'translateY(100%)';
          setTimeout(() => {
            modalOverlay.style.display = 'none';
            card.style.transform = '';
          }, 220);
        }
      } else {
        card.style.transform = '';
      }
    }, { passive: true });
  });
}



