"""Repository paths shared by the API, the worker and the command-line modules.

Standard library only, so analysis modules stay importable without the web stack.
"""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
