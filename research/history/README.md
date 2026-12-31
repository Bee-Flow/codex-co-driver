# Co-Driver historical routing source

This directory preserves source from the earlier Co-Driver experiments. It supplements the offline inference modules in [early/router](../early/router/engine8g.py). Original paths and file digests are recorded in [PROVENANCE.tsv](PROVENANCE.tsv). Byte-identical copies already present elsewhere in the release tree were skipped.

| Snapshot | Source preserved |
| --- | --- |
| `frozen-v2` and phases 2–3 | Early intent, scope, dispatch, journey and route-plan boundaries. |
| Phases 4–7 | Evidence collection, orchestration, context, metering, task state and behavioral comparisons. |
| 8A–8C | Native team planning, route gates, task contracts and commitment boundaries. |
| 8D and 8D v1.6 | The Co-Driver roster adapter, isolated harness checks, and Agensh configuration compatibility probes. |
| 8E–8F and restart | Read-only interpretation, evidence checks, semantic clauses, state recovery and turn-boundary switching. |
| `primary-router` | Missing runtime and training modules from the frozen 8Q router, including the primary route planner, team policy, provider bridge and outcome ledger. |

The primary router and older snapshots are source archives. They originally ran alongside T3/Codex, model assets, a tool registry and a local host runtime. Several modules import the components in `early/router`. The release omits the original deployment, account files, workspaces, evaluation inputs and logs. The original host commands and the offline classifiers have different dependencies. Use the classifier instructions in [early/README.md](../early/README.md) for a runnable example.

## 8D compatibility harness

The earlier `phase8d` scripts map the frozen 8A planner's first wave to up to three Agensh Studio slots, including the lead. The adapter keeps later reviews separate. The Studio bridge checks the properties of read-only workers in a synthetic workspace. The 1.6 scripts checked Microsoft's Agensh command parser and skill pack at the upstream `v1.6` tag, commit `eab38a0f9204e42b824208620ec469575849af73`. The configuration probes check requested profiles and permission handling before dispatch. The separate boundary probe uses its own synthetic process.

Full historical replay depends on the original fixtures, manifests and external checkouts. The source retains those interfaces for inspection. No upstream copy of Agensh or Agensh Studio is included. The 8D source uses `CO_DRIVER_PHASE8B`, `CO_DRIVER_PHASE7_SCRIPTS`, `CO_DRIVER_STUDIO` and `CO_DRIVER_AGENSH` to resolve caller-supplied lab locations. The disk preflight lookup uses `CO_DRIVER_DISK_HELPER`. These path substitutions are identified by differing original and staged digests in the provenance table.

Python and JavaScript syntax were checked. No worker, provider, installer or historical replay was run while preparing this release.
