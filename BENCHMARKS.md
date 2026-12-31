# Does routing improve verified outcomes?

[Project overview](README.md) · [Help design the pilot](https://github.com/Bee-Flow/codex-co-driver/issues/2)

**Proposed live comparison.** The main question is whether routing improves verified completion at a given budget, or lowers cost while preserving quality.

## What we have measured

The [8Z.5 offline study](docs/evaluations/8z5.md) compares starting team sizes across the 8Z.4 and 8Z.5 Co-Driver planners. It found more correct plans and more unnecessary delegation. A comparison with plain Codex is still pending.

## Set up a fair comparison

1. **Freeze the task set.** Include read-only investigations, fixes, new features, reviews and multi-file changes across languages. Record the expected outcome, permitted actions and required evidence for each task. Keep examples used for tuning separate from the held-out evaluation.
2. **Freeze the baseline.** Record the Codex CLI version, fixed model, reasoning effort, tools, permissions and limits. Record the router version and eligible models. Choose budgets, retry caps, repetitions and an acceptable quality margin before looking at results.
3. **Run matched pairs.** Give plain Codex and Co-Driver the same request, clean starting revision, environment, checks and budget. Randomize which runs first within each language and task type. Isolate workspaces and routing history. Record actual model and helper activity separately from the plan.
4. **Control cache conditions.** Report cold and warm runs separately. Use the same warm-up procedure on both sides, account for its cost and keep one run from priming the other. Label the condition unknown if isolation cannot be confirmed.
5. **Isolate the source of a change.** Repeat with delegation disabled to measure the contribution of helpers. Compare fixed rules with a frozen set of learned preferences on fresh tasks. Keep learning off during evaluation.

## Decide what passed

An evaluator independent of the implementing agent checks the final revision against the original request, allowed scope and required evidence. Hide which route produced the result where possible. For subjective work, use a predefined rubric and record disagreements.

Only mark a task **verified** when all required checks pass on the relevant revision and the work stays within scope. A read-only investigation requires evidence for the explanation and a check for unwanted edits. A review of an earlier revision cannot approve later changes.

Report failed, partial, blocked, cancelled and unverified outcomes separately. Define a single terminal outcome per run before testing. Keep every assigned task in the denominator, including timeouts and tasks that never started.

## Report both quality and resource use

| Measure | Definition |
| --- | --- |
| Verified completion | Verified tasks / all assigned tasks |
| First-pass success | Tasks verified on the first attempt / all assigned tasks |
| Unwanted writes | Read-only tasks with unauthorized writes / assigned read-only tasks |
| Routing accuracy | Agreement with independently labeled goals, permissions and required checks, reported separately |
| Unnecessary delegation | Solo tasks where the planner proposed at least one initial specialist / all tasks labeled for a solo start |
| Uncached input per verified task | All input tokens minus cached input tokens, summed across all attempts and divided by verified tasks |
| Tokens per verified task | Total input and output tokens across all attempts / verified tasks |
| Cache share | Cached input tokens / all input tokens |
| Estimated cost per verified task | Total estimated cost across all attempts / verified tasks |
| Latency | Median and 95th percentile from submission to terminal status |

Include routing, delegation, retries, reviews and verification. Count cached input once. If total input includes cached tokens, subtract cached input before applying the uncached rate. Record the price source, currency, model and date. Label calculated costs as estimates and keep subscription usage separate.

Mark missing measurements and ratios with a zero denominator as **unknown**. Report coverage for each metric. If the baseline has incomplete usage data, withhold any savings percentage.

## Before publishing a claim

Publish sample sizes, paired differences, uncertainty intervals, failure categories and reproducible checks. Show the budget and results by task type and cache condition. Keep raw prompts, source code and private traces out of public reports.

A lower token count alone cannot establish a quality improvement. Report any loss of verified completion or increase in unauthorized writes alongside efficiency figures.
