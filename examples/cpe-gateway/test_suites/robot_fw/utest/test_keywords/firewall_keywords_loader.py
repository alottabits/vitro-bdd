"""Importlib loader for the Robot keyword library.

Pulls ``FirewallKeywords.py`` from ``test_suites/robot_fw/libraries/``
without going through Robot's runner — so pytest can unit-test the
keyword *functions* directly with mocked contexts, the same way the
pytest-bdd suite tests step defs without invoking pytest-bdd.

The library file is named ``FirewallKeywords.py`` (matching the class
name) so Robot's library loader finds the class automatically; the
loader here uses the same on-disk file so unit tests exercise the
same code Robot does at runtime.

Pattern from ``references/ROBOT_UTEST_STRUCTURE.md`` in the
``create-test-suite`` skill: the loader is the only thing the test
files import; it shields them from any module-level side effects the
library might have during normal Robot import.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[4]
_LIB_PATH = _ROOT / "test_suites" / "robot_fw" / "libraries" / "FirewallKeywords.py"

_spec = importlib.util.spec_from_file_location("FirewallKeywords", _LIB_PATH)
if _spec is None or _spec.loader is None:
    raise RuntimeError(f"could not load FirewallKeywords from {_LIB_PATH}")
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

FirewallKeywords = _mod.FirewallKeywords
_LOCATION_TO_PROTOCOL = _mod._LOCATION_TO_PROTOCOL
ScenarioEndpoint = _mod.ScenarioEndpoint

# Module object exposed for unit tests that need to monkeypatch the
# library's module-level names (``VitroLibrary``, ``reset_to_factory_default``,
# ``wait_for_endpoint_ready``, ``_get_listener``). Test files should
# ``from .firewall_keywords_loader import firewall_keywords_module as fk``
# and call ``monkeypatch.setattr(fk, "<name>", ...)`` — patching anything
# else would target a different module instance.
firewall_keywords_module = _mod
