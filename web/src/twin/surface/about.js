// The sheet "About the data": the legends of what is on screen (assumptions and data limits),
// the keys, and how receipts work. It is one click away from every statement and from the menu.

import { esc, keyLabel, ICON } from './dom.js';

export function render(S) {
  const el = S.el.about;
  el.hidden = !S.view.about;
  if (el.hidden) return;
  const blocks = (S.host.legends ? S.host.legends() : []).filter(Boolean);
  const keys = S.host.keys ? S.host.keys() : [];
  S.write(
    el,
    `<div class="o2-scrim" data-act="about"></div>
    <section class="o2-sheet o2-material" role="dialog" aria-label="About the data">
      <header><h2>About the data</h2><button class="o2-x" data-act="about" aria-label="Close">${ICON.close}</button></header>
      <div class="o2-about-body">
        <div>
          <h3>Assumptions and data limits of what is on screen</h3>
          ${blocks.length ? blocks.map((h) => `<div class="o2-legend">${h}</div>`).join('') : '<p>No part of the twin has a legend for the current view.</p>'}
        </div>
        <div>
          ${keys.length ? `<h3>Keys</h3>${keys.map((k) => `<div class="o2-key-row"><kbd>${esc(keyLabel(k.key))}</kbd><span>${esc(k.description)}</span></div>`).join('')}` : ''}
          <p>${esc(S.host.hint || 'Drag to move, right-drag or Ctrl-drag to rotate and tilt, scroll to zoom. Click an object for its numbers.')}</p>
          <h3>Receipts</h3>
          <p>Every number comes from the number register of the project or from a row of a clicked object. A click on a number shows the logged toolkit call behind it. A number without a verified entry shows “receipt missing” or “not verified yet”.</p>
        </div>
      </div>
    </section>`
  );
}

export function click(S, e) {
  if (!e.target.closest('.o2-about [data-act="about"]')) return false;
  S.view.about = false;
  S.update();
  return true;
}
