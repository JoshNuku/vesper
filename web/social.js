/* Friends: invites, reports, blocking, watching together and picking for two.
   Loaded before app.js. */

/* ---- One pane for menus and short lists ---- */

function openPane(title, html) {
  document.getElementById('paneTitle').textContent = title;
  document.getElementById('paneBody').innerHTML = html;
  document.getElementById('pane').style.display = 'flex';
}

function closePane() {
  document.getElementById('pane').style.display = 'none';
}

const menuRow = (iconName, label, attrs) =>
  `<button type="button" class="setting-row" ${attrs}>${rowIcon(iconName)}<span class="setting-text"><strong>${escapeHtml(label)}</strong></span></button>`;

const personPhoto = (person) => `<img src="${safeImageUrl(person.photo_url, defaultAvatar(person.uid))}" alt="" referrerpolicy="no-referrer">`;

/* ---- Sharing ---- */

/* The phone's own share sheet, or the clipboard where there isn't one. */
async function shareLink(url, text) {
  try {
    if (navigator.share) return await navigator.share({ text, url });
    await navigator.clipboard.writeText(url);
    showNotice('Link copied');
  } catch (e) {
    if (e.name !== 'AbortError') showError(`Couldn't share it. The link is ${url}`);
  }
}

function shareTitle() {
  const { id, mediaType, details } = currentDetailsContext;
  return shareLink(titleLink(id, mediaType), details.title || details.name);
}

let inviteCode = null; // fetched early: phones only open the share sheet straight after a tap

async function loadInvite() {
  const res = await apiFetch('/api/invite');
  if (res.ok) inviteCode = (await res.json()).code;
}

async function shareInvite() {
  if (!inviteCode) await loadInvite().catch(() => {});
  if (!inviteCode) return showError("Couldn't make your link. Check your connection and try again.");
  return shareLink(`${location.origin}/join/${inviteCode}`, 'Join me on Vesper');
}

async function whoInvited(code) {
  const res = await fetch(`/api/invite/from?code=${encodeURIComponent(code)}`);
  if (!res.ok) throw new Error((await res.json()).error);
  return res.json();
}

/* Someone signed in opened an invite. Ask first: friends see each other's lists. */
async function useInvite(code) {
  try {
    const { display_name: name } = await whoInvited(code);
    if (name === currentUser.display_name) return showNotice("That's your own link. Send it to a friend.");
    if (!await askToConfirm(`Be friends with ${name}?`, 'Add friend')) return;
    const { uid } = await postJson('/api/invite/accept', { code });
    showNotice(`You and ${name} are friends now`);
    await openProfile(uid);
  } catch (e) {
    showError(e instanceof TypeError ? "Couldn't open that link. Check your connection and try again." : e.message);
  }
}

/* On the landing page: say who sent them. */
async function showInviter() {
  const line = document.getElementById('inviter');
  const code = linkedPlace && linkedPlace.invite;
  line.hidden = true;
  if (!code) return;
  try {
    const person = await whoInvited(code);
    line.innerHTML = `${personPhoto({ ...person, uid: person.display_name })}<span><strong>${escapeHtml(person.display_name)}</strong> invited you</span>`;
    line.hidden = false;
  } catch (e) {
    console.warn('That invite no longer works:', e);
  }
}

/* ---- Reporting and blocking ---- */

/* about: { uid, name }, and { kind, id } too when it's a post */
function openMenu(about) {
  const name = about.name;
  openPane(name, [
    menuRow('flag', about.kind ? 'Report this post' : `Report ${name}`, actionAttrs('chooseReport', about)),
    menuRow('block', `Block ${name}`, actionAttrs('blockPerson', about.uid, name)),
    about.kind && currentUser.is_admin ? menuRow('trash', 'Delete this post', actionAttrs(about.kind === 'rated' ? 'deleteUserRating' : 'deleteUserComment', about.id)) : ''
  ].join(''));
}

const REPORT_REASONS = { spam: 'Spam', abuse: 'Abusive or hateful', spoiler: 'Spoiler with no warning', other: 'Something else' };

function chooseReport(about) {
  openPane("What's wrong?", Object.entries(REPORT_REASONS).map(([reason, label]) =>
    `<button type="button" class="setting-row" ${actionAttrs('sendReport', about, reason)}><span class="setting-text"><strong>${label}</strong></span></button>`).join(''));
}

async function sendReport(about, reason) {
  closePane();
  try {
    await postJson('/api/report', about.kind ? { kind: about.kind, id: about.id, reason } : { uid: about.uid, reason });
    showNotice('Thanks. We\'ll look at it.', { actionLabel: `Block ${about.name}`, onAction: () => blockPerson(about.uid, about.name) });
  } catch (e) {
    showError(`Couldn't send your report: ${e.message}`);
  }
}

