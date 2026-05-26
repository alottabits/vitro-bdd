"""Unit-test conftest for cpe-gateway step definitions.

Ensures ``step_defs/`` is importable regardless of pytest invocation cwd, so
``from step_defs.firewall_steps import ...`` works from unit tests under
``unit/test_step_defs/``.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Add pytest_fw/ to sys.path so step_defs/* becomes a top-level package
_PYTEST_FW = Path(__file__).resolve().parent.parent
if str(_PYTEST_FW) not in sys.path:
    sys.path.insert(0, str(_PYTEST_FW))
