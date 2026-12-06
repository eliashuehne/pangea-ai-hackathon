import logging
import os

from .jobs import QUEUE, _engine, make_app

log = logging.getLogger(__name__)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    from .workflow.housekeeping import fail_stale_jobs

    # Jobs left behind by a worker that died before this one started.
    try:
        fail_stale_jobs(_engine())
    except Exception:
        log.exception("housekeeping at worker start failed")
    concurrency = max(1, int(os.environ.get("WORKER_CONCURRENCY", "4")))
    make_app().run_worker(queues=[QUEUE], concurrency=concurrency, fetch_job_polling_interval=2.0)


if __name__ == "__main__":
    main()
