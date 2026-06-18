# Contributing to Vitro BDD

Thanks for your interest in contributing. This repository hosts end-to-end
test-automation examples built on Vitro, `testprotocols`, and `pytest-vitro`.
We ask every contributor to sign off on the Developer Certificate of Origin
(DCO) for the work they submit.

## Developer Certificate of Origin (DCO)

To keep the project legally safe and permanently open source, we use the
[Developer Certificate of Origin](https://developercertificate.org/) (DCO) —
the same lightweight process used by the Linux kernel, Git, and Docker. There
is no separate agreement to sign and nothing to email.

The DCO is a statement that you wrote the contribution (or otherwise have the
right to submit it) and that you agree to license it under the project's
inbound license, **Apache-2.0**. Inbound equals outbound: your contributions
are offered under the same terms as the project itself, which keeps the code
open source and the provenance clear. You retain copyright in your work.

### How to sign your work

Add a `Signed-off-by` line to each commit message, using your real name and an
email you can be reached at:

```text
This is my commit message

Signed-off-by: Jane Doe <jane.doe@example.com>
```

Git can add this for you — just pass the `-s` / `--signoff` flag when you
commit:

```bash
git commit -s -m "Your message"
```

By adding the sign-off you certify the statements in the DCO. **Every commit in
a pull request must be signed off.** If you forget, amend the most recent
commit with `git commit --amend -s`, or sign off a whole branch against `main`
with `git rebase --signoff main`.

A DCO check runs on every pull request and will flag any commit missing a valid
`Signed-off-by` line, with instructions on how to fix it.

## Working on the examples

Each example under `examples/` is fully autonomous: it ships its own
docker-compose stack, configuration, plugin code, BDD scenarios, and its own
README with the exact bring-up sequence (CA generation, compose bring-up,
install commands, pytest / robot invocation). There is no repository-wide build
step — work within the example you are changing and follow its README.

A typical loop inside an example:

```bash
uv venv --python 3.12 --seed .venv-3.12   # see the example README for specifics
source .venv-3.12/bin/activate
uv pip install vitro pytest-vitro          # plus testprotocols/testoperations
uv pip install -e vitro_plugins/<plugin>/  # the example's plugin
uv run pytest                              # run the example's suite
uv run ruff check . && uv run ruff format . && uv run mypy .
```

Please make sure tests, linting, and type checks pass before opening a pull
request, and add tests for new behavior.

## Conventions

New and changed examples should follow the project's
[Standards and Conventions](README.md#standards-and-conventions): use cases in
the documented template, use-case / scenario / implementation kept in sync,
test logic in `testprotocols` (protocols + operations) rather than
framework-specific or per-plugin code, type hints against the capability and
device protocols, assertion-free operations, and self-registering teardown.
