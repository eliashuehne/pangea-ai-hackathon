#!/usr/bin/env python3
"""Compatibility entry point. The safe street network lives in backend/twin_api/safe_network.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from twin_api.safe_network import *  # noqa: E402,F401,F403  (re-exported for importers)
from twin_api.safe_network import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
