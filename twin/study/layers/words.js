// Legend words and numbers shared by the three looks. Scenario labels come from the switches of
// layers/hazards.js, numbers from data/numbers.json. A number without a verified entry is not shown.

import hazards from '../../src/layers/hazards.js';

const note = (id) => (hazards.controls.find((c) => c.id === id) || {}).note || '';
export const fmt = (n) => n.value.toLocaleString('en-US');

const LABEL = { river: 'River flood', coast: 'Coastal flood zone', fire: 'Wildfire zone', heat: 'Extreme heat' };
const ZONE = { river: 'flood_river', coast: 'flood_coast', fire: 'wildfire' };

/** {label, note} of one worst case: scenario and residents in the zone, today or with the plan. */
export function hazardWords(D, S, id, extra = '') {
  const parts = [note(id)];
  if (extra) parts.push(extra);
  if (id === 'heat') {
    const n = D.number('valencia.city.population.residents');
    if (n) parts.push(`${fmt(n)} residents`);
  } else {
    const n = D.number(`valencia.${S.mode === 'plan' ? 'plan' : 'today'}.${ZONE[id]}.residents_in_zone`);
    parts.push(n ? `${fmt(n)} residents in the zone${S.mode === 'plan' ? ' with the plan' : ''}` : 'residents: no receipt');
  }
  return { label: LABEL[id], note: parts.filter(Boolean).join(' · ') };
}

export function planWords(D) {
  const area = D.number('valencia.plan.freed_land.area_km2');
  const movers = D.number('valencia.plan.moves.residents');
  const dist = D.number('valencia.plan.moves.mean_distance_m');
  return {
    freed: area ? `${fmt(area)} km² get a new use` : 'new use',
    moves: movers && dist ? `${fmt(movers)} residents move, ${fmt(dist)} m on average` : 'residents move',
    movers
  };
}

export function networkWords(D) {
  const n = D.number('valencia.network.crossings.count') || D.number('network.crossings.count');
  return { crossings: n ? `${fmt(n)} crossings` : '' };
}