async function blockPerson(uid, name) {
  closePane();
  if (await askToConfirm(`Block ${name}? You won't see each other on Vesper. They won't be told.`, 'Block')) await setBlocked(uid, name, true);
}

async function setBlocked(uid, name, on) {
  try {
    await postJson('/api/block', { uid, on });
    showNotice(on ? `Blocked ${name}` : `Unblocked ${name}`);
    postsChanged();
    loadFriendsList();
  } catch (e) {
    showError(`Couldn't do that: ${e.message}`);
  }
}

async function unblockPerson(uid, name) {
  await setBlocked(uid, name, false);
  if (this.closest('#pane')) openBlocked();
}

/* The rarely needed half of Settings. */
function openAccount() {
  closeSettings();
  openPane('Account', [
    menuRow('key', 'New recovery code', `onclick="closePane(); openAuth('code')"`),
    menuRow('block', 'Blocked people', 'onclick="openBlocked()"'),
    menuRow('trash', 'Delete my account', `onclick="closePane(); openAuth('leave')"`)
  ].join(''));
}

async function openBlocked() {
  closeSettings();
  openPane('Blocked people', skeleton('person', 2));
  const box = document.getElementById('paneBody');
  try {
    const res = await apiFetch('/api/blocks');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const people = await res.json();
    box.innerHTML = people.map(p => `
      <div class="person-row"><span class="person-open">${personPhoto(p)}<span>${escapeHtml(p.display_name)}</span></span>
        <button type="button" class="g-btn g-btn-secondary" ${actionAttrs('unblockPerson', p.uid, p.display_name)}>Unblock</button></div>`).join('')
      || '<p class="quiet">Nobody. You can block someone from their profile or a post.</p>';
  } catch (e) {
    console.error('Loading blocked people failed:', e);
    box.innerHTML = '<p class="quiet">Couldn\'t load this. Check your connection and try again.</p>';
  }
}

/* ---- Friend requests ---- */

let friendRequests = { incoming: [], sent: [] };

async function changeFriend(uid, action) {
  try {
    await postJson('/api/connections', { receiver_id: uid, action });
    await Promise.all([loadSocialData(), redrawProfile()]);
    if (action === 'accept') loadFeed();
  } catch (e) {
    showError(`Couldn't do that: ${e.message}`);
  }
}

const acceptFriend = (uid) => changeFriend(uid, 'accept');
const dropRequest = (uid) => changeFriend(uid, 'remove');

function drawRequests() {
  const section = document.getElementById('requestsSection');
  section.hidden = !friendRequests.incoming.length;
  document.getElementById('requestsList').innerHTML = friendRequests.incoming.map(p => {
    const name = escapeHtml(p.display_name);
    return `
      <div class="person-row">
        <button type="button" class="person-open" ${actionAttrs('openProfile', p.uid)}>${personPhoto(p)}<span>${name}</span></button>
        <button type="button" class="g-btn" aria-label="Accept ${name}" ${actionAttrs('acceptFriend', p.uid)}>Accept</button>
        <button type="button" class="icon-btn" aria-label="Decline ${name}" title="Decline" ${actionAttrs('dropRequest', p.uid)}>${rowIcon('close')}</button>
      </div>`;
  }).join('');
}

/* ---- Watching together ---- */

let togetherFriends = [];

/* The one line on a title's page. */
function togetherLine(friends) {
  const names = (list) => list.length > 2 ? `${list[0].display_name} and ${list.length - 1} others` : list.map(f => f.display_name).join(' and ');
  const having = (plan) => friends.filter(f => f.plan === plan);
  const asking = having('received');
  if (asking.length) return `${names(asking)} ${asking.length > 1 ? 'want' : 'wants'} to watch this with you`;
  if (having('yes').length) return `You're watching with ${names(having('yes'))}`;
  if (having('sent').length) return `You asked ${names(having('sent'))}`;
  const saved = friends.filter(f => f.saved);
  return saved.length ? `${names(saved)} saved this too` : 'Ask a friend';
}

