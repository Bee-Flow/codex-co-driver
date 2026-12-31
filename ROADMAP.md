# Roadmap

[Project overview](README.md) · [Discuss a design choice](https://github.com/Bee-Flow/codex-co-driver/discussions)

The [8Z.5 research preview](docs/cli.md) provides a read-only CLI, a local route preview, specialist scheduling and usage reporting. [Model experiments](models/README.md) run separately. The next milestone is a matched live evaluation with independent quality checks.

## Open work

- [ ] [Define when a completed task can be marked verified](https://github.com/Bee-Flow/codex-co-driver/issues/1). A second reader should be able to classify missing evidence, stale reviews and a fully checked revision consistently.
- [ ] [Design the first matched CLI benchmark](https://github.com/Bee-Flow/codex-co-driver/issues/2). Specify task pairs, budgets, cache conditions and a blank reporting table using the [benchmark protocol](BENCHMARKS.md).

## What the offline evaluation taught us

The [8Z.5 offline evaluation](docs/evaluations/8z5.md) found two recurring mistakes. The planner can mistake parallel execution inside an application for a request to involve multiple assistants. It can also schedule a reviewer before there is a draft to check.

For the next evaluation, keep separate counts for unnecessary starts and missed assignments. Include a task where the lead and a specialist own different results. Check the actual order of work whenever a reviewer needs a finished draft.

## 1. Define the routing contract · Current

- Describe the goal, uncertainty, risk, available checks and user constraints. Include a pair of tasks where the same phrase changes meaning.
- Distinguish hard limits from preferences. Define what happens when no eligible model remains.
- Map what stays local, what can reach a model provider and what should never be persisted.

**Review criterion** — A contributor can take a synthetic task and explain the proposed route, its boundaries and a way to verify the result.

## 2. Preview a route locally

- Expand the compatibility matrix beyond the current Codex alpha and test graceful fallback when the native picker is unavailable.
- Propose a model, reasoning effort and context selection with a concise rationale.
- Let users override the proposal or opt out without changing their existing defaults.

**Review criterion** — A preview explains its assumptions without executing the task. Missing capabilities produce actionable feedback.

## 3. Execute within limits

- Compare solo execution with parallel delegation. Define ownership of files and integration checks before enabling edits.
- Show the proposed and observed model, effort and team separately. Mark unavailable observations as unknown. Record the reason when a reviewer joins later.
- Track context, token use, cache reuse and cost estimates across all attempts.
- Separate model availability fallback from escalation after a failed check. Stop on denied permissions, exhausted budgets or unresolved conflicts.

**Review criterion** — Synthetic failure scenarios demonstrate bounded retries, preserved approval boundaries and an explicit unverified state.

## 4. Evaluate and learn

- Compare manual defaults and proposed routes on the same tasks, revisions, checks and budgets.
- Separate cold and warm cache runs. Account for latency, tokens, estimated cost, failed attempts and independently verified completion.
- Keep evaluation tasks separate from learning data. Test local adaptation against fixed rules with rollback and reset controls.

**Review criterion** — A reviewer can reproduce the comparison, inspect failures and identify uncertainty. Any public performance statement must be supported by evidence.

Explore the [open questions](DISCUSSIONS.md) or use the [contribution guide](CONTRIBUTING.md) to propose a change.
