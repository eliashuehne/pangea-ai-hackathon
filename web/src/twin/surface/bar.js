// The bar: the worst cases, today and plan, the ground, the time of day, the flight, and a menu
// for the other layers. While the flight runs, the bar is the player: pause, the scenes, the time.
// Selectors that recordings use stay: #mode-today, #mode-plan, #ctl-<id>, #all.

import { esc, keyLabel, clock, ICON } from './dom.js';

const isWorst = (c) => (c.group ?? 'worst') === 'worst';
const keyHint = (k) => (k ? ` (${esc(keyLabel(k))})` : '');
// The keys of the two menu rows and of the mode switch show only when the host has them in its list of keys.
const hasKey = (S, k) => (S.host.keys ? S.host.keys().some((x) => x.key === k) : false);
const keyOfAll = (S) => (hasKey(S, '0') ? '0' : '');

const cityAction = (label, action, extra = '') =>
  `<button class="o2-menu-row" data-act="${action}" ${extra}><span class="o2-tick"></span><span class="o2-lbl">${esc(label)}</span></button>`;
const keyOfAbout = (S) => (hasKey(S, 'i') ? 'i' : '');

/** A switch with one icon per option. Only the active option shows its name, so the bar holds one word per switch at most. */
function optionsHTML(kind, options, active, { names = true } = {}) {
  if (!options || options.length < 2) return '';
  return `<div class="o2-options" role="group" aria-label="${kind === 'ground' ? 'Ground' : 'Time of day'}">${options
    .map((o) => {
      const on = o.id === active;
      return `<button class="o2-option${on ? ' on' : ''}" data-${kind}="${esc(o.id)}" aria-pressed="${on}" aria-label="${esc(o.label)}" title="${esc(o.title || o.label)}${keyHint(o.key)}">${ICON[o.icon || o.id] || ''}${names ? `<span>${esc(o.label)}</span>` : ''}</button>`;
    })
    .join('')}</div>`;
}

function barHTML(S, st) {
  const controls = S.host.controls();
  const chip = (c) =>
    `<button class="o2-chip${st.on[c.id] ? ' on' : ''}" id="ctl-${esc(c.id)}" data-id="${esc(c.id)}" style="--c:${esc(c.color || 'var(--o2-ink)')}" aria-pressed="${!!st.on[c.id]}" aria-label="${esc(c.label)}: on or off" title="${esc(c.label)}${c.note ? `: ${esc(c.note)}` : ''}${keyHint(c.key)}">${ICON[c.id] || '<span class="o2-dot"></span>'}<span>${esc(c.label)}</span><span class="o2-play"><i></i></span></button>`;
  const layersOn = controls.filter((c) => !isWorst(c) && st.on[c.id]).length;
  const grounds = optionsHTML('ground', S.host.grounds ? S.host.grounds() : [], st.ground);
  const times = optionsHTML('time', S.host.times ? S.host.times() : [], st.time, { names: false });
  const algos = st.mode === 'plan' && S.host.setPlanAlgo ? `
    <div class="o2-algos" role="group" aria-label="Plan style">
      <button type="button" data-algo="default" aria-pressed="${(st.planAlgo ?? 'default') === 'default'}" title="Fast balanced city plan">Default</button>
      <button type="button" data-algo="smart" aria-pressed="${st.planAlgo === 'smart'}" title="Adaptive multi-strategy resilience plan">${ICON.sparkle}<span>Smart</span>${st.planBusy ? '<span class="o2-algo-dot" aria-hidden="true"></span>' : ''}</button>
    </div>` : '';
  return `<div class="o2-chips">${controls.filter(isWorst).map(chip).join('')}</div>
    <span class="o2-sep"></span>
    <div class="o2-seg" id="mode" role="group" aria-label="Today or plan">
      <button id="mode-today" data-mode="today" aria-pressed="${st.mode === 'today'}" aria-label="Show the city today" title="Today${hasKey(S, 'p') ? ' (P)' : ''}">Today</button>
      <button id="mode-plan" data-mode="plan" aria-pressed="${st.mode === 'plan'}" aria-label="Show the plan" title="Plan${hasKey(S, 'p') ? ' (P)' : ''}">Plan</button>
    </div>${algos}
    ${grounds || times ? `<span class="o2-sep"></span>${grounds}${times}` : ''}
    ${st.flight ? `<button class="o2-chip primary" id="o2-flight" data-act="flight" aria-expanded="${S.view.menu === 'flight'}" title="${st.flight.generated ? 'Play changes' : 'Choose a flight'}${hasKey(S, 'space') ? ' (Space)' : ''}">${ICON.play}<span>${st.flight.generated ? (st.flight.paused ? 'Resume' : 'Play changes') : 'Flight'}</span></button>` : ''}
    <button class="o2-chip icon" id="o2-chat" data-tool="chat" style="--c:var(--o2-ink-3)" aria-label="Ask about this city" title="Ask about this city">${ICON.chat}</button>
    <button class="o2-chip icon${S.view.menu === true ? ' on' : ''}" id="o2-more" data-act="menu" style="--c:var(--o2-ink-3)" aria-expanded="${S.view.menu === true}" aria-label="Layers and data" title="Layers and data">${ICON.more}${layersOn ? `<span class="o2-count">${layersOn}</span>` : ''}</button>`;
}

