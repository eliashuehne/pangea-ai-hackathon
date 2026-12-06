#!/usr/bin/env python3
"""Compatibility entry point. The grid reader lives in backend/twin_api/grid.py.

Older scripts import read_grid and num from here; new code imports twin_api.grid.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from twin_api.grid import *  # noqa: E402,F401,F403
from twin_api.grid import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
