"""pytest-bdd conftest.py - Auto-discover and register step definitions.

Ported from sdwan-digital-twin example.
Changes from boardfarm-bdd:
  - Imports from pytest_vitro instead of pytest_boardfarm3
  - Removed CPE/ACS-specific device fixtures
  - vitro_config fixture replaces boardfarm_config
"""

import ast
import importlib
import inspect
import logging
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest
from pytest_bdd import given, parsers, then, when
from pytest_vitro.vitro_fixtures import (
    vt_context,
    device_manager,
    vitro_config,
)

# Re-export fixtures so pytest discovers them
__all__ = ["vt_context", "device_manager", "vitro_config"]


# ---------------------------------------------------------------------------
# Per-step PASS/FAIL logging
# ---------------------------------------------------------------------------
# Surfaces a Gherkin step trace in pytest's "Captured log call" section,
# which pytest-html includes in the report. Set BDD_VERBOSE_FIXTURES=1 to
# re-enable pytest-bdd's chatty fixture-provider DEBUG logging.

if not os.environ.get("BDD_VERBOSE_FIXTURES"):
    logging.getLogger("pytest_bdd.scenario").setLevel(logging.WARNING)

_bdd_log = logging.getLogger("bdd")
_step_start: dict[int, float] = {}


def pytest_bdd_before_scenario(request, feature, scenario):
    _bdd_log.info("Scenario: %s  [%s]", scenario.name, feature.rel_filename)


def pytest_bdd_before_step(request, feature, scenario, step, step_func):
    _step_start[id(step)] = time.monotonic()
    _bdd_log.info("  %s %s ...", step.keyword.strip(), step.name)


def pytest_bdd_after_step(
    request, feature, scenario, step, step_func, step_func_args
):
    elapsed = time.monotonic() - _step_start.pop(id(step), time.monotonic())
    _bdd_log.info(
        "  PASS %s %s (%.2fs)", step.keyword.strip(), step.name, elapsed
    )


def pytest_bdd_step_error(
    request, feature, scenario, step, step_func, step_func_args, exception
):
    elapsed = time.monotonic() - _step_start.pop(id(step), time.monotonic())
    _bdd_log.error(
        "  FAIL %s %s (%.2fs) -- %s: %s",
        step.keyword.strip(),
        step.name,
        elapsed,
        type(exception).__name__,
        exception,
    )


# ---------------------------------------------------------------------------
# Session-scope DB hygiene
# ---------------------------------------------------------------------------
#
# State that leaks across scenarios (and across whole test-runner sessions)
# if not explicitly cleaned up:
#
#   * ``usr_preferences``  — per-user AVPs; UC-SIP-03 writes ``voicemail=1``
#                            for phone1 and an un-teardown'd row would
#                            silently redirect UC-SIP-01's busy/timeout/reject
#                            responses to voicemail (see
#                            ``route[VOICEMAIL_REROUTE]`` in the image cfg).
#   * ``presentity``,
#     ``active_watchers``,
#     ``watchers``         — presence/MWI PUBLISH/SUBSCRIBE state; DB-backed
#                            with no explicit teardown today.
#   * ``silo``             — offline SIP MESSAGEs; accumulate across runs.
#
# ``subscriber`` and ``location`` are deliberately NOT truncated:
#   - subscriber rows (test accounts 1000/2000/3000/voicemail) are static
#     fixtures re-added idempotently by kamctl at scenario start.
#   - location self-expires within registrar.max_expires (~180s); pjsua's
#     clean-shutdown sequence also emits an explicit un-REGISTER.
#
# ``dialog`` runs in memory (db_mode=0 in sip:v1.3.0 config) so doesn't
# persist across kamailio restarts — we rely on the container restart to
# clear it if ever needed.
# ---------------------------------------------------------------------------

