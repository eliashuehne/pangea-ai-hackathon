// The statement at the top: one sentence for the current selection, with the difference between
// today and the plan as two bars. The numbers are registry ids; no number is typed here.

import { esc, ICON } from './dom.js';
import { isBacked } from './registry.js';
import { num, value, delta, flag, receiptHTML, click as receiptClick } from './receipts.js';

// Ids in data/numbers.json that the statements use. A host may bring its own in host.figures.
const FIG = {
  population: 'today.population.residents',
  gridPopulation: 'analysis.exposure.population.residents',
  zoneLower: 'analysis.exposure.any_zone.residents_lower',
  zoneUpper: 'analysis.exposure.any_zone.residents_upper',
  anyPlan: 'plan.any_zone.residents',
  moves: 'plan.moves.residents',
  moveMean: 'plan.moves.mean_distance_m',
  heatGrain: 'limits.hot_days.grain_km'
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

function hasNumber(S, id) {
  const entry = id == null ? null : S.host.numbers.get(id);
  return isBacked(entry) && Number.isFinite(entry.value);
}

/** The import gives bounds for the union of hazard zones because their overlap within each cell is unknown. */
function baselineExposure(S, fig) {
  if (!hasNumber(S, fig.zoneLower) || !hasNumber(S, fig.zoneUpper)) return null;
  const lower = value(S, fig.zoneLower);
  const upper = value(S, fig.zoneUpper);
  if (lower > upper) return null;
  const exact = lower === upper;
  const clause = exact
    ? `${num(S, fig.zoneLower)} live in modeled hazard zones.`
    : `between ${num(S, fig.zoneLower)} and ${num(S, fig.zoneUpper)} residents live in modeled hazard zones.`;
  // clause follows "Today,"; lead starts a sentence.
  return { exact, clause, lead: exact ? clause : `B${clause.slice(1)}` };
}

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
    if (!hasNumber(S, ids.today)) {
      // A worst case without a count of residents. The heat layer has one cell size for the whole city.
      const lead = c.id === 'heat' && hasNumber(S, fig.heatGrain) ? `The heat layer covers the whole city. Its cells are ${num(S, fig.heatGrain)} km wide.` : `${esc(c.label)}: ${esc(c.note || 'no count of residents')}.`;
      return { ...head, lead };
    }
    const hasPlan = hasNumber(S, ids.plan);
    return {
      ...head,
      lead: plan && hasPlan ? `${num(S, ids.plan, 'is-plan')} residents live in the ${esc(zoneOf(c))} in the plan. Today ${num(S, ids.today)} do.` : `${num(S, ids.today)} residents live in the ${esc(zoneOf(c))} today.`,
      cmp: hasPlan ? todayPlan(S, ids, plan, c.color, 'residents in the zone with the plan') : ''
    };
  }
  const baseline = baselineExposure(S, fig);
  const planAvailable = hasNumber(S, fig.anyPlan);
  const planLead = planAvailable ? `In the plan, ${num(S, fig.anyPlan, 'is-plan')} residents live in a modeled hazard zone.` : '';
  const comparison = baseline?.exact && planAvailable
    ? todayPlan(S, { today: fig.zoneLower, plan: fig.anyPlan }, plan, null, 'residents in a hazard zone with the plan')
    : '';
  if (on.length > 1) {
    const counted = worst.filter((c) => counterIds(c).today);
    const all = counted.length > 0 && counted.every((c) => st.on[c.id]);
    const names = on.map((c) => c.label);
    const lines = on
      .filter((c) => hasNumber(S, counterIds(c).today))
      .map((c) => {
        const ids = counterIds(c);
        return `<span class="o2-dot" style="--c:${esc(c.color)}"></span><b>${esc(c.label)}</b> ${num(S, ids.today)} residents in the zone today${hasNumber(S, ids.plan) ? `, <span class="is-plan">${num(S, ids.plan)} in the plan</span>` : ''}`;
      });
    if (!all || !baseline) return { color: 'var(--o2-ink-3)', kicker: 'Worst cases', sub: '', lead: `${esc(names.slice(0, -1).join(', '))} and ${esc(names[names.length - 1])} are on.`, lines };
    return {
      color: 'var(--o2-ink-3)', kicker: 'All counted zones', sub: '',
      lead: [plan && planLead, `Today, ${baseline.clause}`].filter(Boolean).join(' '),
      cmp: comparison,
      lines
    };
  }
  if (plan && planAvailable) {
    const moves = hasNumber(S, fig.moves) && hasNumber(S, fig.moveMean)
      ? [`${num(S, fig.moves)} residents move, ${num(S, fig.moveMean)} m on average.`]
      : [];
    return {
      color: 'var(--o2-plan)', kicker: 'Plan', sub: '',
      lead: [planLead, baseline && `Today, ${baseline.clause}`].filter(Boolean).join(' '),
      cmp: comparison,
      lines: moves
    };
  }
  const name = esc(S.host.cityName);
  const population = [fig.population, fig.gridPopulation].find((id) => hasNumber(S, id));
  const whole = population ? value(S, population) : null;
  return {
    city: true, color: 'var(--o2-ink-3)', kicker: '', sub: '',
    lead: [
      population ? `${name} has ${num(S, population)} residents.` : name,
      baseline?.lead
    ].filter(Boolean).join(population ? ' ' : '. '),
    share: baseline?.exact && whole ? (100 * value(S, fig.zoneLower)) / whole : null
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
  const head = t.object
    ? `<div class="o2-head"><span class="o2-dot"></span><span>${t.lead ? `<b>${esc(t.title)}</b> · ` : ''}${esc(t.kicker)}</span><button class="o2-x" id="card-close" data-act="close-object" aria-label="Close" title="Close (Esc)">${ICON.close}</button></div>${t.lead ? '' : `<h2 class="o2-title">${esc(t.title)}</h2>`}`
    : t.kicker
      ? `<div class="o2-head"><span class="o2-dot"></span><b>${esc(t.kicker)}</b>${t.sub ? `<span>${esc(t.sub)}</span>` : ''}</div>`
      : '';
  // A statement that opens with its number shows the number large on a line of its own, the sentence under it.
  const hero = !t.object && typeof t.lead === 'string' && /^<(button|span) class="o2-num/.test(t.lead);
  return `${head}
    ${t.lead ? `<p class="o2-lead${hero ? ' is-hero' : ''}"${t.status ? ' role="status"' : ''}>${t.lead}</p>` : ''}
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
  if (act === 'close-object') return S.host.select && S.host.select(null), true;
  return false;
}
