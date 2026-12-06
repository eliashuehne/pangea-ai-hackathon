from copy import deepcopy

from twin_api.save_city.compare import compare_drafts


def draft(*, after=0, connected=100, parks=10, mean_move=200, unplaced=0):
    return [
        {"key": "housing", "changes": {"features": [{}]}, "receipt_ids": ["housing"],
         "outputs": {"mean_move_m": mean_move, "unplaced_residents": unplaced,
                     "unknown_residents": 0, "fully_relocated": unplaced == 0}},
        {"key": "roads", "outputs": {"largest_component_with_crossing": connected}, "receipt_ids": ["roads"]},
        {"key": "parks", "outputs": {"residents_with_modeled_walk": parks}},
        {"key": "stress_test", "outputs": {"exposure": {"flood": {"before": 15, "after": after}}}},
    ]


def test_comparison_uses_network_and_parks_across_drafts():
    checked = compare_drafts([
        ("balanced", draft(connected=100, parks=15, mean_move=160)),
        ("near_first", draft(connected=120, parks=10, mean_move=220)),
    ])
    assert checked["selected"] == "near_first"
    assert checked["candidates"][0]["metrics"]["residents_with_park_access"] == 15
    assert checked["candidates"][1]["receipt_ids"] == ["housing", "roads"]


def test_comparison_rejects_an_exposure_regression_even_with_more_connected_residents():
    checked = compare_drafts([
        ("balanced", draft()),
        ("near_first", draft(after=16, connected=10_000)),
    ])
    assert checked["selected"] == "balanced"
    assert checked["candidates"][1]["exposure_regressions"] == ["flood"]
    assert compare_drafts([("balanced", draft(after=16))])["selected"] is None


def test_unavailable_metric_is_not_a_measured_zero_or_a_ranking_advantage():
    baseline = draft(connected=0)
    alternate = deepcopy(baseline)
    alternate[1]["outputs"].clear()
    checked = compare_drafts([("balanced", baseline), ("near_first", alternate)])
    assert checked["selected"] == "balanced"
    assert checked["candidates"][0]["metrics"]["residents_connected"] == 0
    assert checked["candidates"][1]["metrics"]["residents_connected"] is None
    assert "More residents connected in the modeled flood" not in checked["priorities"]


def test_housing_shortfall_is_preserved_and_never_beats_a_fully_modeled_draft():
    checked = compare_drafts([
        ("balanced", draft(unplaced=150, connected=400)),
        ("near_first", draft(connected=100)),
    ])
    assert checked["selected"] == "near_first"
    assert checked["candidates"][0]["status"] == "partial"
    assert checked["candidates"][0]["metrics"]["unplaced_residents"] == 150


def test_comparison_uses_the_resolution_reported_to_users():
    checked = compare_drafts([
        ("balanced", draft(unplaced=203238.76863484975, connected=21_250_302)),
        ("near_first", draft(unplaced=203238.76863484972, connected=21_145_889)),
    ])
    assert checked["selected"] == "balanced"
    assert {candidate["metrics"]["unplaced_residents"] for candidate in checked["candidates"]} == {203_239}
    assert "more residents connected" in checked["decision"]


def test_workflow_recomputes_downstream_and_resumes_an_alternative(monkeypatch):
    from types import SimpleNamespace

    import pytest

    from twin_api.save_city import workflow

    dependencies = {
        "housing": [],
        "roads": ["housing"],
        "parks": ["roads", "housing"],
        "transmission": [],
        "stress_test": ["roads", "parks", "transmission"],
    }
    report = {"steps": [{"key": key, "status": "ready", "dependencies": value}
                        for key, value in dependencies.items()]}
    monkeypatch.setattr(workflow, "inspect_city", lambda *args, **kwargs: report)
    monkeypatch.setattr(workflow, "choose_step", lambda eligible: eligible[0]["key"])
    monkeypatch.setattr(workflow, "validate_changes", lambda engine, changes: changes)
    checkpoints, calls = [], []
    seen_failed_stage = False

    def evaluate(_source, _project, _revision, key, *, prior, variant="balanced"):
        nonlocal seen_failed_stage
        calls.append((key, variant))
        result = {"status": "completed", "receipt_ids": ["dataset"]}
        if key == "housing":
            recipients = 4 if variant == "balanced" else 7
            result["outputs"] = {"moves": [[1, recipients, 20]], "fully_relocated": True,
                                 "unplaced_residents": 0, "unknown_residents": 0}
            result["scene"] = {
                "id": "housing", "title": "Housing", "caption": "Show receiving areas.",
                "bbox": [0, 1, 2, 3], "receipt_ids": ["dataset"],
                "features": {"type": "FeatureCollection", "features": [
                    {"type": "Feature", "geometry": {"type": "Point", "coordinates": [1, 2]},
                     "properties": {"action": "receive"}},
                ]},
            }
        if key == "roads":
            assert prior["housing"]["outputs"]["moves"][0][1] == (4 if variant == "balanced" else 7)
            result["outputs"] = {"largest_component_with_crossing": 120 if variant == "near_first" else 60}
        if key == "parks":
            if variant == "near_first" and not seen_failed_stage:
                seen_failed_stage = True
                raise RuntimeError("worker interrupted")
            assert prior["roads"]["outputs"]["largest_component_with_crossing"] == (
                120 if variant == "near_first" else 60
            )
            result["outputs"] = {"residents_with_modeled_walk": 30}
        if key == "stress_test":
            assert "parks" in prior
            result["outputs"] = {"exposure": {"flood": {"before": 100, "after": 10}}}
        return result

    monkeypatch.setattr(workflow, "evaluate_step", evaluate)
    graph = workflow.make_graph(SimpleNamespace(engine=None), "any-city", 1,
                                lambda checkpoint: checkpoints.append(deepcopy(checkpoint)))
    with pytest.raises(RuntimeError, match="worker interrupted"):
        graph.invoke({"checkpoint": {}, "next_step": None}, config={"recursion_limit": 60})
    assert set(checkpoints[-1]["alternative_results"]["near_first"]) == {"housing", "roads"}
    state = graph.invoke({"checkpoint": checkpoints[-1], "next_step": None},
                         config={"recursion_limit": 60})["checkpoint"]
    assert state["comparison"]["selected"] == "near_first"
    assert state["comparison"]["candidates"][1]["metrics"]["residents_connected"] == 120
    assert calls.count(("transmission", "balanced")) == 1
    assert ("transmission", "near_first") not in calls
    assert calls.count(("roads", "near_first")) == 1