_EPHEMERAL_TABLES = (
    "usr_preferences",
    "presentity",
    "active_watchers",
    "watchers",
    "silo",
    # pua is the PERSISTENT companion to pua.cleanup's in-memory sweep.
    # It stores every outgoing PUBLISH kamailio's pua module has sent
    # (keyed by pres_uri + event + etag). Truncating presentity alone
    # breaks the invariant that every pua row points to a real presentity
    # row: next PUBLISH arrives with SIP-If-Match referencing a ghost
    # etag, presence_mwi rejects with 412, NOTIFY is never dispatched.
    # Clearing pua in lockstep with presentity keeps the two tables
    # coherent so the first post-hygiene PUBLISH is treated as fresh.
    "pua",
)


def _sipcenter_available(timeout: float = 30.0) -> bool:
    """Return True if ``docker exec sipcenter mysql ping`` responds within *timeout*."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rc = subprocess.run(
            [
                "docker",
                "exec",
                "sipcenter",
                "bash",
                "-c",
                'mysqladmin --user=root --password="$KAM_DB_PWD" ping >/dev/null 2>&1',
            ],
            timeout=5,
            check=False,
        ).returncode
        if rc == 0:
            return True
        time.sleep(2)
    return False


def _truncate_ephemeral_tables() -> None:
    """TRUNCATE the per-run kamailio tables via ``docker exec sipcenter``."""
    for table in _EPHEMERAL_TABLES:
        subprocess.run(
            [
                "docker",
                "exec",
                "sipcenter",
                "bash",
                "-c",
                f'mysql -uroot -p"$KAM_DB_PWD" kamailio '
                f'-e "TRUNCATE TABLE {table}" 2>/dev/null || true',
            ],
            timeout=10,
            check=False,
        )


def _flush_pua_cache() -> None:
    """Reset kamailio so its pua-module in-memory cache is empty.

    pua keeps an in-memory record of every outgoing PUBLISH it originated,
    indexed by (presentity_uri, event). Subsequent pua.publish calls for
    the same tuple send SIP PUBLISH with ``SIP-If-Match`` referencing the
    cached SIP-ETag. When session hygiene wipes the ``presentity`` and
    ``pua`` tables but the in-memory map is still live, the next PUBLISH
    carries an If-Match that no longer exists in the DB — kamailio's
    presence_mwi rejects it ("No E-Tag match"), the presentity is never
    re-inserted, NOTIFY is never dispatched, and the MWI chain breaks
    silently even though the voicemail deposit itself worked.

    Neither ``pua.cleanup`` (removes only expired rows) nor TRUNCATE pua
    (DB-only) drops the in-memory map. The distro ``service kamailio
    restart`` on this image takes 30-60 s because the init.d script spins
    waiting for kamctl's unix socket to become writable post-start. A
    direct killall + re-exec is much faster (~10-15 s to the first
    responsive kamcmd).
    """
    subprocess.run(
        [
            "docker",
            "exec",
            "sipcenter",
            "bash",
            "-c",
            "killall -9 kamailio 2>/dev/null; sleep 1; "
            "mkdir -p /run/kamailio; chown kamailio:kamailio /run/kamailio; "
            "rm -f /run/kamailio/kamailio_rpc.sock /run/kamailio/kamailio_ctl; "
            "/usr/sbin/kamailio -f /etc/kamailio/kamailio.cfg "
            "-P /run/kamailio/kamailio.pid -m 64 -M 8 "
            "-u kamailio -g kamailio --atexit=no >/dev/null 2>&1; "
            "for i in $(seq 1 60); do "
            "  kamcmd core.uptime >/dev/null 2>&1 && exit 0; "
            "  sleep 1; "
            "done; exit 1",
        ],
        timeout=90,
        check=False,
    )


def _count_rows(table: str, where_clause: str = "1=1") -> int:
    """Return SELECT COUNT(*) for *table* under *where_clause*."""
    out = subprocess.run(
        [
            "docker",
            "exec",
            "sipcenter",
            "bash",
            "-c",
            f'mysql -uroot -p"$KAM_DB_PWD" kamailio -Nse '
            f'"SELECT COUNT(*) FROM {table} WHERE {where_clause}" 2>/dev/null',
        ],
        timeout=10,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    try:
        return int(out) if out else 0
    except ValueError:
        return 0


@pytest.fixture(scope="session", autouse=True)
def _sip_testbed_db_hygiene():
    """Session-scope: truncate ephemeral kamailio tables before any scenario runs.

    Guarantees a clean DB state regardless of what the previous test run or
    a crashed scenario left behind.  Runs AFTER the testbed is up (waits up
    to 30 s for sipcenter's MariaDB to answer a ping).

    Asserts on the voicemail-AVP row count after truncation to self-verify
    the cleanup actually landed (addresses the cross-scenario leak flagged
    in the run-7 live integration review).
    """
    if not _sipcenter_available():
        # Leave pytest to fail on the first scenario's fixture setup —
        # there's no useful work we can do if sipcenter isn't up.
        yield
        return

    _truncate_ephemeral_tables()
    _flush_pua_cache()

    # Self-check: the voicemail-AVP row count MUST be zero after truncation.
    # If it isn't, the TRUNCATE didn't apply (wrong DB, permissions, etc.)
    # and we want the whole session to fail loudly rather than silently
    # inherit cross-scenario state.
    residual = _count_rows("usr_preferences", "attribute='voicemail'")
    assert residual == 0, (
        f"Session-start DB hygiene failed: usr_preferences still has "
        f"{residual} voicemail row(s) after TRUNCATE. Check that the "
        f"sipcenter container and MariaDB are healthy before retrying."
    )
    print(
        "Session DB hygiene: truncated "
        + ", ".join(_EPHEMERAL_TABLES)
        + " + restarted kamailio "
        + "(voicemail-AVP residual=0 confirmed)"
    )

    yield


@pytest.fixture(autouse=True)
def _mwi_scenario_reset(request):
    """Function-scope: reset kamailio for scenarios that exercise the MWI path.

    Between scenarios, kamailio's pua-module in-memory cache retains SIP-ETags
    for every PUBLISH it has originated. A subsequent pua.publish for the
    same (presentity_uri, event) sends SIP-If-Match referencing a cached
    etag; if the previous scenario's presentity was cleaned up (or even if
    it still exists, once the watcher from the previous pjsua session is
    gone), the second scenario's NOTIFY dispatch can silently drop.

    The session-scope hygiene fixture above handles the *first* scenario
    in a session; this fixture handles every scenario after it that touches
    MWI. It is gated by scenario name — we don't want to pay the ~15 s
    kamailio-restart cost on UC-SIP-01/02, which have no MWI traffic.
    """
    node_name = request.node.name.lower()
    if "ucsip03" not in node_name and "mwi" not in node_name:
        yield
        return

    # Skip the first MWI scenario in the session — the session-scope hygiene
    # already restarted kamailio cleanly. We only need function-scope reset
    # *between* MWI scenarios.
    if not getattr(request.session, "_mwi_scenario_seen", False):
        request.session._mwi_scenario_seen = True
        yield
        return

    _truncate_ephemeral_tables()
    _flush_pua_cache()
    yield


# ---------------------------------------------------------------------------
# AST-based step definition auto-discovery
# ---------------------------------------------------------------------------


def _extract_step_decorators_from_source(module_path: Path):
    """Extract step decorator information from Python source code using AST.

    Returns a list of dicts with: type, name, function_name, uses_parser.
    """
    steps = []
    try:
        with open(module_path, "r", encoding="utf-8") as f:
            tree = ast.parse(f.read(), filename=str(module_path))

        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                for decorator in node.decorator_list:
                    if isinstance(decorator, ast.Call):
                        if isinstance(decorator.func, ast.Name):
                            decorator_name = decorator.func.id
                            if decorator_name in ("given", "when", "then"):
                                if decorator.args and isinstance(
                                    decorator.args[0], ast.Constant
                                ):
                                    step_name = decorator.args[0].value
                                    has_parameters = bool(
                                        re.search(
                                            r"\{[a-zA-Z_][a-zA-Z0-9_]*\}",
                                            step_name,
                                        )
                                    )
                                    steps.append(
                                        {
                                            "type": decorator_name,
                                            "name": step_name,
                                            "function_name": node.name,
                                            "uses_parser": has_parameters,
                                        }
                                    )
                                elif decorator.args and isinstance(
                                    decorator.args[0], ast.Call
                                ):
                                    call_func = decorator.args[0].func
                                    if (
                                        isinstance(call_func, ast.Attribute)
                                        and call_func.attr == "parse"
                                    ):
                                        if decorator.args[0].args and isinstance(
                                            decorator.args[0].args[0], ast.Constant
                                        ):
                                            step_name = decorator.args[0].args[0].value
                                            steps.append(
                                                {
                                                    "type": decorator_name,
                                                    "name": step_name,
                                                    "function_name": node.name,
                                                    "uses_parser": True,
                                                }
                                            )
    except Exception as e:
        print(f"  ✗ Error parsing {module_path}: {e}")
    return steps


def _discover_and_register_step_definitions():
    """Auto-discover all step definitions and re-register them in conftest namespace."""
    step_defs_dir = Path(__file__).parent / "step_defs"
    if not step_defs_dir.exists():
        return

    step_files = [
        f for f in step_defs_dir.glob("*.py") if f.stem not in ("__init__", "helpers")
    ]
    if not step_files:
        return

    decorators = {"given": given, "when": when, "then": then}
    _registered_steps = []
    registered_count = 0

    for step_file in sorted(step_files):
        module_name = step_file.stem
        try:
            module_path = f"step_defs.{module_name}"
            module = importlib.import_module(module_path)

            step_info_list = _extract_step_decorators_from_source(step_file)
            if not step_info_list:
                continue

            conftest_module = sys.modules[__name__]

            for step_info in step_info_list:
                step_type = step_info["type"]
                step_name = step_info["name"]
                func_name = step_info["function_name"]
                uses_parser = step_info.get("uses_parser", False)

                original_func = getattr(module, func_name, None)
                if not (original_func and callable(original_func)):
                    continue

                sig = inspect.signature(original_func)
                params_str = ", ".join(sig.parameters.keys())
                wrapper_name = f"_{module_name}_{func_name}_wrapper"
                escaped_step_name = step_name.replace('"', '\\"')

                call_expr = (
                    f"module.{func_name}({params_str})"
                    if params_str
                    else f"module.{func_name}()"
                )
                delegate = (
                    f"yield from {call_expr}"
                    if inspect.isgeneratorfunction(original_func)
                    else f"return {call_expr}"
                )

                if uses_parser:
                    step_code = f'''
@decorators["{step_type}"](parsers.parse("{escaped_step_name}"))
def {wrapper_name}({params_str}):
    """Re-registered step definition wrapper."""
    {delegate}
'''
                else:
                    step_code = f'''
@decorators["{step_type}"]("{escaped_step_name}")
def {wrapper_name}({params_str}):
    """Re-registered step definition wrapper."""
    {delegate}
'''
                exec_globals = {
                    "decorators": decorators,
                    "module": module,
                    "parsers": parsers,
                    "__name__": __name__,
                }
                exec(step_code, exec_globals, conftest_module.__dict__)  # noqa: S102

                decorated_func = getattr(conftest_module, wrapper_name)
                decorated_func.__module__ = __name__
                _registered_steps.append(decorated_func)
                registered_count += 1

        except Exception as e:
            print(f"  ✗ Error processing {module_name}: {e}")
            import traceback

            traceback.print_exc()

    print(f"conftest.py: Registered {registered_count} step definitions")


# Run auto-discovery when conftest.py is loaded
_discover_and_register_step_definitions()
