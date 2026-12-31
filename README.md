![Codex Co-Driver — You drive. Co-Driver finds the smartest route.](docs/assets/codex-co-driver.jpg)

# Codex Co-Driver

**See which model takes a task, why it was chosen and how much work the team did.** Co-Driver 8Z.5 adds an automatic route to the [Codex CLI](https://github.com/openai/codex) model picker. Its local planner chooses a lead, sets reasoning effort and decides whether specialists can start useful work in parallel.

**Public research preview · English tasks · Read-only workspace · Linux**

[Try it offline](#try-it-offline) · [Run with Codex](#run-with-codex) · [Model weights](models/README.md) · [Evaluation](docs/evaluations/8z5.md) · [Licensing status](docs/licensing.md)

## Try it offline

Use Git and Python 3.11 or later. These commands work from a checkout without a Codex account, a GPU or a model download.

```sh
git clone https://github.com/Bee-Flow/codex-co-driver.git
cd codex-co-driver
./codex-codriver --demo
./codex-codriver --team-preview
./codex-codriver --dashboard-demo
```

The demo previews four routes. Watch the lead move from **Luna 6 Low** to **Terra 6.1 Medium** to **Sol 6.2 High**, then stay on Sol and lower its effort to **Medium**. The team preview explains each proposed role. The dashboard demo uses example numbers.

Try two requests about the same system. The first asks for a count. The second explicitly assigns independent work.

```sh
./codex-codriver --team-preview "A worker committed event 15 and crashed before ACK. The retry hit a unique key in the same transaction. How many effects committed?"
./codex-codriver --team-preview "Use two agents to review rollback for a distributed event API. Have one inventory the facts and the other propose failure recovery tests."
```

## Run with Codex

The native interface needs an installed Codex CLI, access to the selected models and Python's `websockets` package. The compatibility target for this preview is `codex-cli 0.181.0-alpha.34`. Other builds can change the app-server protocol or model catalog. Use an isolated environment for the transport dependency.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install websockets==15.0.1
.venv/bin/python -IB cli/codex-codriver-8z5.py --doctor
.venv/bin/python -IB cli/codex-codriver-8z5.py --check-native
.venv/bin/python -IB cli/codex-codriver-8z5.py --details
```

Choose **co-driver auto** under `/model` in the launched session. The last command opens the interface. Sending a task can contact your configured Codex service and consume quota. The launcher asks for standard speed, read-only work and session-specific tooling. It runs its own specialist threads. The ordinary `codex` executable stays in place.

Prefer a standalone terminal? Run `./codex-codriver --compact --details` with Codex on your path. See the [CLI guide](docs/cli.md) for limits, diagnostics, optional installation and rollback.

| To control the team | Use |
| --- | --- |
| Keep work with the lead | `--solo` |
| Delegate only on request | `--explicit-only` |
| Cap parallel specialists and extra turns separately | `--agents 2 --max-extra 2` |
| Ask for a fresh review after synthesis | `--review always` within the available budget |
| Compare against fresh specialist threads | `--no-reuse` |
| Watch usage in a second terminal | `./codex-codriver --monitor` |

A reused thread and a cached input token measure different things. The monitor reports observed usage. A high cache percentage alone cannot establish savings.

## When should the lead work alone?

On 96 synthetic English conversations, **8Z.5 matched the labeled starting team size 78 times**, up from 48 for 8Z.4.

| Offline planning result | 8Z.4 | 8Z.5 |
| --- | ---: | ---: |
| Appropriate starting team | 48/96 | 78/96 |
| Appropriate when help was required | 4/50 | 36/50 |
| Unnecessary delegation on solo tasks | 2/46 | 4/46 |
| Total initial specialist assignments | 10 | 56 |

The two planners chose identical lead settings on all 96 final turns. More specialist assignments could increase spend. The [study](docs/evaluations/8z5.md) evaluates team size only. Use the [paired evaluator](evaluation/README.md) with your own cases and the [benchmark protocol](BENCHMARKS.md) to investigate answer quality, costs and latency.

## Code and models

| Start here | What you will find |
| --- | --- |
| [8Z.5 launcher](cli/codex-codriver-8z5.py) · [provenance](cli/NOTICE.md) | The runnable planner, Codex integration, specialist orchestration, terminal and accounting. Earlier launchers are [archived](cli/archive/README.md). |
| [8S–8Y model guide](models/README.md) · [manifest](models/manifest.json) | Fitted heads, adapters, switching policies and three split checkpoints. [Score a checkpoint](research/score_checkpoint.py) separately with a pinned external encoder. |
| [Earlier models](research/early/README.md) · [routing history](research/history/README.md) | Offline classifier example, tuned encoder changes, research snapshots, training code and compatibility harnesses. Some experiments require additional inputs. |
| [Offline tests](tests/test_cli.py) · [evaluation](evaluation/README.md) | Exercise the packaged CLI and compare planners on fresh, locally supplied conversations. |

The default launcher uses local rules and stored classifications for synthetic examples. The research checkpoints are **separate experiments**. Cloning the repository does not activate them in the router. Luna, Terra and Sol run through Codex. Their weights, third-party base checkpoints, private corpora, account configuration and session logs are outside this repository.

## Verify the checkout

```sh
./codex-codriver --check-routing
python3 -IB tools/models.py verify
python3 -B -m unittest discover -s tests -v
```

To assemble the three split 8S and 8T checkpoints locally, run `python3 -IB tools/models.py restore`. The command checks all parts against the original SHA-256 digests and leaves existing files intact.

## Project and licensing

This is an experimental source and model preview. **No project license has been adopted.** The [source-available plan](docs/licensing.md) describes proposed terms for personal and internal business use. See [third-party notices](THIRD_PARTY_NOTICES.md) and [contact Bee Flow](https://beeflow.nl/contact) about distribution or hosting.

Help define [what counts as verified](https://github.com/Bee-Flow/codex-co-driver/issues/1) or [a fair comparison with plain Codex](https://github.com/Bee-Flow/codex-co-driver/issues/2). Please use fictional examples and keep private code, conversations and logs out of public submissions.

[Design scenarios](docs/design.md) · [Roadmap](ROADMAP.md) · [Open questions](DISCUSSIONS.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md)

An independent community project by [Bee Flow](https://github.com/Bee-Flow). OpenAI does not maintain or endorse this project.
