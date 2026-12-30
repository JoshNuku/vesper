/* Notices, confirmation and dialog focus. Loaded before app.js. */

/* A short message at the bottom of the screen. Pass an action for things like
   Undo. Errors stay up longer. */
function showNotice(message, { isError = false, actionLabel = '', onAction = null } = {}) {
  const region = document.getElementById('notices');
  const notice = document.createElement('div');
  notice.className = isError ? 'notice notice-error' : 'notice';
  notice.append(Object.assign(document.createElement('span'), { textContent: message }));
  if (onAction) {
    const button = Object.assign(document.createElement('button'), { type: 'button', textContent: actionLabel });
    button.onclick = () => {
      notice.remove();
      onAction();
    };
    notice.append(button);
  }
  while (region.children.length >= 3) region.firstChild.remove();
  region.append(notice);
  setTimeout(() => notice.remove(), isError || onAction ? 8000 : 4000);
}

function showError(message) {
  showNotice(message, { isError: true });
}

/* Resolves true only if the person presses the confirm button. */
function askToConfirm(question, confirmLabel) {
  const dialog = document.getElementById('confirmDialog');
  dialog.querySelector('p').textContent = question;
  dialog.querySelector('[value=yes]').textContent = confirmLabel;
  dialog.returnValue = '';
  dialog.showModal();
  return new Promise(resolve => {
    dialog.addEventListener('close', () => resolve(dialog.returnValue === 'yes'), { once: true });
  });
}

/* Dialogs open and close by changing their display style in many places, so
   this watches for that: the page behind becomes inert, focus moves in, and
   it goes back where it was afterwards. */
function watchDialogs() {
  const overlays = [...document.querySelectorAll('.modal-overlay')];
  const pages = ['landingPage', 'mainAppView'].map(id => document.getElementById(id));
  let openOverlay = null;
  let returnFocusTo = null;

  const update = () => {
    const nowOpen = overlays.find(o => o.style.display !== 'none') || null;
    if (nowOpen === openOverlay) return;
    if (!openOverlay) returnFocusTo = document.activeElement;
    openOverlay = nowOpen;
    pages.forEach(page => { page.inert = Boolean(nowOpen); });
    if (!nowOpen) {
      if (returnFocusTo && returnFocusTo.isConnected) returnFocusTo.focus();
    } else if (!nowOpen.contains(document.activeElement)) {
      nowOpen.querySelector('.modal-card').focus();
    }
  };

  const observer = new MutationObserver(update);
  overlays.forEach(overlay => {
    const card = overlay.querySelector('.modal-card');
    card.setAttribute('role', 'dialog');
    card.setAttribute('aria-modal', 'true');
    card.setAttribute('aria-labelledby', overlay.querySelector('h2').id);
    card.tabIndex = -1;
    observer.observe(overlay, { attributes: true, attributeFilter: ['style'] });
  });
}

/* Clickable elements that aren't buttons still work from the keyboard. */
document.addEventListener('keydown', (e) => {
  if ((e.key === 'Enter' || e.key === ' ') && e.target.matches('[role=button]')) {
    e.preventDefault();
    e.target.click();
  }
});

/* A phone's keyboard covers the page without resizing it, so tell the panes
   how much can still be seen. Pinch zoom shrinks the same numbers: ignore it. */
function fitToKeyboard() {
  const seen = window.visualViewport;
  const covered = seen && seen.scale < 1.05 && window.innerHeight - seen.height > 80;
  const style = document.documentElement.style;
  if (!covered) {
    style.removeProperty('--seen-top');
    style.removeProperty('--seen-height');
    return;
  }
  style.setProperty('--seen-top', `${seen.offsetTop}px`);
  style.setProperty('--seen-height', `${seen.height}px`);
  const field = document.activeElement;
  if (field && field.closest('.typing-pane')) field.scrollIntoView({ block: 'nearest' });
}

if (window.visualViewport) {
  visualViewport.addEventListener('resize', fitToKeyboard);
  visualViewport.addEventListener('scroll', fitToKeyboard);
}
