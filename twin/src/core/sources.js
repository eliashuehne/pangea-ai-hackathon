// Every file the twin reads, with the toolkit call that produced it.
// Paths are relative to the repo root. The call_id is the receipt: the same id
// is in the file name and in data/calllog.jsonl.
// Do not copy numbers out of these files into code. Read them at run time.

export const CITY = {
  name: 'Valencia',
  boundary_ref: 'e39384d8b7900f24',
  find_place_call_id: '6d3ee25abd3381f0', // boundary preview geometry is in the call log answer
  check_city_call_id: '9924905561477caa'
};

export const SOURCES = {
  // 100 m grid: population, built_surface, flood_river (m, 1-in-500), flood_river:in_zone,
  // flood_coast (share), liquefaction:*, landslide:*, wildfire:* and wildfire:in_zone,
  // quake_pga, hot_days. 179 x 322 cells.
  grid100: { path: 'data/raw/6b9539797ece4388_export-grid-population-built-surface-flo.tif', call_id: '6b9539797ece4388', tool: 'export_grid' },
  // 50 m grid: flood_coast (share), flood_river (m, 1-in-500), flood_river:in_zone, elevation (m). 358 x 642 cells.
  grid50: { path: 'data/raw/b208de52e1b9ee72_export-grid-flood-coast-flood-river-elev.tif', call_id: 'b208de52e1b9ee72', tool: 'export_grid' },
  // 100 m grid: flood_river_rp100 (m), flood_river_rp10 (m), solar_ghi, wind_speed_100m.
  gridReturnPeriods: { path: 'data/raw/9c59901d217b616d_export-grid-flood-river-rp100-flood-rive.tif', call_id: '9c59901d217b616d', tool: 'export_grid' },
  // 100 m grid: land_cover:* shares, elevation, slope, solar_pvout, wind_power_100m,
  // cooling_degree_days, greenness, tree_height, biomass, water_occurrence.
  gridLand: { path: 'data/raw/28b471bd4bc88dc6_export-grid-land-cover-elevation-slope-s.tif', call_id: '28b471bd4bc88dc6', tool: 'export_grid' },
  // 100 m grid: building_height_100m (m, mean per cell, GHSL).
  gridHeight: { path: 'data/raw/e54371a0c1e50938_export-grid-building-height-100m.tif', call_id: 'e54371a0c1e50938', tool: 'export_grid' },

  // City boundary: the preview outline from the find_place answer, written by scripts/boundary.py.
  // The toolkit gives no finer outline. The file arrives with the branch register-readme; until then
  // read the same geometry from the call log (see the skeleton in layers/city.js).
  boundary: { path: 'data/boundary.geojson', call_id: '6d3ee25abd3381f0', tool: 'find_place' },

  // Overture features. buildings: height_m (sparse), num_floors (about 59 %). roads: class, name.
  buildings: { path: 'data/raw/1c93ea29099c3ea4_export-features-buildings.geojson', call_id: '1c93ea29099c3ea4', tool: 'export_features' },
  roads: { path: 'data/raw/b0896891eb575025_export-features-roads.geojson', call_id: 'b0896891eb575025', tool: 'export_features' },
  railways: { path: 'data/raw/b7d392255c5ea965_export-features-railways.geojson', call_id: 'b7d392255c5ea965', tool: 'export_features' },
  waterways: { path: 'data/raw/9800863458d2fb85_export-features-waterways.geojson', call_id: '9800863458d2fb85', tool: 'export_features' },
  protectedAreas: { path: 'data/raw/856950611c608c50_export-features-protected-areas.geojson', call_id: '856950611c608c50', tool: 'export_features' },
  substations: { path: 'data/raw/ba6184d9d4c60671_export-features-substations.geojson', call_id: 'ba6184d9d4c60671', tool: 'export_features' },
  powerLines: { path: 'data/raw/9da4aea3e52ec445_export-features-power-lines.geojson', call_id: '9da4aea3e52ec445', tool: 'export_features' },

  // The plan (role "plan and data"). Geometry is MultiPolygon of 100 m cells.
  // districts: residents, built_m2, receipt (read_sites call_id or null), verified, residents_today,
  //            residents_moved_in, cells, area_m2, density_per_ha
  // freedLand: hazards, new_use, residents_before, built_m2_before, cells, area_m2
  // moves: [{from_block, to_block, residents}], blocks are 10 x 10 cells of the 100 m grid
  districts: { path: 'plan/districts.geojson' },
  freedLand: { path: 'plan/freed_land.geojson' },
  moves: { path: 'plan/moves.json' },
  planMeta: { path: 'plan/plan_meta.json' },

  // The living network (network format v1, branch netzmodell, scripts/build_network.py).
  // edges: order, dist_m, length_m, class, crossing, flow. crossings: id, name, required, depth_max_m,
  // flood_level_m, anchor, zone_length_m, trips_share, receipt, verified, numbers. cut: hazards.
  networkEdges: { path: 'network/edges.geojson' },
  networkCrossings: { path: 'network/crossings.geojson' },
  networkCut: { path: 'network/cut.geojson' },
  networkMeta: { path: 'network/meta.json' },

  // The grown network (format living-city-growth/1, branch wachstum, backend/twin_api/network_growth.py):
  // tubes with reach_m, zone_m, crossing, alive; frames with the tube radius per tube and frame.
  growthTubes: { path: 'network/growth/tubes.geojson' },
  growthFrames: { path: 'network/growth/frames.json' },
  growthCrossings: { path: 'network/growth/crossings.geojson' },
  growthMeta: { path: 'network/growth/meta.json' },

  // City systems (contract in systems/README.md): one merged file from scripts/systems/build_sites.py.
  // Feature: id, system (energy, transit, shade, shelters), kind, measures with the unit in the name,
  // call_ids, receipt, verified; optional name, why, numbers.
  systemSites: { path: 'systems/sites.geojson' },

  // Registry of every number shown anywhere, built by scripts/register.py from data/numbers.d/.
  // Entry: {id, value, unit, text, source, data_version, verified, call_id}. Ids look like
  // valencia.today.flood_river.residents_in_zone and valencia.plan.flood_river.residents_in_zone.
  numbers: { path: 'data/numbers.json' },
  calllog: { path: 'data/calllog.jsonl' }
};
