#!/usr/bin/env python3
"""Entry point. The growth model of The Living City lives in backend/twin_api/network_growth.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from twin_api.network_growth import *  # noqa: E402,F401,F403  (re-exported for importers)
from twin_api.network_growth import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
