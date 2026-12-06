"""Repository paths shared by the API, the worker and the command-line modules.

Standard library only, so analysis modules stay importable without the web stack.

In the containers the code lives in /app/backend while compose mounts the checkout
at /app/repo and sets TWIN_FIXTURE_ROOT to it, so REPO_ROOT follows that setting.
Without it, REPO_ROOT is the checkout this file sits in.
"""

import os
from pathlib import Path

REPO_ROOT = Path(os.environ.get("TWIN_FIXTURE_ROOT") or Path(__file__).resolve().parents[2])
