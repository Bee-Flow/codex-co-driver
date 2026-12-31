# Evaluate initial team size offline

Use the paired replay to compare the packaged Co-Driver 8Z.4 and 8Z.5 planners on your own labeled English cases. The driver uses Python 3.11 or newer and runs locally. It needs no Codex account, model inference, project checkout, or package installation.

```sh
python3 -B evaluation/replay.py my-cases.jsonl
```

Create one JSON object per line. Supply a unique string ID, a group label, the user turns in chronological order, and the inclusive acceptable range of initial specialists on the final turn. A range can allow more than one defensible answer. Example input for a fictional build system follows.

```json
{"id":"build-1","group":"concurrency","turns":["Explain why the build system runs two tasks at once."],"min_helpers":0,"max_helpers":0}
```

Both versions replay every user turn from empty history under the same settings. They can plan up to two initial specialists within a two-extra-turn limit. The evaluator disables automatic final review and counts the final turn only. It excludes the lead, optional consultation and later review. It reports whether the initial helper count falls within the labeled range.

The JSON output contains paired match totals, gains and losses, planned helpers, excess and missing seats, the number of cases with matching lead settings, and launcher SHA-256 digests. The 95% paired bootstrap interval resamples whole conversations within each input group using 10,000 replicates with a fixed seed. Small or narrow case sets give limited evidence. Keep the cases used to tune a planner separate from the cases used to evaluate it.

The evaluator writes aggregate output to stdout. Prompts and case IDs are omitted. Use `--by-group` to also print aggregate results under the supplied group labels. Use neutral labels in results you plan to share. The historical evaluation cases remain private.

This replay measures planning on your labeled case mix. Use an independently checked live comparison to measure answer quality, whether reviews or tool calls actually occurred, latency, or token and quota use.
