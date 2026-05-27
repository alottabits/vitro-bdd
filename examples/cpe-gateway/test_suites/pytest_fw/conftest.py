"""pytest-bdd conftest.py for the cpe-gateway example.

Re-exports the pytest-vitro fixtures (vt_context, device_manager,
vitro_config) so pytest discovers them across the suite, then runs the
AST-based step-def auto-discovery block copied verbatim from
examples/sip-telephony/test_suites/pytest_fw/conftest.py. Keep both
copies in sync if the discovery logic ever changes.

No session-scope DB-hygiene fixtures here — the cpe-gateway scenarios
drive a single stateful actor (the RPi CPE) and rely on UC-CPE-FW-01's
factory-default Background step to flush any operator-added firewall
rules between scenarios. If reboot-induced cross-scenario state ever
becomes an issue (UC-CPE-FW-05 reboots the CPE), port a session-scope
cleanup fixture from sip-telephony.
"""

import ast
import importlib
import inspect
import logging
import os
import re
import sys
import time
from pathlib import Path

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
