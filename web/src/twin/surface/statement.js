// The statement at the top: one sentence for the current selection, with the difference between
// today and the plan as two bars. The numbers are registry ids; no number is typed here.

import { esc, ICON } from './dom.js';
import { num, value, delta, flag, receiptHTML, click as receiptClick } from './receipts.js';

// Ids in data/numbers.json that the statements use. A host may bring its own in host.figures.
const FIG = {
  population: 'valencia.city.population.residents',
  anyToday: 'valencia.today.any_zone.residents_about',
  anyPlan: 'valencia.plan.any_zone.residents',
  moves: 'valencia.plan.moves.residents',
  moveMean: 'valencia.plan.moves.mean_distance_m',
  heatGrain: 'valencia.limits.hot_days.grain_km'
};

const isWorst = (c) => (c.group ?? 'worst') === 'worst';
const counterIds = (c) => (typeof c.counter === 'string' ? { today: c.counter } : c.counter || {});
const zoneOf = (c) => (/zone$/i.test(c.label) ? c.label.toLowerCase() : `${c.label.toLowerCase()} zone`);

/** Two bars, today and plan, their lengths from the two values, and the difference as a chip. */
export function compare(rows, deltaHTML, color) {
  const max = Math.max(1, ...rows.map((r) => Math.abs(r.value) || 0));
  return `<div class="o2-cmp" style="--c:${esc(color || 'var(--o2-ink-3)')}">${rows
    .map(
      (r) => `<div class="o2-cmp-row${r.plan ? ' is-plan' : ''}${r.active ? ' is-active' : ''}"><span class="o2-cmp-l">${esc(r.label)}</span><span class="o2-cmp-bar"><i style="width:${((100 * (Math.abs(r.value) || 0)) / max).toFixed(2)}%"></i></span><span class="o2-cmp-v">${r.html}${r.flag ? flag(r.flag) : ''}</span></div>`
    )
    .join('')}${deltaHTML ? `<div class="o2-cmp-delta">${deltaHTML}</div>` : ''}</div>`;
}

const todayPlan = (S, ids, plan, color, words) =>
  compare(
    [
      { label: 'Today', value: value(S, ids.today), html: num(S, ids.today), active: !plan },
      { label: 'Plan', value: value(S, ids.plan), html: num(S, ids.plan), plan: true, active: plan }
    ],
    delta(S, ids.today, ids.plan, words),
    color
  );

/** The topic of the current selection: city, one worst case, several worst cases, or the plan. */
export function topic(S) {
  const city = S.host.saveCity?.();
  if (city?.text && !S.flying) {
    return { city: true, lead: esc(city.text), status: true, playChanges: city.canPlay && !city.active };
  }
  if (city?.active) {
    return {
      city: true,
      lead: S.host.state().mode === 'plan' ? 'The generated proposal is on.' : 'The baseline is on.',
      changeEvidence: city.hasEvidence(),
      playChanges: false
    };
  }
  const st = S.host.state();
  const fig = { ...FIG, ...(S.host.figures || {}) };
  const plan = st.mode === 'plan';
  const worst = S.host.controls().filter(isWorst);
  const on = worst.filter((c) => st.on[c.id]);
  if (on.length === 1) {
    const c = on[0];
    const ids = counterIds(c);
    const head = { color: c.color, kicker: c.label, sub: c.note };
    if (!ids.today) {
      // A worst case without a count of residents. The heat layer has one cell size for the whole city.
      const lead = c.id === 'heat' && S.host.numbers.get(fig.heatGrain) ? `The heat layer covers the whole city. Its cells are ${num(S, fig.heatGrain)} km wide.` : `${esc(c.label)}: ${esc(c.note || 'no count of residents')}.`;
      return { ...head, lead };
    }
    return {
      ...head,
      lead: plan && ids.plan ? `In the plan, ${num(S, ids.plan, 'is-plan')} residents live in the ${esc(zoneOf(c))}. Today ${num(S, ids.today)} do.` : `${num(S, ids.today)} residents live in the ${esc(zoneOf(c))} today.`,
      cmp: ids.plan ? todayPlan(S, ids, plan, c.color, 'residents in the zone with the plan') : ''
    };
  }
  if (on.length > 1) {
    const counted = worst.filter((c) => counterIds(c).today);
    const all = counted.length > 0 && counted.every((c) => st.on[c.id]);
    const names = on.map((c) => c.label);
    const lines = on
      .filter((c) => counterIds(c).today)
      .map((c) => {
        const ids = counterIds(c);
        return `<span class="o2-dot" style="--c:${esc(c.color)}"></span><b>${esc(c.label)}</b> ${num(S, ids.today)} residents in the zone today${ids.plan ? `, <span class="is-plan">${num(S, ids.plan)} in the plan</span>` : ''}`;
      });
    if (!all) return { color: 'var(--o2-ink-3)', kicker: 'Worst cases', sub: '', lead: `${esc(names.slice(0, -1).join(', '))} and ${esc(names[names.length - 1])} are on.`, lines };
    return {
      color: 'var(--o2-ink-3)', kicker: 'All counted zones', sub: '',
      lead: plan ? `In the plan, ${num(S, fig.anyPlan, 'is-plan')} residents live in a hazard zone. Today about ${num(S, fig.anyToday)} do.` : `About ${num(S, fig.anyToday)} residents live in at least one of these zones today.`,
      cmp: todayPlan(S, { today: fig.anyToday, plan: fig.anyPlan }, plan, null, 'residents in a hazard zone with the plan'),
      lines
    };
  }
  if (plan) {
    return {
      color: 'var(--o2-plan)', kicker: 'Plan', sub: '',
      lead: `In the plan, ${num(S, fig.anyPlan, 'is-plan')} residents live in a hazard zone. Today about ${num(S, fig.anyToday)} do.`,
      cmp: todayPlan(S, { today: fig.anyToday, plan: fig.anyPlan }, true, null, 'residents in a hazard zone with the plan'),
      lines: [`${num(S, fig.moves)} residents move, ${num(S, fig.moveMean)} m on average.`]
    };
  }
  const part = value(S, fig.anyToday);
  const whole = value(S, fig.population);
  return {
    city: true, color: 'var(--o2-ink-3)', kicker: '', sub: '',
    lead: `${esc(S.host.cityName || 'Valencia')} has ${num(S, fig.population)} residents. About ${num(S, fig.anyToday)} of them live in a hazard zone today.`,
    share: part != null && whole ? (100 * part) / whole : null
  };
}

