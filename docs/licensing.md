# Proposed licensing for Codex Co-Driver

> [!IMPORTANT]
> **Draft for discussion. This page grants no license.** The public repository currently contains documentation and examples. No software has been released. Only final terms explicitly included with a future release would apply to that release.

The proposal would make the source available for inspection and modification. Individuals and companies could use Co-Driver internally at no charge. Charging customers for access to Co-Driver or its routing features would require a separate agreement. These resale restrictions fall outside the [Open Source Definition](https://opensource.org/osd).

## How the proposal would work

| Scenario | Proposed terms |
| --- | --- |
| A company runs a modified copy for its employees in its own cloud or CI system. | Free internal use. Private changes can stay private. |
| An agency uses Co-Driver to build a paid app. The app contains no Co-Driver code and offers no routing service. | Free. The agency can sell the app. |
| A consultant charges for setup, training or support on a client's own deployment. | Free under the client's internal-use terms. The client obtains its own copy and controls access. |
| A vendor resells the CLI, ships a fork in a paid SDK or bundles the router with a subscription. | Separate commercial agreement, even if the router has no separate price. |
| A provider sells hosted routing through an API, a managed service or a white-label product. | Separate commercial agreement, including for modified versions. |

## Proposed scope

- **Internal use** would include running, copying and adapting the software for your own operations. Contractors could work on your behalf under your control. This would apply to businesses of any size.
- **Work products** such as applications, patches and reports could be sold without a Co-Driver fee when they contain no Co-Driver code and do not provide access to its routing functionality. Other rights in those outputs would still apply.
- **Commercial distribution** would cover direct sales and indirect charges, including access bundled into another paid offering. Renaming or modifying the software would not change that boundary.
- **Third-party materials** would retain their own terms. A project license would not grant rights to third-party models, services, trademarks or logos.

## What remains open

Should people be able to redistribute a fork for free outside GitHub if they include its source, notices and the same restrictions? Should a free public routing service follow the same rule? These questions remain open. Existing rights under applicable law, separate agreements and [GitHub's terms](https://docs.github.com/en/site-policy/github-terms/github-terms-of-service) remain unchanged.

## Ask about a use case

For general feedback, use [Discussions](https://github.com/Bee-Flow/codex-co-driver/discussions) with a fictional example. For a potential commercial distribution or hosting arrangement, [contact Bee Flow privately](https://beeflow.nl/contact). Mention Co-Driver, who would run it, what customers would receive and how access would be sold. Keep confidential details out of public threads.

[Project overview](../README.md) · [Release rights checklist](release-rights.md)