const playerHTML = (S, st) => `<button class="o2-round" id="o2-flight" data-act="flight" aria-label="${st.flight.paused || st.flight.holding ? 'Play the flight' : 'Pause the flight'}" title="${st.flight.paused || st.flight.holding ? 'Play' : 'Pause'}${hasKey(S, 'space') ? ' (Space)' : ''}">${st.flight.paused || st.flight.holding ? ICON.play : ICON.pause}</button>
  <span class="o2-scenes">${st.flight.scenes.map((s, i) => st.flight.generated || st.flight.proposal
    ? `<button type="button" data-scene="${i}" style="flex:${s.duration_s}" aria-label="${esc(s.title || '')}" title="${esc(s.title || '')}"><b></b></button>`
    : `<i data-scene="${i}" style="flex:${s.duration_s}" title="${esc(s.title || '')}"><b></b></i>`).join('')}</span>
  <span class="o2-time"></span>
  ${st.flight.proposal ? `<button class="o2-round" type="button" data-act="exit-flight" aria-label="Exit flight" title="Exit flight">${ICON.close}</button>` : ''}`;

function menuHTML(S, st) {
  const controls = S.host.controls();
  const layers = controls.filter((c) => !isWorst(c));
  const worst = controls.filter(isWorst);
  // other pages of the app the host names, such as the data overview of the project
  const links = S.host.links ? S.host.links() : [];
  // tools of the app that need more room: they open from here and are closed at the start
  const tools = S.host.tools ? S.host.tools() : [];
  const city = S.host.saveCity?.();
  const row = (c) =>
    `<button class="o2-menu-row${st.on[c.id] ? ' on' : ''}" id="ctl-${esc(c.id)}" data-id="${esc(c.id)}" style="--c:${esc(c.color || 'var(--o2-ink)')}" aria-pressed="${!!st.on[c.id]}" aria-label="${esc(c.label)}: on or off"><span class="o2-tick">${st.on[c.id] ? ICON.check : ''}</span><span class="o2-lbl">${esc(c.label)}${c.note ? `<small>${esc(c.note)}</small>` : ''}</span>${c.key ? `<kbd>${esc(keyLabel(c.key))}</kbd>` : ''}</button>`;
  return `${layers.length ? `<div class="o2-menu-title">Layers</div>${layers.map(row).join('')}<div class="o2-menu-sep"></div>` : ''}
    <button class="o2-menu-row${worst.length && worst.every((c) => st.on[c.id]) ? ' on' : ''}" id="all" data-act="all"><span class="o2-tick"></span><span class="o2-lbl">All worst cases</span>${keyOfAll(S) ? `<kbd>${esc(keyLabel(keyOfAll(S)))}</kbd>` : ''}</button>
    ${S.pieces.about ? `<button class="o2-menu-row" data-act="about"><span class="o2-tick"></span><span class="o2-lbl">About the data</span>${keyOfAbout(S) ? `<kbd>${esc(keyLabel(keyOfAbout(S)))}</kbd>` : ''}</button>` : ''}
    ${tools.length ? `<div class="o2-menu-sep"></div>${tools.map((t) => `<button class="o2-menu-row${t.on ? ' on' : ''}" data-tool="${esc(t.id)}"><span class="o2-tick">${t.on ? ICON.check : ''}</span><span class="o2-lbl">${esc(t.label)}</span></button>`).join('')}` : ''}
    ${city?.canStart ? cityAction(city.retry ? 'Retry Save the city' : 'Save the city', 'save-city') : ''}
    ${city?.canUtopia ? cityAction('Play utopia', 'play-utopia') : ''}
    ${city?.canPlay ? `<div class="o2-menu-sep"></div>
      ${cityAction('Play changes', 'play-changes')}
      ${cityAction('What changed', 'what-changed', `aria-expanded="${!!S.view.changes}"`)}
      ${S.view.changes ? `<div class="o2-change-list">${city.warnings.map((warning) => `<p class="o2-menu-title">${esc(warning)}</p>`).join('')}${city.scenes.map((scene) =>
        cityAction(scene.title, 'open-change', `data-change="${esc(scene.id)}"`)).join('')}</div>` : ''}
      ${city.active ? cityAction('Close generated proposal', 'close-changes') : ''}` : ''}
    ${links.length ? `<div class="o2-menu-sep"></div>${links.map((l) => `<a class="o2-menu-row" data-link href="${esc(l.href)}"><span class="o2-tick"></span><span class="o2-lbl">${esc(l.label)}</span></a>`).join('')}` : ''}`;
}