/**
 * A topic as HTML. Topic: {kicker, sub, lead, share, cmp, lines} for a statement; an object adds
 * {object, title, figures: [html], note, source} (see detail.js).
 */
export function html(S, t) {
  const fold = (id, label, act = 'fold') => `<button class="o2-fold${S.view.fold === id ? ' open' : ''}" data-act="${act}" data-fold="${id}">${esc(label)}${ICON.chevron}</button>`;
  const shown = t.shown || [];
  const rest = t.rest || [];
  const folds = [];
  if (rest.length) folds.push(fold('figures', `All figures (${rest.length})`));
  if (t.note) folds.push(fold('note', 'How this was checked'));
  if (!t.city && S.pieces.about) folds.push(fold('about', 'Assumptions and data limits', 'about'));
  const head = t.object
    ? `<div class="o2-head"><span class="o2-dot"></span><span>${t.lead ? `<b>${esc(t.title)}</b> · ` : ''}${esc(t.kicker)}</span><button class="o2-x" id="card-close" data-act="close-object" aria-label="Close" title="Close (Esc)">${ICON.close}</button></div>${t.lead ? '' : `<h2 class="o2-title">${esc(t.title)}</h2>`}`
    : t.kicker
      ? `<div class="o2-head"><span class="o2-dot"></span><b>${esc(t.kicker)}</b>${t.sub ? `<span>${esc(t.sub)}</span>` : ''}</div>`
      : '';
  return `${head}
    ${t.lead ? `<p class="o2-lead"${t.status ? ' role="status"' : ''}>${t.lead}</p>` : ''}
    ${t.playChanges ? '<button class="o2-fold" data-act="play-changes">Play changes</button>' : ''}
    ${t.changeEvidence ? '<button class="o2-fold" data-act="change-evidence">Scene evidence</button>' : ''}
    ${t.share != null ? `<div class="o2-share" title="Share of the residents who live in a hazard zone today"><i style="width:${t.share.toFixed(2)}%"></i></div>` : ''}
    ${t.cmp || ''}
    ${(t.lines || []).map((l) => `<p class="o2-line">${l}</p>`).join('')}
    ${shown.length ? `<div class="o2-figs">${shown.join('')}</div>` : ''}
    ${receiptHTML(S)}
    ${folds.length ? `<div class="o2-folds">${folds.join('')}</div>` : ''}
    ${S.view.fold === 'figures' && rest.length ? `<div class="o2-figs">${rest.join('')}</div>` : ''}
    ${S.view.fold === 'note' && t.note ? `<p class="o2-note">${esc(t.note)}</p>` : ''}
    ${t.object && t.source ? `<p class="o2-note">Source: ${esc(t.source)}</p>` : ''}`;
}

export function click(S, e) {
  if (!e.target.closest('.o2-say')) return false;
  if (receiptClick(S, e)) return true;
  const a = e.target.closest('[data-act]');
  if (!a) return false;
  const act = a.dataset.act;
  if (act === 'play-changes') return S.host.saveCity?.()?.play(), true;
  if (act === 'change-evidence') return S.host.saveCity?.()?.evidence(), true;
  if (act === 'fold') return (S.view.fold = S.view.fold === a.dataset.fold ? null : a.dataset.fold), S.renderSay(), true;
  if (act === 'about') return (S.view.about = !S.view.about), S.update(), true;
  if (act === 'close-object') return S.host.select && S.host.select(null), true;
  return false;
}
