import assert from 'node:assert/strict';
import test from 'node:test';
import { createNumbers } from '../src/twin/core/numbers.ts';
import { topic } from '../src/twin/surface/statement.js';

const project = 'san-francisco';
const population = 'today.population.residents';
const lower = 'analysis.exposure.any_zone.residents_lower';
const upper = 'analysis.exposure.any_zone.residents_upper';

function statement(values, { mode = 'today', controls = [], unverified = [] } = {}) {
  const entries = Object.entries(values).map(([id, value]) => ({
    id: `${project}.${id}`,
    value,
    verified: !unverified.includes(id),
    call_id: '323cc4510b00ff95',
  }));
  return topic({
    host: {
      cityName: 'San Francisco',
      numbers: createNumbers(entries, project),
      state: () => ({ mode, on: Object.fromEntries(controls.map(({ id }) => [id, true])) }),
      controls: () => controls,
    },
    view: {},
  });
}

const baseline = {
  [population]: 832183,
  [lower]: 433374,
  [upper]: 433777,
};

test('uses the imported population and displays both exposure receipts', () => {
  const { lead } = statement(baseline);
  assert.match(lead, /^San Francisco has /);
  assert.match(lead, /data-nums="today\.population\.residents"[^>]*>832,183</);
  assert.match(lead, /data-nums="analysis\.exposure\.any_zone\.residents_lower"[^>]*>433,374<\/button>–<button [^>]*data-nums="analysis\.exposure\.any_zone\.residents_upper"[^>]*>433,777</);
});

test('does not make claims from legacy, missing, or unverified figures', () => {
  assert.equal(statement({ 'city.population.residents': 42 }).lead, 'San Francisco');
  const { lead } = statement(baseline, { unverified: [upper] });
  assert.match(lead, /832,183/);
  assert.doesNotMatch(lead, /hazard|receipt missing|not verified yet/);
});

test('uses one receipt when both exposure bounds are zero', () => {
  const { lead, share } = statement({ ...baseline, [lower]: 0, [upper]: 0 });
  assert.match(lead, /data-nums="analysis\.exposure\.any_zone\.residents_lower"[^>]*>0</);
  assert.doesNotMatch(lead, /residents_upper/);
  assert.equal(share, 0);
});

test('uses the baseline when a selected plan has no receipt-backed figures', () => {
  const { lead, cmp } = statement(baseline, { mode: 'plan' });
  assert.match(lead, /433,374.*433,777/);
  assert.doesNotMatch(lead, /receipt missing|not verified yet/);
  assert.ok(!cmp);
});

test('shows backed plan and baseline figures together without an exact delta for a range', () => {
  const values = { ...baseline, 'plan.any_zone.residents': 0 };
  const ranged = statement(values, { mode: 'plan' });
  assert.match(ranged.lead, /In the plan, .*data-nums="plan\.any_zone\.residents"[^>]*>0</);
  assert.match(ranged.lead, /433,374.*433,777/);
  assert.doesNotMatch(ranged.cmp ?? '', /o2-delta/);

  const exact = statement({ ...values, [lower]: 5, [upper]: 5 }, { mode: 'plan' });
  assert.match(exact.cmp, /o2-delta/);
});
