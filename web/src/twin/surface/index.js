// The surface "one bar" (design O2, chosen by Johannes on 5 December 2026):
// one bar at the bottom, one statement at the top that changes with the selection.
//
// The surface knows nothing about the map behind it. It reads and changes the twin only through
// the host that createSurface receives. README.md in this folder describes that interface.
// For the three.js scene of this folder's parent, host.ts builds the host from the store of the twin
// (../core/store.ts) and from what mount.tsx gets from the scene.

import { writer, esc, ICON } from './dom.js';
import * as bar from './bar.js';
import * as statement from './statement.js';
import * as detail from './detail.js';
import * as about from './about.js';

const PIECES = {
  bar,
  statement,
  detail,
  about
};

/**
 * Mount the surface into `root` (an element that covers the map) and connect it to `host`.
 * Returns what the twin pushes into the surface: a clicked object, the caption of the flight, a frame.
 */
export function createSurface(root, host) {
  root.classList.add('o2');
  root.innerHTML = `
    <section class="o2-say o2-material" hidden><div class="o2-say-body"></div><div class="o2-say-slots"></div></section>
    <div class="o2-notices"></div>
    <div class="o2-credits"></div>
    <nav class="o2-bar o2-material" aria-label="Worst cases, plan, ground, time of day and flight"></nav>
    <div class="o2-menu o2-material" hidden></div>
    <div class="o2-veil" hidden></div>
    <div class="o2-caption o2-material" hidden></div>
    <div class="o2-tool o2-material"></div>
    <div class="o2-toast" hidden></div>
    <div class="o2-about" hidden></div>
    <div class="o2-slot-hidden" hidden></div>`;
  const $ = (sel) => root.querySelector(sel);
  const S = {
    root,
    host,
    pieces: PIECES,
    write: writer(),
    el: {
      say: $('.o2-say'), sayBody: $('.o2-say-body'), saySlots: $('.o2-say-slots'), notices: $('.o2-notices'), credits: $('.o2-credits'), bar: $('.o2-bar'),
      menu: $('.o2-menu'), veil: $('.o2-veil'), caption: $('.o2-caption'), tool: $('.o2-tool'), toast: $('.o2-toast'), about: $('.o2-about'), hiddenSlots: $('.o2-slot-hidden')
    },
    // what the surface itself remembers: the open object, receipt, fold, menu and sheet, and the caption
    view: { object: null, receipt: null, fold: null, menu: false, changes: false, about: false, caption: '', captionOff: false },
    flying: false,
    update
  };
  const slots = {};
  let signature = '';
  let saySubject = '';

  const captionShown = () => !!S.view.caption && !S.view.captionOff;

  function renderCaption() {
    S.el.caption.hidden = !captionShown();
    // Recorders find the caption as #caption. The id is set only while a caption shows, so a part of the
    // twin that draws its own caption can use the id as well.
    S.el.caption.id = captionShown() ? 'caption' : '';
    S.el.veil.hidden = S.el.caption.hidden;
    if (!S.el.caption.hidden) S.write(S.el.caption, S.view.caption);
  }

  function renderSay() {
    const object = PIECES.detail ? S.view.object : null;
    // One statement at a time: while the caption of the flight shows, the statement steps back. An open object stays.
    S.el.say.hidden = !PIECES.statement || (captionShown() && !object);
    S.el.say.classList.toggle('has-detail', !!object);
    if (!PIECES.statement) return;
    const t = object ? PIECES.detail.topic(S, object) : PIECES.statement.topic(S);
    S.el.say.style.setProperty('--c', t.color || 'var(--o2-ink-3)');
    S.write(S.el.sayBody, PIECES.statement.html(S, t));
    // A new statement fades in. Opening a receipt or a fold of the same statement does not fade again.
    const subject = `${t.object ? 'object' : 'statement'}|${t.title || ''}|${t.kicker || ''}|${host.state().mode}`;
    if (subject !== saySubject) {
      saySubject = subject;
      S.el.sayBody.style.animation = 'none';
      void S.el.sayBody.offsetWidth;
      S.el.sayBody.style.animation = '';
    }
  }
  S.renderSay = renderSay;

  /** The host calls this after every change of its state. */
  function update() {
    const st = host.state();
    root.dataset.mode = st.mode;
    root.dataset.ground = st.ground || '';
    root.dataset.time = st.time || '';
    // Until the host has its numbers, only notices show: a statement would name every number as missing.
    root.classList.toggle('is-waiting', host.ready ? !host.ready() : false);
    // A tool of the app that brings its own controls (the planner) has the screen: the surface steps away
    // and leaves one way back.
    const tool = host.tool ? host.tool() : null;
    root.classList.toggle('is-away', !!tool);
    S.write(S.el.tool, tool ? `<span>${esc(tool.label)}</span><button class="o2-x" data-act="close-tool" aria-label="Close ${esc(tool.label)}" title="Close (Esc)">${ICON.close}</button>` : '');
    const flying = !!(st.flight && st.flight.running);
    // A change of the switches by hand, while the flight does not run, puts the caption away
    // and closes the receipt and the fold of the statement that just changed.
    const sig = st.mode + '|' + host.controls().map((c) => (st.on[c.id] ? 1 : 0)).join('');
    if (sig !== signature) {
      if (signature && !flying) S.view.captionOff = true;
      if (!S.view.object) (S.view.receipt = null), (S.view.fold = null);
      signature = sig;
    }
    if (flying) S.view.captionOff = false;
    S.flying = flying;
    PIECES.bar.render(S);
    renderCaption();
    renderSay();
    if (PIECES.about) PIECES.about.render(S);
    frame();
  }

  /** Per frame: the playback under the worst cases and the clock of the flight. */
  function frame() {
    const st = host.state();
    if (!!(st.flight && st.flight.running) !== S.flying) return update();
    PIECES.bar.frame(S, st);
  }

  const click = (e) => {
    if (e.target.closest("[data-proposal-evidence]")) return void host.flightEvidence?.();
    const b = e.target.closest('button');
    if (b) b.blur(); // keep the keyboard on the page, so Space does not press the button again
    if (e.target.closest('.o2-tool [data-act="close-tool"]')) return void (host.closeTool && host.closeTool());
    for (const piece of Object.values(PIECES)) if (piece.click && piece.click(S, e)) return;
  };
  root.addEventListener('click', click);
  // a click outside the menu closes it
  const closeMenu = (e) => {
    if (!S.view.menu || e.target.closest('.o2-menu, #o2-more, #o2-flight')) return;
    S.view.menu = false;
    PIECES.bar.render(S);
  };
  document.addEventListener('pointerdown', closeMenu);
  const onResize = () => PIECES.bar.fit(S);
  window.addEventListener('resize', onResize);
  const unsubscribe = host.onChange ? host.onChange(update) : null;

  let toastTimer = 0;
  return {
    update,
    frame,
    /** A clicked object: the card of the twin ({kicker, title, rows, note, source}), or null to close it. */
    object(card) {
      S.view.object = card || null;
      S.view.receipt = null;
      S.view.fold = null;
      if (card && !S.flying) S.view.captionOff = true;
      renderCaption();
      renderSay();
    },
    /** The caption of the flight as HTML, or nothing to remove it. */
    caption(html) {
      S.view.caption = html || '';
      S.view.captionOff = false;
      renderCaption();
      renderSay();
    },
    toast(text, ms = 2600) {
      S.el.toast.hidden = false;
      S.el.toast.textContent = text;
      clearTimeout(toastTimer);
      toastTimer = setTimeout(() => (S.el.toast.hidden = true), ms);
    },
    /** A place for the own DOM of a part of the twin. `hidden` keeps it out of sight (the flight panel). */
    slot(name, { hidden = false } = {}) {
      if (!slots[name]) {
        const d = document.createElement('div');
        d.className = 'slot';
        d.id = 'slot-' + name;
        (hidden ? S.el.hiddenSlots : S.el.saySlots).appendChild(d);
        slots[name] = d;
      }
      return slots[name];
    },
    setHidden(hidden) {
      root.classList.toggle('is-hidden', hidden ?? !root.classList.contains('is-hidden'));
      PIECES.bar.fit(S);
    },
    /** Open or close the sheet "About the data" (the legends and the keys). */
    about(show) {
      S.view.about = PIECES.about ? show ?? !S.view.about : false;
      S.view.menu = false;
      update();
    },
    /** Take the surface out of the page again (a React component unmounts). */
    destroy() {
      root.removeEventListener('click', click);
      document.removeEventListener('pointerdown', closeMenu);
      window.removeEventListener('resize', onResize);
      if (typeof unsubscribe === 'function') unsubscribe();
      clearTimeout(toastTimer);
      root.classList.remove('o2');
      root.innerHTML = '';
    },
    /** Esc: close the menu, the receipt and the sheet. */
    closeTransient() {
      S.view.menu = false;
      S.view.receipt = null;
      S.view.about = false;
      update();
    }
  };
}
