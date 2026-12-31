![Codex Co-Driver — You drive. Co-Driver finds the smartest route.](docs/assets/codex-co-driver.jpg)

**Codex Co-Driver is a local-first routing experiment for the [Codex CLI](https://github.com/openai/codex).** Describe a task once. The goal is to recommend a model, reasoning effort and team, then show what actually ran and what evidence supports the result.

> [!NOTE]
> **Private prototype · Source-available release planned**
>
> This repository contains design documents, examples and contribution templates. The router source and installable CLI are not yet public.

[Try the routing challenge](#try-the-routing-challenge) · [Project status](#project-status) · [Benchmarks](BENCHMARKS.md) · [Licensing](docs/licensing.md) · [Get involved](#get-involved)

## When should the lead work alone?

In a [private prototype study](docs/evaluations/8z5.md), 8Z.5 picked an appropriate starting team in **78 of 96** synthetic conversations, up from **48 of 96** with 8Z.4. It recognized more requests for parallel work. It also proposed unnecessary help in 4 of 46 solo cases, up from 2.

The study scored plans only. A live comparison still needs to measure answer quality and resource use.

## Try the routing challenge

**Which of these tasks should produce a code change?** Assume the project allows edits unless the user says otherwise.

1. “Build a read-only preview for closed tickets.”
2. “Review the preview for closed tickets. Keep the workspace read-only.”

<details>
<summary><strong>Compare your answer with the proposed routes</strong></summary>

### 1. Build the preview

“Read-only” describes the feature. Start with one coding agent and a focused change. Check that a closed ticket opens in the preview, that the preview cannot change it and that editing an open ticket still works.

### 2. Review the preview

“Read-only” describes the agent’s permissions. Inspect the existing behavior and report findings with supporting evidence. Leave the workspace unchanged. If a check would write files, explain what remains unverified.

Both examples are fictional. You can [propose another pair](https://github.com/Bee-Flow/codex-co-driver/issues/new/choose).

</details>

## Same bug, different assignment

Imagine a job sometimes runs twice after a timeout. These two requests call for different plans.

| Decision | “Find out why it runs twice.” | “Fix it and add a regression test.” |
| --- | --- | --- |
| **First step** | Trace the retry path without editing files. | Reproduce the duplicate in an isolated test. |
| **Model and effort** | Start with moderate effort. Escalate if the evidence supports competing causes. | Choose a model suited to concurrency, subject to the user’s selection. |
| **Team** | One investigator. | One implementer. Add a reviewer if the change affects shared retry logic. |
| **Evidence** | Show how one request leads to two executions. Identify any uncertainty. | Show the test failing before the fix and passing afterward. Check that legitimate retries still work. |

<details>
<summary><strong>Can a reviewer approve the work while the result is still unverified?</strong></summary>

Yes. Suppose you ask for a chess game that supports both mouse and touch input. The original plan assigns one developer. A reviewer joins later to inspect the move logic.

| Signal | What the activity view should say |
| --- | --- |
| Plan | One developer. |
| Observed work | One developer and one reviewer. Show why the reviewer joined. |
| Review | Move logic approved for the current revision. |
| Checks | Mouse input passed. Touch input has no recorded check. |
| Result | **Unverified.** Run the missing touch check on the same revision. |

If a separate browser test already demonstrates touch input on that revision, it can supply the missing evidence. The absence of an automatically matched test suite alone cannot settle the result.

</details>

## Proposed architecture

```mermaid
flowchart TD
    A["Task, permissions and user choices"] --> B["Define the goal and required checks"]
    B --> C["Suggest a model, effort and team"]
    C --> D["Run within the agreed limits"]
    D --> E{"Independent checks on the final revision"}
    E -->|Passed| F["Report the verified result"]
    E -->|Failed| G{"Retry allowed and within budget?"}
    G -->|Yes| C
    G -->|No| H["Report the failure"]
    E -->|Missing evidence| I["Explain what remains unverified"]
    F --> J["Evaluate local preferences offline"]
    J -. Future tasks .-> C
```

- **User control.** Respect explicit model choices, approval requirements, file boundaries and delegation limits. Ask for clarification if the allowed action is unclear.
- **Privacy.** Keep routing history local by default. Avoid storing raw prompts or source code. Codex may still use a remote model.
- **Learning.** Test proposed rule changes on separate tasks before adopting them. Make local preferences easy to inspect, disable and reset.

## Project status

| Area | Status |
| --- | --- |
| Design, scenarios and contribution templates | Available here |
| Routing and verification prototype | Private testing |
| Integration with the standard Codex CLI | Private compatibility tests. Full terminal validation remains open. |
| Initial team size | [8Z.5 offline evaluation](docs/evaluations/8z5.md) on synthetic conversations |
| Cost, cache reuse and quality comparison | [Protocol proposed](BENCHMARKS.md). No live comparison yet. |
| Adaptive routing | Proposed. Requires independent evaluation. |

## Source-available licensing

We plan to publish the router source for **free personal and internal business use**, including private modifications. An agency could use Co-Driver to build and sell a client’s app. If it ships Co-Driver inside the app or sells access to the router, it would need a separate commercial agreement.

See the [licensing plan and examples](docs/licensing.md) or [contact Bee Flow](https://beeflow.nl/contact) about distribution or hosting. No project license has been adopted yet.

## Get involved

**If you pick a model for one turn, when should automatic routing resume?** Join the [model selection discussion](https://github.com/Bee-Flow/codex-co-driver/discussions/3), or weigh in on [independent verification](https://github.com/Bee-Flow/codex-co-driver/discussions/4) and [quality per token](https://github.com/Bee-Flow/codex-co-driver/discussions/5).

Help define [what counts as verified](https://github.com/Bee-Flow/codex-co-driver/issues/1) or [a fair comparison with plain Codex](https://github.com/Bee-Flow/codex-co-driver/issues/2). Please use fictional examples and keep private code, conversations and logs out of public submissions.

[Roadmap](ROADMAP.md) · [Open questions](DISCUSSIONS.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md)

An independent community project by [Bee Flow](https://github.com/Bee-Flow). OpenAI does not maintain or endorse this project.
