# Running the experimental Co-Driver CLI

[Quick start](../README.md#try-it-offline) · [Launcher provenance](../cli/NOTICE.md) · [Offline evaluation](../evaluation/README.md)

> [!WARNING]
> **Experimental software for testing only.** Start with `--demo` or `--team-preview`. Live tasks can consume quota and send project data to Codex. If you see `Assessment unconfirmed`, Co-Driver could not verify the required check. Treat that turn as unverified, even if the answer looks right.

## Choose a mode

Start in a disposable directory with fictional English tasks. The preview requests a read-only Codex workspace, asks Codex to disable other MCP servers listed in the user’s base `config.toml` for this session, and registers its own assessment tool. Read-only work can still expose information to a model if the task involves reading files. Session metadata and local usage snapshots may be written.

| Command from the checkout | Purpose | Live requests |
| --- | --- | --- |
| `./codex-codriver --demo` | Follow model and effort changes on six examples | None |
| `./codex-codriver --team-preview "Explain what a retry does."` | Inspect a starting plan for one task | None |
| `./codex-codriver --check-routing` | Run 18 fixed dispatch checks | None |
| `./codex-codriver --doctor` | Check local Codex configuration and MCP registration in a temporary home | None |
| `./codex-codriver --check-native` | Exercise the local model picker over a Unix socket | No task submitted |
| `./codex-codriver --details` | Launch the standard terminal with inline team information | When you submit work |
| `./codex-codriver --compact --details` | Use the standalone terminal and inspect routes with `/routes` | When you submit work |
| `./codex-codriver --try` | Exercise four live turns in a temporary workspace | Yes |
| `./codex-codriver --try-team` or `--try-reuse` | Exercise delegation or handoff with a review | Yes |
| `./codex-codriver --compare count` | Compare the bundled 8Z.4 reference and 8Z.5 | Yes, both versions |

For a protocol check in a restricted Linux environment, run `.venv/bin/python -IB tests/native_frames.py` from the checkout. It sends WebSocket frames in memory to check the real Codex picker with a temporary home. A simulated backend then exercises handoff, thread reuse, fresh review and usage reporting. This check covers the app-server protocol. Run `--check-native` on a host that allows a local Unix socket to check the actual transport.

## Read a route

The preview shows the selected model, reasoning level and reason. A simple lookup can use Luna 6 Low. A bounded coding question can use Terra 6.1 Medium. A higher-impact design can use Sol 6.2 High. These are local routing choices. A thread configuration confirms the settings Codex received. Provider execution and billing require separate evidence.

For a fixed lead, try `./codex-codriver -m terra --effort medium`. For automatic execution with a small delegation budget, try `./codex-codriver --explicit-only --agents 1 --max-extra 1`. The extra-turn budget includes retries, consultations and review. A low budget can leave a review outstanding. Check the report before treating the work as verified.

## Read the monitor

Start `./codex-codriver --monitor` in a second terminal or take a single snapshot with `./codex-codriver --report`. Select a launcher process with `--session PID`. Use `--no-stats` to keep usage in memory and disable external monitoring.

- A specialist may reuse a compatible thread for a follow-up when the task scope, directory, role, model, effort and worker state permit it. A fresh reviewer has a separate job. Use `--no-reuse` for a comparison.
- Cached input is a subset of input. For example, 8,000 cached tokens out of 10,000 input tokens give an 80% cache hit rate and 2,000 uncached tokens. Output is separate. A new thread can still receive cached input.
- `--uncached-limit N` is a soft guard against additional optional work. It cannot stop an in-flight call or guarantee a billing limit. Compare matched verified tasks across modes before estimating savings.

## Installation and recovery

The checkout works without installation. If the local doctor succeeds, `./codex-codriver --install` copies the launcher to `~/.local/bin/codex-codriver`. This is separate from the stock Codex binary. The installer checks recognized builds and backs up a known 8Z.4 before replacing it. The installed launcher uses the system Python. Use the [virtual environment instructions](../README.md#run-with-codex) directly if that interpreter lacks the native transport.

Run `./codex-codriver --rollback` only with a matching installed 8Z.5 and a verified 8Z.4 backup. On a clean install there is no previous version to restore. Live comparisons are easiest from the checkout, where the original 8Z.4 file is present.

If the picker check fails, verify `codex --version`, model availability, the Python environment and `websockets` support. The optional `uv` fallback uses a local offline cache. The compact interface skips native transport. For sensitive problems use the [security reporting instructions](../SECURITY.md).
