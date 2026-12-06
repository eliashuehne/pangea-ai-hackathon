// The host of the surface for the three.js scene (web/src/twin/Twin.tsx). Draft.
// It maps the state that Twin.tsx holds onto the interface the surface asks for (README.md).
// Twin.tsx is not changed by this file: `scene` is what Twin.tsx would hand over.

// The worst cases of the scene, under the ids whose icons the surface knows. Labels and details are
// those of HAZARDS in Twin.tsx, the colours those of its <Flood> and <HazardOverlay> (origin/main ec579bf).
const HAZARDS = [
  { id: 'river', key: 'flood_river', label: 'River flood', note: '1-in-500-year, water depth from the flood_river grid', color: '#8a7650' },
  { id: 'coast', key: 'flood_coast', label: 'Coastal flood', note: 'Sea level of 2100 plus the 1-in-1000-year storm tide', color: '#2f5560' },
  { id: 'fire', key: 'wildfire', label: 'Wildfire zone', note: 'wildfire:in_zone share of each 20 m cell', color: '#ff5a1f' }
];
// timeOptions of viewPreferences.ts
const TIMES = [
  { id: 'day', label: 'Day', icon: 'day' },
  { id: 'golden', label: 'Golden hour', icon: 'golden' },
  { id: 'night', label: 'Night', icon: 'night' }
];

/**
 * scene: {
 *   project, cityName,
 *   get(): { scenario, hazards, view: {time, model}, groundMode, activeKind, photoGround, photorealAvailable, loading, error },
 *   setScenario(scenario), setHazards(updater), changeView(view), setGroundMode(mode),
 *   numbers(): NumberEntry[],          // GET /api/v1/projects/{id}/numbers?verified_only=true
 *   receipts(): Promise<Receipt[]>     // GET /api/v1/projects/{id}/receipts
 * }
 */
export function sceneHost(scene) {
  const prefix = `${scene.project}.`;
  let byCall = null; // call id -> receipt, loaded once

  return {
    cityName: scene.cityName,
    // the registry ids of the statements, with the id of this project in front
    figures: {
      population: `${prefix}city.population.residents`,
      anyToday: `${prefix}today.any_zone.residents_about`,
      anyPlan: `${prefix}plan.any_zone.residents`,
      moves: `${prefix}plan.moves.residents`,
      moveMean: `${prefix}plan.moves.mean_distance_m`,
      heatGrain: `${prefix}limits.hot_days.grain_km`
    },

    state() {
      const s = scene.get();
      const on = {};
      const progress = {};
      for (const h of HAZARDS) {
        on[h.id] = !!s.hazards[h.key];
        progress[h.id] = on[h.id] ? 1 : 0; // the scene has no playback of a worst case yet
      }
      return {
        mode: s.scenario === 'proposal' ? 'plan' : 'today',
        on,
        progress,
        // what shows, not what was asked for: with overlays on, the scene falls back from the 3D tiles to the generated city
        ground: s.activeKind === 'photoreal' ? 'photoreal' : s.photoGround ? 'photo' : 'map',
        time: s.view.time,
        flight: null // the scene has named viewpoints and no flight yet
      };
    },

    controls: () =>
      HAZARDS.map((h) => ({
        id: h.id,
        label: h.label,
        note: h.note,
        color: h.color,
        group: 'worst',
        counter: { today: `${prefix}today.${h.key}.residents_in_zone`, plan: `${prefix}plan.${h.key}.residents_in_zone` }
      })),

    grounds() {
      const s = scene.get();
      return [
        { id: 'map', label: 'Model', icon: 'model', title: 'Generated city' },
        { id: 'photo', label: 'Aerial', icon: 'aerial', title: 'Aerial photo ground' },
        ...(s.photorealAvailable ? [{ id: 'photoreal', label: '3D city', icon: 'city3d', title: 'Photorealistic 3D tiles' }] : [])
      ];
    },
    times: () => TIMES,

    setMode: (mode) => scene.setScenario(mode === 'plan' ? 'proposal' : 'today'),
    toggle(id) {
      const h = HAZARDS.find((x) => x.id === id);
      if (h) scene.setHazards((s) => ({ ...s, [h.key]: !s[h.key] }));
    },
    setAll(on) {
      scene.setHazards((s) => {
        const target = on ?? !HAZARDS.every((h) => s[h.key]);
        return { ...s, ...Object.fromEntries(HAZARDS.map((h) => [h.key, target])) };
      });
    },
    setGround(id) {
      const s = scene.get();
      if (id === 'photoreal') return scene.changeView({ ...s.view, model: 'photoreal' });
      if (s.view.model !== 'generated') scene.changeView({ ...s.view, model: 'generated' });
      scene.setGroundMode(id === 'photo' ? 'photo' : 'map');
    },
    setTime(id) {
      const s = scene.get();
      scene.changeView({ ...s.view, time: id });
    },

    numbers: {
      get(id) {
        return (scene.numbers() || []).find((n) => n.id === id) || null;
      }
    },
    /** The logged call behind a number, in the shape the receipt box reads. */
    async receipt(callId) {
      if (!byCall) {
        const list = await scene.receipts();
        byCall = new Map((list || []).map((r) => [r.call_id, r]));
      }
      const r = byCall.get(callId);
      return r ? { tool: r.tool, data_version: r.data_version, ts_utc: r.ts_utc, args: r.args, response: { summary: r.summary } } : null;
    },

    legends: () => [], // the scene has no legends yet
    keys: () => [], // the scene has no keys yet
    notices() {
      const s = scene.get();
      const out = [];
      if (s.loading && s.loading.length) out.push({ text: `Loading ${s.loading.join(', ')}`, tone: 'loading' });
      if (s.error) out.push({ text: s.error, tone: 'bad' });
      return out;
    }
  };
}
