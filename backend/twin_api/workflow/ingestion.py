"""The LangGraph of the import worker: find sources, download datasets, import the city.

Find sources and download datasets are retried by LangGraph (RetryPolicy) when they raise
anything but a ``permanent`` error, such as a failed required PangeAI export. A retried
download skips the exports that already finished, so it only repeats what failed.
Importing the city publishes a revision and is not retried.
"""

from collections.abc import Awaitable, Callable, Sequence
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy

ATTEMPTS = 3


class State(TypedDict):
    revision: int | None


def retry_policy(permanent: Sequence[type[BaseException]] = (), *, initial_interval: float = 5.0) -> RetryPolicy:
    def retry_on(exc: Exception) -> bool:
        return not isinstance(exc, tuple(permanent))

    return RetryPolicy(max_attempts=ATTEMPTS, initial_interval=initial_interval, backoff_factor=3.0,
                       retry_on=retry_on)


async def run_graph(discover: Callable[[], Awaitable[None]], fetch: Callable[[], Awaitable[None]],
                    publish: Callable[[], Awaitable[int]], *,
                    permanent: Sequence[type[BaseException]] = (), retry_interval: float = 5.0) -> int:
    async def find_sources(_state: State) -> dict:
        await discover()
        return {}

    async def download_datasets(_state: State) -> dict:
        await fetch()
        return {}

    async def import_city(_state: State) -> dict:
        return {"revision": await publish()}

    retry = retry_policy(permanent, initial_interval=retry_interval)
    graph = (
        StateGraph(State)
        .add_node("find_sources", find_sources, retry_policy=retry)
        .add_node("download_datasets", download_datasets, retry_policy=retry)
        .add_node("import_city", import_city)
        .add_edge(START, "find_sources")
        .add_edge("find_sources", "download_datasets")
        .add_edge("download_datasets", "import_city")
        .add_edge("import_city", END)
        .compile()
    )
    return (await graph.ainvoke({"revision": None}))["revision"]
