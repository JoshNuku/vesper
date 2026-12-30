/* The page for whoever looks after Vesper: reports, and everyone who has joined.
   The server refuses all of it to anyone else. Loaded before app.js. */

const adminOpen = () => document.getElementById('adminPage').style.display !== 'none';

async function openAdmin() {
  if (!currentUser || !currentUser.is_admin) return switchTab('home');
  closeSettings();
  openPage({ name: 'admin' });
  document.getElementById('adminSearch').value = '';
  showLoading(document.getElementById('adminReports'), 'person', 2);
  showLoading(document.getElementById('adminPeople'), 'person', 4);
  await loadAdmin();
}

const loadAdmin = () => Promise.all([loadReports(), loadPeople()]);

async function loadReports() {
  const list = document.getElementById('adminReports');
  try {
    const res = await apiFetch('/api/admin');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const { counts, reports } = await res.json();
    document.getElementById('adminCounts').innerHTML = [[counts.people, counts.people === 1 ? 'person' : 'people'], [counts.week, 'new this week'], [counts.posts, counts.posts === 1 ? 'post' : 'posts']]
      .map(([n, label]) => `<span><strong>${Number(n)}</strong> ${label}</span>`).join('');
    list.innerHTML = reports.map(reportCard).join('') || '<p class="quiet">Nothing to look at.</p>';
  } catch (e) {
    console.error('Loading reports failed:', e);
    list.innerHTML = '<p class="quiet">Couldn\'t load the reports. Check your connection and try again.</p>';
  }
}

function reportCard(report) {
  const { user, about } = report;
  const isPost = !about.startsWith('person:');
  const why = report.reasons.map(reason => REPORT_REASONS[reason]).join(', ');
  const button = (label, attrs) => `<button type="button" class="g-btn g-btn-secondary" ${attrs}>${label}</button>`;
  return `
    <article class="report">
      <div class="person-row"><span class="person-open">${personPhoto(user)}<span>${escapeHtml(user.display_name)}<small>${escapeHtml(why)}${report.count > 1 ? `, ${Number(report.count)} reports` : ''}</small></span></span></div>
      ${report.words ? `<p class="post-text">${escapeHtml(report.words)}</p>` : ''}
      ${report.gone ? '<p class="quiet">This post has already been deleted.</p>' : ''}
      <div>
        ${button('Ignore', actionAttrs('settleReport', about, 'ignore'))}
        ${report.url ? button('View', actionAttrs('openPlace', report.url)) : ''}
        ${isPost && !report.gone ? button('Delete post', actionAttrs('settleReport', about, 'delete')) : ''}
        ${button('Close account', actionAttrs('closeAccount', user.uid, user.display_name))}
      </div>
    </article>`;
}

async function settleReport(about, action) {
  if (action === 'delete' && !await askToConfirm("Delete this post and its replies? This can't be undone.", 'Delete post')) return;
  try {
    await postJson('/api/admin/report', { about, action });
    showNotice(action === 'delete' ? 'Post deleted' : 'Report ignored');
    await loadReports();
  } catch (e) {
    showError(`Couldn't do that: ${e.message}`);
  }
}

async function loadPeople() {
  const list = document.getElementById('adminPeople');
  const query = document.getElementById('adminSearch').value.trim();
  try {
    const res = await apiFetch(`/api/admin/people?query=${encodeURIComponent(query)}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const people = await res.json();
    if (document.getElementById('adminSearch').value.trim() !== query) return; // they've typed more since
    list.innerHTML = people.map(p => {
      const name = escapeHtml(p.display_name);
      return `
        <div class="person-row">
          <button type="button" class="person-open" ${actionAttrs('openProfile', p.uid)}>${personPhoto(p)}
            <span>${name}<small>Joined ${longDate(p.joined)}, ${Number(p.posts)} ${p.posts === 1 ? 'post' : 'posts'}</small></span></button>
          ${p.uid === currentUser.uid ? '' : `<button type="button" class="icon-btn" aria-label="Close ${name}'s account" title="Close account" ${actionAttrs('closeAccount', p.uid, p.display_name)}>${rowIcon('trash')}</button>`}
        </div>`;
    }).join('') || '<p class="quiet">Nobody by that name.</p>';
  } catch (e) {
    console.error('Loading people failed:', e);
    list.innerHTML = '<p class="quiet">Couldn\'t load people. Check your connection and try again.</p>';
  }
}

let adminSearchTimer = null;

function searchAdmin() {
  clearTimeout(adminSearchTimer);
  adminSearchTimer = setTimeout(loadPeople, 300);
}

async function closeAccount(uid, name) {
  if (!await askToConfirm(`Delete ${name}'s account, with their posts, lists and friends? This can't be undone.`, 'Delete account')) return;
  try {
    await postJson('/api/admin/close', { uid });
    showNotice(`${name}'s account is deleted`);
    await loadAdmin();
  } catch (e) {
    showError(`Couldn't do that: ${e.message}`);
  }
}
