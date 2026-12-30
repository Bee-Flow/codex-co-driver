# Codex Co-Driver

**You drive. Co-Driver finds the smartest route.**

[Roadmap](ROADMAP.md) · [Design discussions](https://github.com/Bee-Flow/codex-co-driver/discussions) · [Contribute](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)

A typo in a help message and a race condition in a job queue can both start with “fix this.” Should they use the same model, reasoning effort and number of agents?

Codex Co-Driver is a proposed local-first routing engine for the [OpenAI Codex CLI](https://github.com/openai/codex). The goal is to let you describe the task once, see why a route was chosen and keep control of what runs.

> [!IMPORTANT]
> **Active development · Design stage.** This repository contains documentation and community templates only. All behavior described below is planned. There is no installable package, release or published performance data.

Initiated by [Bee Flow](https://github.com/Bee-Flow) as an independent community project. Codex Co-Driver is neither affiliated with nor maintained or endorsed by OpenAI.

## Why route a task?

A small change can carry substantial risk. A one-line fix to a retry condition might need a reproducible failure, a careful review and a test for duplicate writes. A broad documentation edit might only need a link check. File count alone is a poor guide.

Our design starts with a question **before** choosing a model. *What evidence would convince you the task is done?* That evidence guides the initial route, when to escalate and which outcomes can inform later decisions.

## What would change in your workflow?

| Decision | With a manual Codex CLI workflow | With Co-Driver (planned) |
| --- | --- | --- |
| Starting a task | Choose settings or use your defaults | Infer intent, scope and uncertainty, then suggest a route within your limits |
| Dividing work | Decide when to delegate | Split independent work only when it has a clear boundary |
| Managing context | Select files and summarize prior work | Keep stable instructions together for cache reuse and pass task-specific context separately |
| Handling failure | Inspect the result and retry | Distinguish an unavailable model from a failed check and apply bounded fallback or escalation |
| Evaluating results | Review changes and run checks | Record independent evidence and use verified outcomes to refine local preferences |

This comparison illustrates a workflow. It makes no claim about relative speed, quality or cost.

## Three tasks, three proposed routes

| What you ask in Codex | Initial route | What counts as evidence |
| --- | --- | --- |
| “Correct the spelling of ‘receive’ in the help text.” | One agent, low effort, narrow context | Compare the rendered help output and confirm only the intended text changed |
| “Find out why a timed-out job sometimes runs twice.” | Reproduce first, then increase reasoning effort if the cause is ambiguous | A regression test reproduces the duplicate before the fix and passes afterwards |
| “Rename a client option across two independent SDKs.” | Consider parallel agents with separate write scopes and one integration review | Run both SDK test suites and check the agreed compatibility policy |

**If a check cannot run**, the result should stay unverified. A missing test environment should never count as a successful fix or trigger unlimited retries.

## Proposed architecture

```mermaid
flowchart TD
    A["Task and user constraints"] --> B["Local intent and context analysis"]
    B --> C["Select model, effort and agents"]
    C --> D["Codex CLI execution"]
    D --> E{"Independent verification"}
    E -->|Passed| F["Return result and evidence"]
    F --> G["Local verified outcomes"]
    G -->|Future tasks| C
    E -->|Failed or inconclusive| H{"Allowed retry within budget?"}
    H -->|Yes| C
    H -->|No| I["Stop and report uncertainty"]
```

### Design principles

- **Native CLI integration.** Aim for minimal configuration and respect the user's model choices, approval rules and execution boundaries. The integration interface is still under design.
- **Bounded resource use.** Consider token budgets, estimated cost, context size and cache reuse. Count retries, delegation and verification in the total. Show uncertainty when pricing or usage is unavailable.
- **Independent verification.** Prefer reproducible checks with explicit acceptance criteria. An agent's own confidence is insufficient evidence.
- **Local learning.** Start with explainable rules. Evaluate changes to routing preferences against independently verified outcomes, with controls to inspect, reset or disable learning.
- **Privacy by design.** Keep routing state local by default and avoid retaining raw prompts or source in routing history. Local routing can still involve remote inference through Codex. The design must make that boundary clear.

## Installation plan

There is nothing to install yet. Here is how we expect first-time setup to work.

1. Start with a working Codex CLI installation.
2. Install Co-Driver from a distribution channel documented here once available.
3. Review the detected capabilities and proposed defaults, then opt into routing.
4. Try a small task, inspect the route and override it if needed.

Package names, commands and supported versions are undecided. Wait for installation instructions in this repository before installing anything under this name.

## Roadmap

| Stage | Focus |
| --- | --- |
| **Now** | Define task categories, verification criteria and privacy boundaries |
| Next | Prototype a local route preview and a minimal Codex CLI integration |
| Later | Add bounded execution, orchestration, context management and fallback |
| Evaluation | Compare routes against a baseline before enabling adaptive learning |

See the [full roadmap and acceptance criteria](ROADMAP.md).

## Help shape the first version

**What two tasks look similar but deserve different routes?** [Start a discussion](https://github.com/Bee-Flow/codex-co-driver/discussions) with a synthetic example, a constraint and a check that would tell you whether the result is correct.

For concrete changes, [open an issue](https://github.com/Bee-Flow/codex-co-driver/issues/new/choose) or read the [contribution guide](CONTRIBUTING.md). Please follow our [security policy](SECURITY.md) for sensitive reports.

**Licensing is pending.** No project license has been selected or granted.
