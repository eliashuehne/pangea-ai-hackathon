import logging

from .jobs import QUEUE, make_app


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    make_app().run_worker(queues=[QUEUE])


if __name__ == "__main__":
    main()
