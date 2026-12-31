# Contributing to Codex Co-Driver

We welcome design feedback, synthetic routing scenarios and documentation corrections. The repository now includes a read-only CLI preview, research source and model artifacts. We are accepting documentation and scenario proposals while the project license is under review. Please wait to submit implementation code or weights until we open those contributions.

## Where to start

- Explore [three open design questions](DISCUSSIONS.md). Use [Discussions](https://github.com/Bee-Flow/codex-co-driver/discussions) for questions, alternatives and early ideas.
- Use [Issues](https://github.com/Bee-Flow/codex-co-driver/issues/new/choose) for a concrete proposal or documentation problem.
- Follow [SECURITY.md](SECURITY.md) for sensitive concerns. Public issues and discussions are visible to everyone.

## A useful routing scenario

Write two fictional prompts that differ in one important way. Explain which decision should change and give a check that could expose a mistake.

| Prompt | Expected decision | Evidence |
| --- | --- | --- |
| “Rename a private helper.” | Keep the edit local. | All internal callers use the new name and focused tests pass. |
| “Rename a public method and keep old clients working.” | Plan for compatibility. | A client using the old name and one using the new name both pass. |

Interested in measurement? Review the [proposed benchmark protocol](BENCHMARKS.md) and suggest a case that a simple success rate could hide.

Use invented names and data. Omit real prompts, customer information, repository contents, credentials, traces and private configuration.

## Checking the preview

Use `./codex-codriver --check-routing`, `python3 -IB tools/models.py verify` and `python3 -B -m unittest discover -s tests -v` from the repository root. See the [CLI guide](docs/cli.md) before running a live comparison. For a planning issue, report which version and flags you used, a fictional input, the expected decision and the observed route. Omit your environment, project paths and full traces.

## Community guidelines

- Challenge ideas with examples and explain what would change your mind.
- Welcome different experience levels. Define project-specific terms for newcomers.
- Keep feedback about the work. Personal attacks, harassment and discriminatory language are unwelcome.
- Use the [security policy](SECURITY.md) for sensitive reports. Avoid quoting or reposting exposed information.

## Documentation pull requests

1. Check for an existing discussion or issue. Discuss broad design changes before drafting them.
2. Start a focused branch from the latest `main` in your fork.
3. Write in English. Distinguish proposals from shipped behavior and explain trade-offs.
4. Preview Markdown and Mermaid on GitHub, follow changed links and review the full diff for sensitive material.
5. Open a pull request against `main` describing the change, how you checked it and any unresolved questions.

## Rights and attribution

Submit only material you can share publicly. For adapted text, examples or artwork, link to the original and identify its license and any changes. Check for employer or client restrictions before submitting. If permission is unclear, describe the issue in your own words and leave the material out.

The [source-available licensing plan](docs/licensing.md) grants no rights. Submitting a pull request does not assign copyright or authorize commercial relicensing by itself. Before reusing a contribution in a software release, maintainers should [check the applicable permissions](docs/release-rights.md) and obtain any missing consent separately. Keep contracts and personal details out of public threads.
