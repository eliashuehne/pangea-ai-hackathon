// One sentence for each kind of object of this twin.
// The surface draws a clicked object with a sentence (`lead`) and, where it has both, a comparison
// of today and plan (`compare`). The layers return cards without them, so this file adds them from
// the rows of the card. A layer that sets `lead` itself is left alone. Rows are found by their
// labels, in the long form of the deck.gl twin and in the short form of the E1 cards.
//
// The sentences hold no number. They point at rows, and the surface puts the value of the row there
// as a number that opens its receipt.
//
// A sentence about the depth of the river flood names the toolkit's river model. That model routes the
// Turia through its old bed, which has been a park since 1969 (Jardí del Túria), so the depth is what
// the model gives there and not a statement that the river runs there today.

const find = (card, labels) => (card.rows || []).find((r) => r && labels.includes(r.label));
/** A pointer at a row, with its unit: {row, unit}. Null when the card has no such row. */
const withUnit = (card, ...labels) => {
  const r = find(card, labels);
  return r ? { row: r.label, unit: true } : null;
};
/** A pointer at a row, without its unit. */
const bare = (card, ...labels) => {
  const r = find(card, labels);
  return r ? { row: r.label } : null;
};
/** "N residents live" with the verb in the number of the row's value: 1 resident lives, 0 or 2 residents live. */
const residentsLive = (card, ...labels) => {
  const r = find(card, labels);
  return r ? [{ row: r.label }, Number(r.value) === 1 ? ' resident lives' : ' residents live'] : null;
};
/** A share of a cell in a zone: the whole cell reads without a number, a part reads with its share. */
const shareIn = (card, zone, ...labels) => {
  const r = find(card, labels);
  if (!r) return null;
  return Number(r.value) >= 0.999 ? [`This cell lies in the ${zone}.`] : ['A share of ', { row: r.label }, ` of this cell lies in the ${zone}.`];
};
/** A sentence from text and pointers. Null as soon as one pointer is missing. */
const say = (...parts) => (parts.every((p) => p != null) ? parts : null);
const join = (...sentences) => {
  const kept = sentences.filter(Boolean);
  return kept.length ? kept.flatMap((s, i) => (i ? [' ', ...s] : s)) : null;
};

