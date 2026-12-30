# Roadmap

[Project overview](README.md) · [Discuss a design choice](https://github.com/Bee-Flow/codex-co-driver/discussions)

Active development is at the design stage. These milestones describe proposed work and review criteria. Sequence and scope may change as we learn.

## 1. Define the routing contract · Current

- Describe intent, uncertainty, change risk, available checks and user constraints.
- Distinguish hard limits from preferences. Define what happens when no eligible model remains.
- Map what stays local, what can reach a model provider and what should never be persisted.

**Review criterion** — A contributor can take a synthetic task and explain the proposed route, its boundaries and a way to verify the result.

## 2. Preview a route locally

- Investigate supported Codex CLI integration points and version compatibility.
- Propose a model, reasoning effort and context selection with a concise rationale.
- Let users override the proposal or opt out without changing their existing defaults.

**Review criterion** — A preview explains its assumptions without executing the task. Missing capabilities produce actionable feedback.

## 3. Execute within limits

- Introduce single-agent execution before parallel delegation. Define ownership of files and integration checks.
- Track context, token use, cache reuse and cost estimates across all attempts.
- Separate model availability fallback from escalation after a failed check. Stop on denied permissions, exhausted budgets or unresolved conflicts.

**Review criterion** — Synthetic failure scenarios demonstrate bounded retries, preserved approval boundaries and an explicit unverified state.

## 4. Evaluate and learn

- Compare manual defaults and proposed routes on the same tasks, revisions, checks and budgets.
- Separate cold and warm cache runs. Account for latency, tokens, estimated cost, failed attempts and independently verified completion.
- Keep evaluation tasks separate from learning data. Test local adaptation against fixed rules with rollback and reset controls.

**Review criterion** — A reviewer can reproduce the comparison, inspect failures and identify uncertainty. Any public performance statement must be supported by evidence.

Return to the [contribution guide](CONTRIBUTING.md) to propose a change.