/**
 * Keeps the bar inside the room it has: the window, less what the scene keeps at the bottom right
 * (--o2-side-bottom). It stays centred in the window while it fits, then it centres in the room that is
 * left. If space is still tight, the worst cases drop their names and the groups can wrap.
 */
export function fit(S) {
  const bar = S.el.bar;
  bar.classList.remove('is-shifted', 'is-compact', 'is-wrapped');
  if (!bar.offsetParent) return; // hidden: nothing to measure
  const side = parseFloat(getComputedStyle(S.root).getPropertyValue('--o2-side-bottom')) || 0;
  const width = S.root.clientWidth;
  const fits = () => {
    const r = bar.getBoundingClientRect();
    return r.left >= 8 && r.right <= width - Math.max(side, 8);
  };
  if (!fits()) {
    bar.classList.add('is-shifted');
    if (!fits()) bar.classList.add('is-compact');
    if (!S.flying && !fits()) bar.classList.add('is-wrapped');
  }

  const anchor = bar.querySelector(S.view.menu === 'flight' ? '#o2-flight' : '#o2-more');
  if (!S.el.menu.hidden && anchor) {
    const right = anchor.getBoundingClientRect().right;
    const top = bar.getBoundingClientRect().top;
    const rightLimit = width - S.el.menu.offsetWidth - 12;
    S.el.menu.style.right = `${Math.max(12, Math.min(width - right - 6, rightLimit))}px`;
    S.el.menu.style.setProperty('--o2-menu-bottom', `${S.root.clientHeight - top + 12}px`);
  }
}

export function render(S) {
  const st = S.host.state();
  const el = S.el;
  el.bar.classList.toggle('is-player', S.flying);
  S.write(el.bar, S.flying ? playerHTML(S, st) : barHTML(S, st));
  el.menu.hidden = !S.view.menu || S.flying;
  if (!el.menu.hidden) S.write(el.menu, S.view.menu === 'flight'
    ? (S.host.flightChoices?.() ?? []).map((id) =>
        cityAction({ default: 'Default', smart: 'Smart', static: 'Static' }[id], 'choose-flight', `data-flight-choice="${id}"`)).join('')
    : menuHTML(S, st));
  fit(S);

  // loading, failures and other notices of the host
  const notices = S.host.notices ? S.host.notices() : [];
  S.write(el.notices, notices.map((n) => `<div class="o2-notice${n.tone ? ` is-${esc(n.tone)}` : ''}">${esc(n.text)}</div>`).join(''));
  // the attribution a ground asks for, such as the licence line of the aerial photo
  const credits = S.host.credits ? S.host.credits() : [];
  S.write(el.credits, credits.map((c) => `<span>${esc(c)}</span>`).join(''));
  S.root.classList.toggle('has-notices', notices.length > 0);
}

