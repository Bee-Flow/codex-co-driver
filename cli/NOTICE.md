# Launcher provenance

- `codex-codriver-8z4.py` is the byte-for-byte reference launcher. Its SHA-256 is `347ec4ebc1557c1eb9c6ab985b4db53b786dc2ca9519cf677c78c06417e28708`. Keep the file unchanged for the live comparison and verified rollback.
- The public 8Z.5 launcher updates its description and replaces one historical prompt with a fictional migration exercise. The `--compare orbit` selector is retained for compatibility. The installer uses the original prerelease 8Z.5 digest only to recognize an existing installation for upgrade. Comparison and rollback still require the exact 8Z.4 digest.
- Both launchers embed the same 298 synthetic example utterances and their stored 8Y intent labels and scores. The utterances come from fictional project templates and generated evaluation cases. The cache is a fixed lookup table. The named Codex models are accessed through the Codex CLI. The launchers contain no model weights.

Run the offline package checks from the repository root with Python 3.11 or newer.

```sh
python3 -B -m unittest discover -s tests -v
```

The tests use temporary homes, Python's standard library and a local stdio fixture for the comparisons. They require no Codex account, package installation or network access. The regular `--compare` command uses live Codex quota when run against a real Codex installation.
