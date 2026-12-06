#!/usr/bin/env python3
"""Compatibility entry point. The network check lives in backend/twin_api/network.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from twin_api.network import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
