"""Unit-test conftest for cpe-gateway Robot keywords.

Ensures the ``robot_fw/`` subtree is importable regardless of pytest
invocation cwd so the loader module can resolve sibling paths.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Add robot_fw/ to sys.path so the loader can resolve absolute paths
# without inheriting cwd from the runner.
_ROBOT_FW = Path(__file__).resolve().parent.parent
if str(_ROBOT_FW) not in sys.path:
    sys.path.insert(0, str(_ROBOT_FW))