/** Per frame: how far each worst case has played, and the clock of the flight. */
export function frame(S, st) {
  if (S.flying && st.flight) {
    const f = st.flight;
    const time = S.el.bar.querySelector('.o2-time');
    if (time) time.textContent = `${clock(f.total_t)} / ${clock(f.total_s)}`;
    for (const seg of S.el.bar.querySelectorAll('.o2-scenes [data-scene]')) {
      const i = Number(seg.dataset.scene);
      const share = i < f.index ? 1 : i > f.index ? 0 : Math.min(1, f.scene_t / f.scenes[i].duration_s);
      seg.firstElementChild.style.transform = `scaleX(${share})`;
    }
    return;
  }
  for (const node of S.el.bar.querySelectorAll('button[data-id] .o2-play i')) {
    const id = node.closest('button').dataset.id;
    node.style.transform = `scaleX(${(st.progress && st.progress[id]) ?? 0})`;
  }
}

export function click(S, e) {
  const host = S.host;
  const link = e.target.closest('.o2-menu a[data-link]');
  if (link) {
    S.view.menu = false;
    // The host opens the page without a reload. Without host.open the browser follows the link.
    if (host.open) e.preventDefault(), host.open(link.getAttribute('href'));
    return render(S), true;
  }
  const tool = e.target.closest('button[data-tool]');
  if (tool) {
    S.view.menu = false;
    render(S);
    if (host.openTool) host.openTool(tool.dataset.tool);
    return true;
  }
  const scene = e.target.closest('.o2-scenes [data-scene]');
  if (scene) return host.goToScene && host.goToScene(Number(scene.dataset.scene)), true;
  const mode = e.target.closest('button[data-mode]');
  if (mode) return host.setMode(mode.dataset.mode), true;
  const algo = e.target.closest('button[data-algo]');
  if (algo) return host.setPlanAlgo && host.setPlanAlgo(algo.dataset.algo), true;
  const ground = e.target.closest('button[data-ground]');
  if (ground) return host.setGround && host.setGround(ground.dataset.ground), true;
  const time = e.target.closest('button[data-time]');
  if (time) return host.setTime && host.setTime(time.dataset.time), true;
  const ctl = e.target.closest('.o2-bar button[data-id], .o2-menu button[data-id]');
  if (ctl) return host.toggle(ctl.dataset.id), true;
  const a = e.target.closest('.o2-bar [data-act], .o2-menu [data-act]');
  if (!a) return false;
  const act = a.dataset.act;
  if (act === 'all') host.setAll();
  else if (act === 'exit-flight') host.closeFlight?.();
  else if (act === 'flight') {
    const flight = host.state().flight;
    if (!S.flying && !flight?.generated && !(flight?.paused && flight.index >= 0) && host.flightChoices?.().length) {
      S.view.menu = S.view.menu === 'flight' ? false : 'flight';
      render(S);
    } else host.toggleFlight?.();
  }
  else if (act === 'choose-flight') {
    S.view.menu = false;
    render(S);
    host.chooseFlight?.(a.dataset.flightChoice);
  }
  else if (act === 'menu') (S.view.menu = S.view.menu !== true), render(S);
  else if (act === 'what-changed') (S.view.changes = !S.view.changes), render(S);
  else if (['save-city', 'play-changes', 'open-change', 'close-changes', 'play-utopia'].includes(act)) {
    const city = host.saveCity?.();
    S.view.menu = false;
    render(S);
    if (act === 'save-city') city?.start();
    else if (act === 'play-utopia') city?.utopia?.();
    else if (act === 'close-changes') city?.close();
    else city?.play(a.dataset.change);
  }
  else if (act === 'about') (S.view.about = !S.view.about), (S.view.menu = false), S.update();
  else return false;
  return true;
}
