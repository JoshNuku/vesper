import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const ui = createRequire(import.meta.url)('../../web/ui.js');

test('a placeholder has as many shapes as asked, and says it is loading only once', () => {
  for (const kind of ['post', 'card', 'person', 'alert', 'film', 'title', 'profile']) {
    const html = ui.skeleton(kind, 3);
    assert.equal(html.match(/aria-hidden="true"/g).length, 3, kind);
    assert.equal(html.match(/>Loading</g).length, 1, kind);
  }
});

test('placeholders leave real content alone', () => {
  const box = { innerHTML: 'old', found: true, querySelector() { return this.found; } };
  ui.showLoading(box, 'post', 2, '.post');
  assert.equal(box.innerHTML, 'old');
  box.found = null;
  ui.showLoading(box, 'post', 2, '.post');
  assert.match(box.innerHTML, /Loading/);
});
