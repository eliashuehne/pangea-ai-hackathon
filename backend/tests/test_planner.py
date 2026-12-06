"""Tests for the unified city planner: flow solver, dataset map, smart strategies, contracts."""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import insert, text

from twin_api.city_datasets import DATASETS
from twin_api.db import projects, revisions
from twin_api.history.commits import record_revision
from twin_api.paths import REPO_ROOT
from twin_api.planner import models
from twin_api.planner.flow import solve_min_cost_flow
from twin_api.planner.smart import default_strategies, explain_tradeoffs, generate_strategy_specs

EXAMPLES = REPO_ROOT / "contracts/examples"


def test_planner_contract_examples_match_models():
    models.Scorecard.model_validate_json((EXAMPLES / "planner-scorecard.json").read_text(encoding="utf-8"))
    models.ProposalListResponse.model_validate_json((EXAMPLES / "planner-proposals.json").read_text(encoding="utf-8"))
    models.PlannerRun.model_validate_json((EXAMPLES / "planner-run.json").read_text(encoding="utf-8"))
    models.ChatResponse.model_validate_json((EXAMPLES / "planner-chat.json").read_text(encoding="utf-8"))


def test_min_cost_flow_places_all_residents_and_respects_capacity():
    demand = {0: 60.0, 1: 40.0}
    room = {10: 50.0, 11: 30.0, 12: 50.0}
    result = solve_min_cost_flow(demand, room, width=10, kx=100.0, ky=100.0)
    assert not result.unplaced
    moved = sum(amt for _, _, amt, _ in result.moves)
    assert round(moved) == 100
    by_target: dict[int, float] = {}
    for _, target, amt, _ in result.moves:
        by_target[target] = by_target.get(target, 0.0) + amt
    for t, cap in room.items():
        assert by_target.get(t, 0.0) <= cap + 1e-6


def test_min_cost_flow_coarsens_large_grids():
    demand = {r * 100 + c: 10.0 for r in range(30) for c in range(30)}
    room = {r * 100 + c: 15.0 for r in range(50, 80) for c in range(30)}
    result = solve_min_cost_flow(demand, room, width=100, kx=100.0, ky=100.0, max_nodes=400)
    assert result.coarsen_factor >= 2
    assert not result.unplaced
    assert round(sum(amt for _, _, amt, _ in result.moves)) == 9000


def test_dataset_map_covers_all_city_datasets():
    from twin_api.planner.datasets import DATASET_MAP

    assert set(DATASET_MAP) == set(DATASETS)
    for ds_id, mapping in DATASET_MAP.items():
        assert mapping.dataset_id == ds_id
        assert mapping.objectives
        assert mapping.role in {"primary", "constraint", "fallback", "context"}


def test_smart_planner_strategies_and_explanation_with_mock_nim(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "mock-key")
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        if len(calls) == 1:
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({
                "strategies": [
                    {"id": "retreat", "name": "Managed retreat", "favoured_freed_use": "flood_storage"},
                    {"id": "transit", "name": "Transit infill", "prefer_transit_corridors": True},
                    {"id": "shade", "name": "Heat & shade", "favoured_freed_use": "park", "max_plantings": 25},
                ]
            })}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": (
            "Managed retreat removes hazard exposure while transit infill reduces average move distance."
        )}}]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        specs = generate_strategy_specs({"project_id": "demo", "revision": 1}, client=client)
        assert [s.id for s in specs] == ["retreat", "transit", "shade"]
        sc = models.Scorecard.model_validate_json((EXAMPLES / "planner-scorecard.json").read_text())
        text_summary = explain_tradeoffs([(specs[0], "proposals/smart-1", sc)], client=client)
        assert "Managed retreat" in text_summary

    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    assert len(default_strategies()) >= 3
    fallback_text = explain_tradeoffs([(default_strategies()[0], "proposals/smart-1", sc)])
    assert "88.4" in fallback_text


