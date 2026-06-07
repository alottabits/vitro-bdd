# This directory is DOCUMENTATION, not part of any test suite.
#
# The example mirrors real test-suite layout (see ../../python-protocols.md §3),
# so it contains a file named `test_device.py`. Without this guard, a repo-root
# `pytest` run would try to import that file during collection and fail on its
# package-relative imports. These directives tell pytest to ignore everything in
# this directory so the demo can never interfere with the real runner.
#
# (vitro-bdd has no repo-root pytest config; each example runs its own suite from
# examples/<name>/test_suites/pytest_fw/, which never recurses here — this is
# belt-and-suspenders.)
collect_ignore = ["acs_demo"]
collect_ignore_glob = ["*"]
