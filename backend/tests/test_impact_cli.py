"""Impact model command line: scenario expansion, register fragment, written outputs.

unittest classes, so the file runs with pytest and with ``python3 -m unittest`` from backend/.
"""
import json
import os
import subprocess
import sys
import unittest

from twin_api import register as R
from twin_api.impact import cli
from twin_api.paths import REPO_ROOT


def _state():
    if not hasattr(_state, "s"):
        _state.s = cli.get_engine_state()
    return _state.s


class ScenarioExpansion(unittest.TestCase):
    def test_js_rounding_matches_math_round(self):
        self.assertEqual(cli.js_round7(-0.3712345649), -0.3712346)
        self.assertEqual(cli.js_round7(39.4651234449), 39.4651234)
        self.assertEqual(cli.js_round7(-0.3712345449), -0.3712345)

    def test_drag_is_the_planners_move(self):
        s = _state()
        oid = "wetland:SH-W-07-10"
        obj = s.objects[oid]
        act = cli.expand_action(s, "t", {"move": oid, "shift_cells": {"east": 2, "north": -1}}, [], {})
        self.assertEqual(act["kind"], "move")
        self.assertEqual(act["id"], "a1")
        self.assertEqual(act["object_id"], oid)
        self.assertEqual(act["object_type"], "wetland")
        self.assertEqual(act["from"], obj["geometry"])
        self.assertEqual(act["fill_origin"], "swap")
        self.assertIsNone(act["size"])
        # every vertex moves two cells east and one south, rounded as the planner rounds
        def first_vertex(g):
            c = g["coordinates"]
            return c[0][0] if g["type"] == "Polygon" else c[0][0][0]

        self.assertEqual(act["to"]["type"], obj["geometry"]["type"])
        src, dst = first_vertex(obj["geometry"]), first_vertex(act["to"])
        self.assertEqual(dst, [cli.js_round7(src[0] + 2 * s.px), cli.js_round7(src[1] - s.px)])
        # the cells the engine reads from the target are the object's cells, shifted
        before = set(s.object_cells(oid))
        after = set(s.rasterize(act["to"]))
        shifted = {i + 2 + s.w for i in before}
        self.assertTrue(after <= shifted)
        self.assertGreaterEqual(len(after), len(before) - 1)

    def test_apply_candidate_places_or_moves(self):
        s = _state()
        geom = {"type": "MultiPolygon", "coordinates": [[[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]]]}
        runs = {
            "new": {"kind": "optimize", "request": {"object_type": "park", "size": 5, "move_object_id": None},
                    "answer": {"candidates": [{"rank": 1, "geometry": geom}]}},
            "move": {"kind": "optimize", "request": {"object_type": "wetland", "size": 5.4,
                                                     "move_object_id": "wetland:SH-W-07-10"},
                     "answer": {"candidates": [{"rank": 1, "geometry": geom}]}},
        }
        place = cli.expand_action(s, "t", {"apply_candidate": {"scenario": "new", "rank": 1}}, [], runs)
        self.assertEqual(place, {"id": "a1", "kind": "place", "object_type": "park", "object_id": None,
                                 "from": None, "to": geom, "fill_origin": None, "size": 5})
        move = cli.expand_action(s, "t", {"apply_candidate": {"scenario": "move"}}, [place], runs)
        self.assertEqual(move["id"], "a2")
        self.assertEqual(move["kind"], "move")
        self.assertEqual(move["from"], s.objects["wetland:SH-W-07-10"]["geometry"])
        self.assertEqual(move["to"], geom)
        with self.assertRaises(cli.ScenarioError):
            cli.expand_action(s, "t", {"apply_candidate": {"scenario": "move", "rank": 2}}, [], runs)
        with self.assertRaises(cli.ScenarioError):
            cli.expand_action(s, "t", {"move": "park:none"}, [], runs)

    def test_scenario_file_is_valid(self):
        doc = cli.load_scenarios()
        names = [x["name"] for x in doc["scenarios"]]
        seen = set()
        for x in doc["scenarios"]:
            for a in (x.get("request") or {}).get("actions") or []:
                if "apply_candidate" in a:
                    self.assertIn(a["apply_candidate"]["scenario"], seen, f"{x['name']} needs it earlier")
            seen.add(x["name"])
        self.assertIn(doc["examples"]["evaluate"], names)
        self.assertIn(doc["examples"]["optimize"], names)


class WrittenOutputs(unittest.TestCase):
    """The committed outputs: register fragment, results and examples."""

    @classmethod
    def setUpClass(cls):
        cls.results = json.loads((REPO_ROOT / cli.RESULTS).read_text(encoding="utf-8"))
        cls.fragment = json.loads((REPO_ROOT / cli.FRAGMENT).read_text(encoding="utf-8"))

    def test_fragment_entries_follow_the_register_schema(self):
        self.assertEqual(self.fragment["area"], "impact")
        ids = [e["id"] for e in self.fragment["numbers"]]
        self.assertEqual(len(ids), len(set(ids)))
        for e in self.fragment["numbers"]:
            entry = dict(e, _area="impact")
            self.assertEqual(R.entry_errors(entry), [], e["id"])
            src = e["source"]
            self.assertEqual(src["kind"], "script")
            self.assertEqual(src["output"], cli.RESULTS)
            self.assertTrue(src["call_ids"])
            # the value is the one in the results file at the stated precision
            raw = R.resolve(self.results, src["path"])
            value, _ = R.shaped(raw, src, e["value"])
            self.assertTrue(R.same(value, e["value"]), (e["id"], raw, e["value"]))

    def test_every_scenario_has_numbers(self):
        subjects = {e["id"].split(".")[2] for e in self.fragment["numbers"]}
        for sc in self.results["scenarios"]:
            if sc["kind"] == "evaluate" and not sc["request"]["actions"]:
                self.assertIn("baseline", subjects)
            else:
                self.assertIn(sc["name"], subjects)

    def test_inputs_exist_and_calls_are_logged(self):
        logged = set()
        for line in (REPO_ROOT / "data/calllog.jsonl").read_text(encoding="utf-8").splitlines():
            if line.strip():
                logged.add(json.loads(line).get("call_id"))
        for f in self.results["inputs"]:
            self.assertTrue((REPO_ROOT / f).exists(), f)
        calls = {c for e in self.fragment["numbers"] for c in e["source"]["call_ids"]}
        self.assertTrue(calls <= logged, sorted(calls - logged))

    def test_examples_name_their_command_and_carry_no_illustrative_flag(self):
        for name in cli.EXAMPLE_FILES.values():
            doc = json.loads((REPO_ROOT / cli.EXAMPLES / name).read_text(encoding="utf-8"))
            self.assertNotIn("illustrative", doc, name)
            self.assertEqual(doc["_generated"]["command"], cli.RUN, name)


@unittest.skipIf(os.environ.get("IMPACT_SKIP_RERUN") == "1", "IMPACT_SKIP_RERUN=1")
class Reproducible(unittest.TestCase):
    def test_check_runs_every_scenario_again_without_a_difference(self):
        """A new run in a fresh process gives the committed results, fragment and examples."""
        p = subprocess.run([sys.executable, "-m", "twin_api.impact.cli", "check"], cwd=REPO_ROOT / "backend",
                           capture_output=True, text=True, timeout=600)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()