def test_city_chat_langgraph_and_deterministic_fallback(monkeypatch):
    from fastapi.testclient import TestClient
    from twin_api.main import app
    from twin_api.planner.chat import run_city_chat
    from twin_api.sources import FixtureSource

    monkeypatch.setenv("TWIN_DATA_SOURCE", "fixture")
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.delenv("NOUS_API_KEY", raising=False)
    source = FixtureSource(REPO_ROOT)
    projects_list = source.list_projects()
    pid = projects_list[0].id

    res = run_city_chat(source, pid, [models.ChatMessageIn(role="user", content="What are the biggest problems in this city?")])
    assert res.mode == "deterministic"
    assert res.reply
    assert "city_overview" in res.tools_used
    assert "Verified figures:" not in res.reply

    # Also test the LangGraph create_react_agent tool-calling loop with a mocked LLM endpoint.
    monkeypatch.setenv("NVIDIA_API_KEY", "mock-key")
    llm_turns = []

    def respond_chat(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        llm_turns.append(body)
        if len(llm_turns) == 1:
            return httpx.Response(200, json={"choices": [{"message": {
                "content": "",
                "tool_calls": [{
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "city_overview", "arguments": "{}"},
                }, {
                    "id": "show_areas",
                    "type": "function",
                    "function": {
                        "name": "offer_hazard_overlays",
                        "arguments": '{"layers": ["river", "coast", "river"]}',
                    },
                }],
            }}]})
        return httpx.Response(200, json={"choices": [{"message": {
            "content": "The river and coastal flood zones are mapped.",
        }}]})

    with httpx.Client(transport=httpx.MockTransport(respond_chat)) as client:
        llm_res = run_city_chat(
            source, pid,
            [models.ChatMessageIn(role="user", content="What are the biggest problems in this city?")],
            client=client,
        )
        assert llm_res.mode == "llm"
        assert "city_overview" in llm_res.tools_used
        assert llm_res.reply == "The river and coastal flood zones are mapped."
        assert llm_res.model_dump()["map_actions"] == [
            {"type": "show_hazard", "layer": "river"},
            {"type": "show_hazard", "layer": "coast"},
        ]
        system_context = next(
            message["content"] for message in llm_turns[0]["messages"] if message["role"] == "system"
        )
        assert projects_list[0].name in system_context
        assert '"residents"' in system_context

    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)

    with TestClient(app) as client:
        resp = client.post(f"/api/v1/projects/{pid}/planner/chat", json={
            "messages": [{"role": "user", "content": "What are the biggest flood problems?"}],
        })
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["reply"]
        assert "city_overview" in data["tools_used"]


def test_all_14_evaluators_registered():
    from twin_api.save_city.evaluate import EVALUATORS
    from twin_api.save_city.readiness import STEPS

    step_keys = {s.key for s in STEPS}
    assert step_keys <= set(EVALUATORS)


def test_proposal_layers_and_selected_proposal_in_postgis(monkeypatch):
    if not (url := os.environ.get("TEST_DATABASE_URL")):
        pytest.skip("set TEST_DATABASE_URL to a disposable PostGIS database")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("TWIN_DATA_SOURCE", "postgis")

    from fastapi.testclient import TestClient
    from twin_api.history.commits import Author, commit_state
    from twin_api.jobs import _engine
    from twin_api.main import app

    _engine.cache_clear()
    engine = _engine()
    project_id = f"planner-test-{uuid.uuid4().hex[:8]}"
    config = Config(REPO_ROOT / "backend/alembic.ini")
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "heads")
        connection.commit()

    with engine.begin() as connection:
        connection.execute(insert(projects).values(id=project_id, name="Planner Test", current_revision=1))
        connection.execute(insert(revisions).values(project_id=project_id, revision=1))
        base = record_revision(connection, project_id, 1)
        commit_state(
            connection, project_id, "proposals/v0e", base,
            layers={
                "plan.districts": [{
                    "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [0.01, 0], [0.01, 0.01], [0, 0.01], [0, 0]]]},
                    "properties": {"id": "d1", "residents_moved_in": 100},
                }],
                "plan.freed_land": [{
                    "geometry": {"type": "Polygon", "coordinates": [[[0.02, 0], [0.03, 0], [0.03, 0.01], [0.02, 0.01], [0.02, 0]]]},
                    "properties": {"id": "f1", "new_use": "floodable river park"},
                }],
            },
            blobs={},
            author=Author("agent", "test"),
            message="Test proposal",
            receipt_ids=["r1"],
        )

    try:
        with TestClient(app) as client:
            plist = client.get(f"/api/v1/projects/{project_id}/planner/proposals")
            assert plist.status_code == 200, plist.text
            assert plist.json()["proposals"][0]["ref"] == "proposals/v0e"

            layer = client.get(f"/api/v1/projects/{project_id}/layers/plan.districts")
            assert layer.status_code == 200
            assert layer.json()["features"][0]["properties"]["residents_moved_in"] == 100

            patch = client.patch(f"/api/v1/projects/{project_id}", json={"selected_proposal": "proposals/v0e"})
            assert patch.status_code == 200
            assert patch.json()["selected_proposal"] == "proposals/v0e"
    finally:
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM projects WHERE id = :p"), {"p": project_id})
        engine.dispose()
        _engine.cache_clear()


