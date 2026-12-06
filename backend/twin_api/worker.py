import logging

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
    make_app().run_worker(queues=[QUEUE])


if __name__ == "__main__":
    main()
