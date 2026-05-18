"""Test file to execute all BDD scenarios from feature files.

Step definitions are automatically discovered and registered by
conftest.py — no manual imports needed.
"""

from pathlib import Path

from pytest_bdd import scenarios

TESTS_DIR = Path(__file__).parent
FEATURES_DIR = TESTS_DIR / "features"

FEATURE_PATHS = [str(f.absolute()) for f in FEATURES_DIR.glob("*.feature")]

if FEATURE_PATHS:
    scenarios(*FEATURE_PATHS)
# else: pytest_bdd raises if scenarios() is called with no paths; the
# scaffold deliberately stays no-op until Phase 7 lands the .feature files.