async function loadTogether(item) {
  const res = await apiFetch(`/api/together?tmdb_id=${Number(item.tmdb_id)}&type=${encodeURIComponent(item.type)}`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const friends = await res.json();
  const box = document.getElementById('togetherBox');
  if (!box || currentDetailsContext.id !== Number(item.tmdb_id)) return;
  togetherFriends = friends;
  box.innerHTML = friends.length ? `
    <button type="button" class="setting-row" ${actionAttrs('openTogether', item)}>${rowIcon('people')}
      <span class="setting-text"><strong>Watch together</strong><small>${escapeHtml(togetherLine(friends))}</small></span></button>` : '';
}

function openTogether(item) {
  const NOTE = { sent: 'Asked', received: 'Wants to watch this with you', yes: "You're both in" };
  openPane('Watch together', togetherFriends.map(f => {
    const name = escapeHtml(f.display_name);
    const button = (label, action) => `<button type="button" class="g-btn${action === 'ask' ? ' g-btn-secondary' : ''}" aria-label="${label} ${name}" ${actionAttrs('planTogether', item, f.uid, action)}>${label}</button>`;
    const note = NOTE[f.plan] || (f.saved ? 'Saved this too' : '');
    return `
      <div class="person-row">
        <span class="person-open">${personPhoto(f)}<span>${name}${note ? `<small>${note}</small>` : ''}</span></span>
        ${!f.plan ? button('Ask', 'ask') : f.plan === 'received' ? button("I'm in", 'yes') : ''}
        ${f.plan ? `<button type="button" class="icon-btn" aria-label="${f.plan === 'received' ? 'Say no to' : 'Cancel with'} ${name}" title="${f.plan === 'received' ? 'No thanks' : 'Cancel'}" ${actionAttrs('planTogether', item, f.uid, 'no')}>${rowIcon('close')}</button>` : ''}
      </div>`;
  }).join('') + '<p class="quiet pane-note">When you\'re both in, it goes on both your lists and you both hear when it\'s out.</p>');
}

async function planTogether(item, uid, action) {
  try {
    await postJson('/api/together', { item, uid, action });
    if (action === 'yes') loadWatchlist();
    await loadTogether(item);
    if (document.getElementById('pane').style.display !== 'none') openTogether(item);
  } catch (e) {
    showError(`Couldn't do that: ${e.message}`);
  }
}

/* ---- Pick for us ---- */

let picks = { friend: null, items: [], at: 0 };

async function openPick(uid = null) {
  openPane('Pick for us', skeleton('person', 2));
  const box = document.getElementById('paneBody');
  try {
    if (!userConnections.length) await loadFriendsList();
    const friend = userConnections.find(f => f.uid === uid);
    if (!friend) {
      box.innerHTML = userConnections.map(f => `
        <button type="button" class="person-open" ${actionAttrs('openPick', f.uid)}>${personPhoto(f)}<span>${escapeHtml(f.display_name)}</span></button>`).join('')
        || '<p class="quiet">Add a friend first, then Vesper can pick from both your lists.</p>';
      return;
    }
    const res = await apiFetch(`/api/pick?uid=${encodeURIComponent(uid)}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    picks = { friend, items: await res.json(), at: 0 };
    drawPick();
  } catch (e) {
    console.error('Picking failed:', e);
    box.innerHTML = '<p class="quiet">Couldn\'t pick anything. Check your connection and try again.</p>';
  }
}

function drawPick() {
  const { friend, items, at } = picks;
  const box = document.getElementById('paneBody');
  const name = escapeHtml(friend.display_name);
  if (!items.length) {
    box.innerHTML = `<p class="quiet">Nothing on your lists is out yet that you and ${name} haven't seen. Save a few more films and try again.</p>`;
    return;
  }
  const item = items[at];
  const why = { both: 'On both your lists', me: 'On your list', them: `On ${name}'s list` }[item.from];
  const poster = tmdbImage(item.poster_path, 'w500');
  const asked = { tmdb_id: item.tmdb_id, type: item.type, title: item.title, poster_path: item.poster_path, vote_average: item.vote_average, release_year: item.release_year };
  box.innerHTML = `
    <div class="pick">
      <button type="button" ${actionAttrs('openPicked', item.tmdb_id, item.type)}>${poster ? `<img src="${poster}" alt="">` : ''}<strong>${escapeHtml(item.title)}</strong></button>
      <p class="quiet">${why}</p>
      <div>
        ${items.length > 1 ? `<button type="button" class="g-btn g-btn-secondary" ${actionAttrs('nextPick')}>Another</button>` : ''}
        <button type="button" class="g-btn" ${actionAttrs('askPicked', asked)}>Ask ${name}</button>
      </div>
    </div>`;
}

function nextPick() {
  picks.at = (picks.at + 1) % picks.items.length;
  drawPick();
  document.querySelector('.pick .g-btn-secondary').focus();
}

function openPicked(id, type) {
  closePane();
  return openDetailsPage(id, type);
}

async function askPicked(item) {
  const { friend } = picks;
  try {
    await postJson('/api/together', { item, uid: friend.uid, action: 'ask' });
    closePane();
    showNotice(`Asked ${friend.display_name}`);
  } catch (e) {
    showError(`Couldn't ask: ${e.message}`);
  }
}

if (typeof module !== 'undefined') {
  module.exports = { togetherLine };
}