def test_city_chat_discovers_layers_in_the_published_project_revision(monkeypatch):
    if not (url := os.environ.get("TEST_DATABASE_URL")):
        pytest.skip("set TEST_DATABASE_URL to a disposable PostGIS database")

    from fastapi.testclient import TestClient

    from twin_api.db import create_database_engine, require_database_url, revision_layers
    from twin_api.main import app

    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("TWIN_DATA_SOURCE", "postgis")
    monkeypatch.setenv("SAVE_CITY_LLM_PROVIDER", "nvidia")
    monkeypatch.setenv("NVIDIA_API_KEY", "mock-key")
    monkeypatch.delenv("NOUS_API_KEY", raising=False)
    engine = create_database_engine(require_database_url())
    project_id = f"chat-test-{uuid.uuid4().hex[:8]}"
    other_id = f"{project_id}-other"

    config = Config(REPO_ROOT / "backend/alembic.ini")
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "heads")
        connection.commit()

    with engine.begin() as connection:
        connection.execute(insert(projects), [
            {"id": project_id, "name": "Chat Test", "current_revision": 2},
            {"id": other_id, "name": "Other Project", "current_revision": 1},
        ])
        connection.execute(insert(revisions), [
            {"project_id": project_id, "revision": 1},
            {"project_id": project_id, "revision": 2},
            {"project_id": other_id, "revision": 1},
        ])
        connection.execute(insert(revision_layers), [
            {"project_id": project_id, "revision": 1, "key": "flood.old", "title": "Older flood map", "receipt_ids": ["old"]},
            {"project_id": project_id, "revision": 2, "key": "flood.current", "title": "Published flood map", "receipt_ids": ["current"]},
            {"project_id": other_id, "revision": 1, "key": "flood.other", "title": "Other flood map", "receipt_ids": ["other"]},
        ])

    def respond(endpoint, **kwargs):
        messages = kwargs["json"]["messages"]
        if messages[-1]["role"] == "user":
            message = {"tool_calls": [{
                "id": "find_layers",
                "function": {"name": "inspect_layer", "arguments": '{"query": "flood"}'},
            }]}
        else:
            layers = json.loads(messages[-1]["content"])["layers"]
            message = {"content": ", ".join(layer["title"] for layer in layers)}
        return httpx.Response(200, request=httpx.Request("POST", endpoint), json={"choices": [{"message": message}]})

    monkeypatch.setattr(httpx, "post", respond)
    try:
        with TestClient(app) as client:
            response = client.post(f"/api/v1/projects/{project_id}/planner/chat", json={
                "messages": [{"role": "user", "content": "Which flood maps are available?"}],
            })
        assert response.status_code == 200, response.text
        answer = response.json()
        assert answer["mode"] == "llm"
        assert answer["reply"] == "Published flood map"
        assert answer["receipt_ids"] == ["current"]
    finally:
        with engine.begin() as connection:
            connection.execute(projects.delete().where(projects.c.id.in_((project_id, other_id))))
        engine.dispose()


@pytest.mark.parametrize(
    ("question", "model_reply", "expected"),
    [
        (
            "Which areas are most exposed to flooding?",
            "The river and coastal flood zones have the most exposure.",
            ["river", "coast"],
        ),
        (
            "Show me both of those.",
            'offer_hazard_overlays(layers=["river", "coast"])',
            ["river", "coast"],
        ),
        (
            "How many people live in the flood zone?",
            "The project's verified figures give the affected population.",
            [],
        ),
    ],
)
def test_city_chat_map_actions_when_model_skips_tool(monkeypatch, question, model_reply, expected):
    from twin_api.planner.chat import run_city_chat
    from twin_api.sources import FixtureSource

    monkeypatch.setenv("SAVE_CITY_LLM_PROVIDER", "nvidia")
    monkeypatch.setenv("NVIDIA_API_KEY", "mock-key")
    source = FixtureSource(REPO_ROOT)

    def respond(request):
        return httpx.Response(200, request=request, json={"choices": [{"message": {"content": model_reply}}]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        answer = run_city_chat(source, "valencia", [models.ChatMessageIn(role="user", content=question)], client=client)

    assert answer.mode == "llm"
    assert [action.layer for action in answer.map_actions] == expected
    assert "offer_hazard_overlays" not in answer.reply
