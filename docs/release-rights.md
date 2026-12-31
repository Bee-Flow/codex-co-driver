# Rights review before a software release

Use this checklist for each proposed release, including a source archive, binary, package or container. The [source-available licensing plan](licensing.md) describes the intended uses. A release needs its own approved license.

The current preview has a [model inventory](../models/README.md), [launcher provenance](../cli/NOTICE.md) and [third-party notices](../THIRD_PARTY_NOTICES.md). These are inputs to review. Approval of a project license is still pending.

## Record what ships

For each component, record its origin and the terms that cover the exact version. Use separate entries for source code, model weights, datasets, examples, documentation and artwork. Distinguish files in the release from optional downloads and external services.

| Component and path | Version or digest | Source and rights holder | How supplied | Terms and required notices | Review status |
| --- | --- | --- | --- | --- | --- |
| Example only — optional model | Pinned revision | Model card and publisher | Downloaded separately | Check weight terms separately from runtime code | Pending |

Keep signed agreements, personal information and internal review records private. Publish applicable notices with the artifacts.

## Check permissions

- [ ] Identify the legal entity authorized to license the original work. Verify authorship and permissions for employee, contractor and community contributions.
- [ ] Check that the intended uses include modification, distribution and any commercial sublicensing the project plans to offer. Obtain missing permissions in writing or exclude the material.
- [ ] Check upstream terms for bundled dependencies, model files, evaluation data and generated assets. Record any attribution, source, modification or redistribution obligations.
- [ ] Review the product name, artwork and third-party marks separately. Keep the project's independence clear.

## Approve a specific release

- [ ] Check the final terms against the use cases in the licensing plan, including free forks and commercial hosting. Have the rights holder approve the license, covered files, exceptions and effective version.
- [ ] Check that the README, contribution rules, package metadata and distribution channels describe the same terms. Identify any material under a different license.
- [ ] Inspect each built artifact for the approved license, required notices and only the intended files. Exclude private logs, prompts, credentials and unpublished evaluation data.
- [ ] Record the reviewed commit, artifact digests, approval date and reviewer privately. Recheck if the contents or terms change.

If rights are unclear, hold the affected artifact for review or rebuild it without the disputed material.
