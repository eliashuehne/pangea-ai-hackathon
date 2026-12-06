// The sheet "About the data": what the scene shows and where it comes from, the keys, and how receipts work.
// It is one click away from every statement and from the menu.
//
// Legends come in three sections (the city on screen, worst cases and hazards, the plan). A fact ends in a
// receipt mark (legends.ts `receipt`); the sheet turns it into a button "Verified" that opens the logged
// calls behind the fact (tool, data version, time, call id), so no call id stands in the text.

import { esc, keyLabel, ICON } from './dom.js';
import { callHTML, loadCalls, OK } from './receipts.js';

const SECTIONS = [
  { id: 'scene', title: 'In this scene', hint: 'What the 3D city is built from.' },
  { id: 'hazards', title: 'Worst cases and hazards', hint: 'What the switches on the bar show, and what the data cannot show.' },
  { id: 'plan', title: 'The plan', hint: 'What changes when you switch from Today to Plan.' }
];

const MARK = /<span class="o2-src" data-calls="([^"]*)"><\/span>/g;
const open = new Set(); // the receipts open in the sheet, by their list of call ids

/** The receipt mark as a button, and below it the logged calls while it is open. */
function receiptButton(S, ids) {
  const list = ids.split(',').filter(Boolean);
  const isOpen = open.has(ids);
  const label = list.length > 1 ? `Verified · ${list.length} calls` : 'Verified';
  const calls = isOpen ? `<span class="o2-src-calls">${list.map((id) => callHTML(id)).join('')}</span>` : '';
  return `<button class="o2-src${isOpen ? ' open' : ''}" data-about-calls="${esc(ids)}" aria-expanded="${isOpen}" title="Show the logged calls behind this fact">${OK}${label}</button>${calls}`;
}

function keyGrid(keys, hint) {
  const caps = keys
    .map((k) => `<div class="o2-cap"><kbd>${esc(keyLabel(k.key))}</kbd><span>${esc(k.description.replace(/ on \/ off$/, ''))}</span></div>`)
    .join('');
  return `<div class="o2-caps">${caps}</div><p class="o2-about-note">Number keys switch a worst case on or off. ${esc(hint)}</p>`;
}

export function render(S) {
  const el = S.el.about;
  el.hidden = !S.view.about;
  if (el.hidden) return;
  const blocks = (S.host.legends ? S.host.legends() : []).filter((b) => b && b.html);
  const keys = S.host.keys ? S.host.keys() : [];
  const hint = S.host.hint || 'Drag to move, right-drag or Ctrl-drag to rotate and tilt, scroll to zoom. Click an object for its numbers.';
  const sections = SECTIONS.map((sec) => {
    const html = blocks.filter((b) => b.section === sec.id).map((b) => b.html).join('');
    if (!html) return '';
    return `<section class="o2-about-sec"><h3>${esc(sec.title)}</h3><p class="o2-about-hint">${esc(sec.hint)}</p>${html.replace(MARK, (_, ids) => receiptButton(S, ids))}</section>`;
  }).join('');
  S.write(
    el,
    `<div class="o2-scrim" data-act="about"></div>
    <section class="o2-sheet o2-material" role="dialog" aria-label="About the data">
      <header>
        <div><h2>About the data</h2><p>What you see, where each number comes from, and how to move around.</p></div>
        <button class="o2-x" data-act="about" aria-label="Close">${ICON.close}</button>
      </header>
      <div class="o2-about-body">
        <div class="o2-about-main">${sections || '<p class="o2-about-hint">No part of the twin has a legend for the current view.</p>'}</div>
        <aside class="o2-about-side">
          <section class="o2-about-sec o2-about-trust">
            <h3>${OK}Checking a number</h3>
            <p>Numbers with a check are verified: each one comes from a logged call of the PangeAI toolkit or an open data source. Click the number, or <b>Verified</b> beside a fact here, to see the call: the tool, the data version, the time and its call id.</p>
            <p>A number without a check has no verified call yet.</p>
          </section>
          ${keys.length ? `<section class="o2-about-sec"><h3>Keys</h3>${keyGrid(keys, hint)}</section>` : ''}
        </aside>
      </div>
    </section>`
  );
}

export function click(S, e) {
  const b = e.target.closest('.o2-about [data-about-calls]');
  if (b) {
    const ids = b.dataset.aboutCalls;
    if (open.has(ids)) open.delete(ids);
    else {
      open.add(ids);
      loadCalls(S, ids.split(','), () => render(S));
    }
    render(S);
    return true;
  }
  if (!e.target.closest('.o2-about [data-act="about"]')) return false;
  S.view.about = false;
  S.update();
  return true;
}
