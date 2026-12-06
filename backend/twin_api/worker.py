import logging

from procrastinate import App, PsycopgConnector

from .db import require_database_url


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    url = require_database_url().set(drivername="postgresql")
    app = App(connector=PsycopgConnector(conninfo=url.render_as_string(hide_password=False)))
    app.run_worker()


if __name__ == "__main__":
    main()
