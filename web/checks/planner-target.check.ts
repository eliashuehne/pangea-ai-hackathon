// Run with Node 22+ after installing the web dependencies.
import assert from "node:assert/strict";
import type { Geom, OptimizeRequest } from "../src/twin/planner/api.ts";
import {
  applyCandidate,
  dropAction,
  getPlanner,
  placeObject,
  removeObject,
  resetPlannerFor,
  resetToPlan,
  setPlanner,
  undo,
} from "../src/twin/planner/store.ts";

const first: Geom = {
  type: "Polygon",
  coordinates: [[[0, 0], [1, 0], [1, 1], [0, 0]]],
};
const second: Geom = {
  type: "Polygon",
  coordinates: [[[2, 0], [3, 0], [3, 1], [2, 0]]],
};
const search: OptimizeRequest = {
  baseline: "plan_v0e",
  object_type: "park",
  size: 5,
  move_object_id: null,
  weights: {},
  top_k: 5,
  min_separation_m: 500,
  exclude: null,
};

for (const [method, remove] of Object.entries({
  undo,
  reset: resetToPlan,
  drop: () => dropAction(getPlanner().actions[0].id),
  remove: () => removeObject(getPlanner().actions[0].id, []),
})) {
  resetPlannerFor(method);
  setPlanner({ optimize: search, hoverCandidate: 1 });
  applyCandidate(first, []);
  const target = getPlanner().actions[0].id;
  applyCandidate(second, []);
  assert.equal(getPlanner().actions.length, 1);
  assert.equal(getPlanner().actions[0].id, target);
  assert.deepEqual(getPlanner().actions[0].to, second);
  undo();
  assert.deepEqual(getPlanner().actions[0].to, first);
  assert.equal(getPlanner().optimizeFor, target, "Undoing only an alternative keeps the optimizer target");

  remove();
  assert.deepEqual(getPlanner().actions, [], method);
  assert.equal(getPlanner().selected, null, method);
  assert.equal(getPlanner().optimize, null, method);
  assert.equal(getPlanner().optimizeFor, null, method);
  assert.equal(getPlanner().hoverCandidate, null, method);
}

resetPlannerFor("unrelated");
setPlanner({ optimize: search });
applyCandidate(first, []);
const target = getPlanner().actions[0].id;
placeObject("park", 5, second);
dropAction(getPlanner().actions[1].id);
assert.equal(getPlanner().optimizeFor, target, "Removing another placement keeps the optimizer target");
console.log("Planner target checks passed.");
