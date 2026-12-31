<img align="right" src="docs/assets/logo.png" width="72" alt="">

# Codex Co-Driver

**Let Codex switch models as the task changes, and see why.**

> [!WARNING]
> **Experimental · 8Z.5 is not ready for production.** Co-Driver can pick the wrong model, call unnecessary agents or miss a required check. Extra agents use Codex quota. Token savings have not been established. [Try it offline](#try-it-offline) with fictional tasks first.

Launch [Codex CLI](https://github.com/openai/codex) through Co-Driver and select **Co-Driver** in the model picker. A quick question can go to one model. A design review can go to a team. For each message, you see who takes the lead, the requested reasoning level and when they ask for help.

**Linux** · English prompts · Read-only workspace

[Try it offline](#try-it-offline) · [Read the dashboard](#read-the-dashboard) · [Run with Codex](#run-with-codex) · [Results](#how-often-did-it-pick-the-right-team) · [Code and models](#code-and-models)

## One order, two receipts

These two terminal previews use the same customer story. They show the plan **without calling a model**.

### 1. Answer a customer’s question

> A customer received two receipts for one order. Does that prove they paid twice? Answer in one sentence.

![Co-Driver selects Luna 6 Low for a short reply and proposes no helpers.](docs/assets/8z5-solo.png)

**Luna answers alone.** “Low” tells the model to spend less effort reasoning through this short question. “Lead” means it is responsible for the final answer.

### 2. Prevent the problem and test the fix

> A customer received two receipts for one order. Design a database contract to prevent double charges. Separately, write a test plan for failed payments.

![Co-Driver selects Sol 6.2 High to lead, a Data specialist to check competing writes and a Validation specialist to design tests. It schedules a separate review.](docs/assets/8z5-team.png)

**Co-Driver proposes two specialists without being asked to use agents.** Data checks what happens if two payment requests arrive at once. Validation designs tests. Sol combines their work, then a reviewer checks the answer in a fresh conversation.

## Try it offline

On Linux with Git and Python 3.11+, paste these commands into a terminal. After cloning, the previews run locally without a Codex account, GPU or separate model download.

```sh
git clone https://github.com/Bee-Flow/codex-co-driver.git
cd codex-co-driver
./codex-codriver --demo
```

Watch the last two turns. A one-sentence summary still needs context, so Co-Driver picks Luna with Medium effort. For “Give me the filename only,” it keeps Luna and drops to Low.

<details>
<summary>See all six choices in the terminal</summary>

![Six offline turns move from Luna Low to Terra Medium, Sol High, Sol Medium, Luna Medium and finally Luna Low. Each choice includes a reason.](docs/assets/8z5-routes.png)

</details>

<details>
<summary>Reproduce the receipt previews or try your own wording</summary>

```sh
./codex-codriver --team-preview "A customer received two receipts for one order. Does that prove they paid twice? Answer in one sentence."
./codex-codriver --team-preview "A customer received two receipts for one order. Design a database contract to prevent double charges. Separately, write a test plan for failed payments."
```

</details>

**A limitation you can test.** Replace “database contract” with “database rule” in the second receipt example. In 8Z.5 the lead then starts alone. The local rules can miss the same intent expressed in different words.

## Read the dashboard

Run `./codex-codriver --dashboard-demo` for this separate example. It uses **sample data** to show what a follow-up and review look like.

![Sample dashboard with five agent turns. Data returns for a follow-up, the reviewer starts fresh and 75,840 of 106,200 input tokens are cached.](docs/assets/8z5-dashboard.png)

| Question | Where to look |
| --- | --- |
| Did the lead ask the same specialist again? | Follow the **Data** rows. The thread changes from `new` to `reused`, so the specialist keeps its earlier conversation. |
| Did the reviewer get a separate conversation? | **Reviewer** shows `fresh`. It checks the combined answer in a new thread. |
| How much input came from cache? | **75,840 of 106,200 input tokens** were cached, or **71.4%**. The **FRESH** column counts the remaining 30,360. Output adds 2,299 tokens. |

Tokens are pieces of text. Even the new reviewer thread got some input from cache. **A 71.4% cache hit rate does not mean a 71.4% saving.** Compare total usage and answer quality on the same tasks with and without delegation.

## Run with Codex

Sign in to the Codex CLI with access to Luna, Terra and Sol. This preview targets `codex-cli 0.181.0-alpha.34`. Other builds may change the model list or the connection to Codex.

**1. Check compatibility.** Run these commands in the repository. Neither check sends a task to a model.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install websockets==15.0.1
.venv/bin/python -IB cli/codex-codriver-8z5.py --doctor
.venv/bin/python -IB cli/codex-codriver-8z5.py --check-native
```

**2. Open Codex with Co-Driver.** This leaves the original `codex` executable in place.

```sh
.venv/bin/python -IB cli/codex-codriver-8z5.py --details
```

Open `/model` and select **Co-Driver** in **auto** mode. Try the first receipt question to see the model, effort and reason alongside the answer.

> **Live tasks use Codex quota.** Read-only mode restricts workspace edits. Prompts and files Codex reads can still reach the model. Start with fictional data.

**3. Watch the team.** From a second terminal in the checkout, run `./codex-codriver --monitor` for live updates or `./codex-codriver --report` for one snapshot.

<details>
<summary>Control delegation, thread reuse and extra turns</summary>

Append these options to the launch command. By default, up to two helpers can work in parallel and each request gets four extra turns. Follow-ups, retries and reviews count toward that limit.

| Goal | Option |
| --- | --- |
| Keep the lead working alone | `--solo` |
| Only delegate when explicitly asked | `--explicit-only` |
| Allow one helper at a time and two extra turns in total | `--agents 1 --max-extra 2` |
| Request an independent check within the remaining budget | `--review always` |
| Give each specialist request a new thread | `--no-reuse` |

A specialist can resume a compatible thread for the same task, directory, role, model and effort. Threads expire after five idle minutes or four specialist turns. A tight budget can leave a review outstanding.

Prefer a standalone terminal? Try `./codex-codriver --compact --details` and enter `/routes`. The [CLI guide](docs/cli.md) covers installation, controls, troubleshooting and rollback.

</details>

## How often did it pick the right team?

In an [offline study](docs/evaluations/8z5.md) of 96 synthetic English conversations, **8Z.5 matched the expected starting team size in 81.3% of cases**, up from 50.0%. It also asked for help more often on tasks the lead could handle alone.

| Planning decision | 8Z.4 | 8Z.5 |
| --- | ---: | ---: |
| Correct starting team size overall | 48/96 | **78/96** |
| Correct size when help was needed | 4/50 | **36/50** |
| Unnecessary delegation | 2/46 | 4/46 |
| Total specialist assignments proposed at the start | 10 | 56 |

Both versions chose identical lead models and effort levels on all 96 final turns. No specialists ran in this study. Answer quality, latency and cost still need a [matched live comparison](BENCHMARKS.md).

## Code and models

| Start here | What you can inspect |
| --- | --- |
| [Launcher](cli/codex-codriver-8z5.py) · [Provenance](cli/NOTICE.md) · [Earlier builds](cli/archive/README.md) | Local routing rules, Codex integration, specialist threads and token accounting. Codex thread settings show the requested route. Provider execution and billing require separate evidence. |
| [Tests](tests/test_cli.py) · [Paired evaluator](evaluation/README.md) | Check the CLI and compare planners on your own conversations. |
| [Model weights](models/README.md) · [Manifest](models/manifest.json) · [Checkpoint scorer](research/score_checkpoint.py) | Fitted classifiers, adapters and switching policies from phases 8S–8Y. Scoring uses a separate encoder. |
| [Earlier models](research/early/README.md) · [Research history](research/history/README.md) | Training code, experiment snapshots and compatibility tests. Some need additional inputs. |

The default launcher uses local rules and stored classifications for synthetic examples. The research checkpoints run separately. Luna, Terra and Sol are accessed through Codex. The repository excludes their weights, third-party base models, private datasets and session logs.

<details>
<summary>Verify the checkout and restore split checkpoints</summary>

```sh
./codex-codriver --check-routing
python3 -IB tools/models.py verify
python3 -B -m unittest discover -s tests -v
```

To assemble the three split 8S and 8T checkpoints, run `python3 -IB tools/models.py restore`. It verifies SHA-256 digests and keeps existing files intact.

</details>

## Project and licensing

**No project license has been adopted.** The [source-available proposal](docs/licensing.md) describes intended personal and internal business use. See [third-party notices](THIRD_PARTY_NOTICES.md) and [contact Bee Flow](https://beeflow.nl/contact) about distribution or hosting.

Help define [what counts as verified](https://github.com/Bee-Flow/codex-co-driver/issues/1) or [a fair comparison with plain Codex](https://github.com/Bee-Flow/codex-co-driver/issues/2). Please use fictional examples and keep private code, conversations and logs out of public submissions.

[Design scenarios](docs/design.md) · [Roadmap](ROADMAP.md) · [Open questions](DISCUSSIONS.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md)

An independent community project by [Bee Flow](https://github.com/Bee-Flow). OpenAI does not maintain or endorse this project.
