# ADR-0004: Markdown system use cases as the requirements source of truth

| Field | Value |
| --- | --- |
| Status | Accepted |
| Date | 2026-05-21 |
| Deciders | rjvisser |
| Related | [architecture-overview.md](../architecture/architecture-overview.md) §1, §4; boardfarm-bdd UC template |

## Context

Each example in vitro-bdd needs a single, authoritative description of what the system under test should do — the requirements the BDD scenarios are written *against*. Three audiences consume those requirements:

1. **Domain experts and product owners** write and review them.
2. **Test developers** translate them into Gherkin (`.feature`) or Robot test cases and the step / keyword definitions that automate them.
3. **AI agents** (with humans-in-the-loop) accelerate both the spec-side (CMD → TAB) and synthesis-side (CAPS) work, using the requirements as the source for scenario generation.

A practical requirements home has to satisfy all three: PR-reviewable for humans, parseable for agents, and versioned alongside the scenarios that cover it.

## Decision

Capture system-level requirements as **Markdown use cases**, one file per use case, under each example's `test_suites/system_use_cases/` directory. The template follows Alistair Cockburn's *Writing Effective Use Cases* (goal, primary actor, preconditions, main scenario, extensions, success / minimal guarantees), adapted by the boardfarm-bdd project for the gateway / CPE testing context.

Reviews go through the same pull-request workflow as the code that covers them. A UC and the `.feature` files (or `.robot` test cases) that exercise it land in the same branch, the same PR, and the same release.

## Consequences

### Positive

- **One workflow for everything.** Specs, tests, plugin code, and configuration all live in Git; review, blame, and history work the same way for all of them.
- **No tool context-switching for engineers.** UCs are read, edited, and reviewed in the same IDE engineers already use for code. Moving from spec to test to implementation is one editor, one Git client, one PR — no round-trip through a separate requirements tool.
- **Collaborative progressive refinement.** Engineering and product owners can iterate on a UC mid-implementation through the same PR workflow that updates the code. Insights surfaced during development land back in the spec without leaving the repo.
- **Accessible to mixed audiences.** A well-written Cockburn-style UC reads naturally for product owners and support engineers while staying precise enough for test developers to derive scenarios. Markdown renders in any browser or the Git host's UI — non-technical readers need no specialised tooling.
- **AI-friendly source.** A Markdown UC with predictable headings is a clean prompt for an LLM tasked with generating a `.feature` skeleton or auditing scenario coverage.
- **No tooling lock-in.** Reading and editing UCs needs a Markdown viewer; nothing project-specific. Any editor, any LLM, any review tool that handles Markdown works out of the box.
- **Traceability is buildable in-tree.** Because UCs and the scenarios that cover them live in the same repo, traceability tooling (grep, LLM-based coverage audits, link checkers in CI) is straightforward to bolt on. The data is right there — the only missing piece is the convention, not the source.
- **Versioning is automatic.** A UC is pinned to the commit; the scenarios that cover it are pinned to the same commit. There is no drift between "the spec we tested against" and "the spec we wrote up".

### Negative

- **No tool-enforced traceability matrix.** Nothing automatically warns when a UC ships without a covering scenario, or when a UC is edited but the scenarios are not updated. This depends on review discipline.
- **Writing good UCs is a craft.** A Markdown template doesn't enforce well-scoped goals or measurable extensions; that quality bar is taught and reviewed, not lint-checked.

### Neutral

- The UC template is shared across examples by convention, not by an enforcing schema. Examples can locally extend the template (extra sections, extra metadata) without breaking anything; consumers just see Markdown.

## Options Considered

| Option | Pros | Cons |
| --- | --- | --- |
| Jira / Confluence / dedicated requirements tool | Built-in traceability, custom workflows, role-aware access | Workflow friction; requirements live outside Git; no atomic PR for spec + tests; LLM access needs API plumbing |
| arc42-style requirements doc per example | Comprehensive structure; good for systems with deep architectural scoping | Too heavy for per-example use; mixes architecture and requirements concerns |
| In-line requirements in `.feature` file comments | Co-located with scenarios | Loses the role-of-actor / goal structure; Gherkin comments are not first-class artefacts |
| **Markdown use cases following the Cockburn / boardfarm-bdd template (chosen)** | Git-native review; LLM-friendly; co-located with scenarios; no tooling lock-in | Traceability depends on review discipline; quality depends on writing craft |