const RULES = [
  // a district of the plan: residents in the plan against today
  (c) => {
    const people = residentsLive(c, 'Residents in the plan');
    const lead = people ? say(...people, ' here in the plan. ', bare(c, 'Residents moving in'), ' of them move in.') : null;
    const today = bare(c, 'Residents here today');
    if (!lead || !today) return null;
    return {
      lead,
      compare: {
        rows: [{ label: 'Today', row: today.row }, { label: 'Plan', row: 'Residents in the plan', plan: true }],
        delta: { row: 'Residents moving in', sign: '+', words: 'residents move in' }
      }
    };
  },
  // freed land: its new use, and who lives there today and in the plan
  (c) => {
    if (!/freed land/i.test(c.kicker || '')) return null;
    const today = bare(c, 'Residents today');
    const plan = bare(c, 'Residents in the plan');
    const people = residentsLive(c, 'Residents today');
    const lead = join(say('The plan gives this land the use “', bare(c, 'New use'), '”.'), people ? [...people, ' on it today.'] : null);
    if (!lead) return null;
    return { lead, compare: today && plan ? { rows: [{ label: 'Today', row: today.row }, { label: 'Plan', row: plan.row, plan: true }] } : null };
  },
  // a move of the plan
  (c) => {
    const moving = find(c, ['Residents moving']);
    const lead = say(bare(c, 'Residents moving'), moving && Number(moving.value) === 1 ? ' resident moves from block ' : ' residents move from block ', bare(c, 'From block'), ' to block ', bare(c, 'To block'), '.');
    return lead ? { lead } : null;
  },
  // the key figures of the plan
  (c) => {
    const lead = say(bare(c, 'Residents who move'), ' residents move in the plan, ', withUnit(c, 'Mean move'), ' on average.');
    return lead ? { lead } : null;
  },
  // extreme heat, for the whole city
  (c) => {
    const lead = say('The data give ', bare(c, 'Hot days per year, lowest cell', 'Hot days per year, lowest'), ' to ', bare(c, 'Hot days per year, highest cell', 'Hot days per year, highest'), ' hot days per year across the city.');
    return lead ? { lead } : null;
  },
  // a cell of a worst case: the river flood first, then standing water, the coastal zone, the wildfire zone
  (c) => {
    if (!/^Worst cases ·/.test(c.kicker || '')) return null;
    const people = residentsLive(c, 'Residents in the 100 m cell today', 'Residents in the cell today');
    const residents = people ? [...people, ' in its 100 m cell today.'] : null;
    const first =
      say("In the toolkit's river model the 1-in-500-year flood stands ", withUnit(c, 'River flood: water depth, 1 in 500 years (50 m cell)', 'Water depth, 1 in 500 years'), ' deep in this cell.') ||
      say('The raster gives ', withUnit(c, 'Standing water: depth in the 1-in-500 raster', 'Standing water, depth'), ' of standing water here. The twin does not count it as flood.') ||
      shareIn(c, 'coastal flood zone', 'Coastal flood: share of the cell in the zone', 'Share in the coastal flood zone') ||
      shareIn(c, 'wildfire zone', 'Wildfire: share of the 100 m cell in the zone', 'Share in the wildfire zone');
    const lead = join(first, residents);
    return lead ? { lead } : null;
  },
  // a building in a counted zone
  (c) => {
    if (!/building in a counted zone/i.test(c.kicker || '')) return null;
    const depth = say("In the toolkit's river model the 1-in-500-year flood stands ", withUnit(c, 'Water depth in this cell, 1-in-500-year river flood'), ' deep in the cell of this building.');
    const people = residentsLive(c, 'Residents in this cell today');
    const lead = join(depth || ['This building stands in a counted zone.'], people ? [...people, ' in its cell today.'] : null);
    return lead ? { lead } : null;
  },
  // a crossing of the network, and of the grown network
  (c) => {
    if (!/crossing/i.test(c.kicker || '')) return null;
    const lead = join(
      say('This crossing runs ', withUnit(c, 'Length inside counted zones', 'Length inside zones'), ' through counted zones.'),
      say("In the toolkit's river model the deepest water on its route is ", withUnit(c, 'Deepest water on the route, 1-in-500-year river flood', 'Deepest water on the route', 'Deepest water on the candidate route, 1-in-500-year river flood'), ' in the 1-in-500-year flood.')
    );
    return lead ? { lead } : null;
  },
  // a tube of the grown network
  (c) => {
    if (!/Grown network · tube/.test(c.kicker || '')) return null;
    const lead = say('This tube of the grown network is ', withUnit(c, 'Length'), ' long.');
    return lead ? { lead } : null;
  },
  // a find of the satellite model
  (c) => {
    if (!/^Satellite model/.test(c.kicker || '')) return null;
    const lead = join(say('The satellite model classes this patch as ', bare(c, 'Class'), '.'), say('At its evidence point the toolkit gives the zone: ', bare(c, 'Zone at the point (toolkit)'), '.'));
    return lead ? { lead } : null;
  },
  // a power site
  (c) => {
    if (!/^City system/.test(c.kicker || '')) return null;
    const lead = say('This site has a peak power of ', withUnit(c, 'Peak power'), ' and yields ', withUnit(c, 'Energy'), '.');
    return lead ? { lead } : null;
  }
];

/** The card with `lead` and `compare` added, when a rule fits and the module set none. The card itself is not changed. */
export function withLead(card) {
  if (!card || card.lead) return card;
  for (const rule of RULES) {
    let out = null;
    try {
      out = rule(card);
    } catch (e) {
      out = null;
    }
    if (out && out.lead) return { ...card, lead: out.lead, compare: out.compare || card.compare || null };
  }
  return card;
}
