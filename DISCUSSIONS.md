# Open design questions

[Project overview](README.md) · [Join the conversation on GitHub](https://github.com/Bee-Flow/codex-co-driver/discussions)

These questions are open. Share a fictional example, the decision you would prefer and an observation that would change your mind.

## Should model selection be dynamic on every Codex turn?

[Join discussion #3](https://github.com/Bee-Flow/codex-co-driver/discussions/3)

Imagine you pick a model for a difficult debugging task. Your next message is “Now update the changelog.” Should the router keep your choice, return to automatic selection or ask first?

One option is to respect the scope of an explicit choice. A one-turn choice expires after that turn. A session choice stays in place until you change it.

What default would you want when the scope is unclear? How should the CLI make that choice visible without interrupting every task?

## How should coding agents independently verify their own results?

[Join discussion #4](https://github.com/Bee-Flow/codex-co-driver/discussions/4)

A reviewer approves a chess game’s move logic. Desktop checks pass. The user also asked for touch controls, and no mobile test suite is mapped to the project.

One approach is to keep the review and the execution result visible separately. A reproducible browser check on the final revision could verify touch input. Without that evidence, the touch requirement remains open.

What evidence would you accept in a project with no test suite? Which checks should require a separate evaluator?

[Help define the verification rules](https://github.com/Bee-Flow/codex-co-driver/issues/1)

## When does multi-agent orchestration actually improve quality per token?

[Join discussion #5](https://github.com/Bee-Flow/codex-co-driver/discussions/5)

Suppose a change spans two independent SDKs. One agent could update both in sequence. Two agents could work in parallel, with a final compatibility check.

One approach is to compare verified completion, total tokens and elapsed time on the same starting revision. That includes shared context, retries, review and integration work. Cold and warm cache runs should be reported separately.

Which tasks would you split, and when would you keep a single agent? What result would convince you the extra coordination paid off?

[Help design the benchmark](https://github.com/Bee-Flow/codex-co-driver/issues/2)

Please keep real prompts, customer details, private code and traces out of public posts. See the [contribution guide](CONTRIBUTING.md) for other ways to help.
