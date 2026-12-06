"""The ordered LangGraph used by the existing import worker."""

from collections.abc import Awaitable, Callable
from typing import TypedDict

from langgraph.graph import END, START, StateGraph


class State(TypedDict):
    revision: int | None


async def run_graph(discover: Callable[[], Awaitable[None]], fetch: Callable[[], Awaitable[None]],
                    publish: Callable[[], Awaitable[int]]) -> int:
    async def find_sources(_state: State) -> dict:
        await discover()
        return {}

    async def download_datasets(_state: State) -> dict:
        await fetch()
        return {}

    async def import_city(_state: State) -> dict:
        return {"revision": await publish()}

    graph = (
        StateGraph(State)
        .add_node("find_sources", find_sources)
        .add_node("download_datasets", download_datasets)
        .add_node("import_city", import_city)
        .add_edge(START, "find_sources")
        .add_edge("find_sources", "download_datasets")
        .add_edge("download_datasets", "import_city")
        .add_edge("import_city", END)
        .compile()
    )
    return (await graph.ainvoke({"revision": None}))["revision"]
