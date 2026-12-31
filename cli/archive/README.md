# Historical 8Z launchers

These are byte-for-byte copies of the original first-party Co-Driver launchers. The 8Z.1 file originally had no version suffix. The 8Z.4 [comparison reference](../codex-codriver-8z4.py) and the [current 8Z.5 launcher](../codex-codriver-8z5.py) are stored one directory above.

| Version | Launcher | SHA-256 |
| --- | --- | --- |
| 8Z.1 | [codex-codriver-8z1.py](codex-codriver-8z1.py) | `f00bfa8b07c3b25f413e72f3ac88969a37fdc3f3120bba0f3021c7027ed73e19` |
| 8Z.2 | [codex-codriver-8z2.py](codex-codriver-8z2.py) | `37e8c98664a83b93b200cbd44e1f39ce4833348c936cd143372e67ad62ab95df` |
| 8Z.2.1 | [codex-codriver-8z2-1.py](codex-codriver-8z2-1.py) | `9f61ec05d10beb2b602b7daacc44671ab449e4e627c8e662681bdd67adac0028` |
| 8Z.3 | [codex-codriver-8z3.py](codex-codriver-8z3.py) | `d950a9c3ea293252826b5d9cb99d276ce018ee8b29ad45210eb21b72b13ac378` |

Each file includes a cache of 298 synthetic example utterances and their stored intent labels and scores. The cache comes from fictional project templates and generated evaluation cases. The demos also use fictional cases. The archive contains launcher source and lookup data. The hosted models named in the source are accessed through the Codex CLI.

For current development, use 8Z.5. For a local archive preview, use Python 3.11 or newer and pass `--demo` explicitly.

```sh
python3 -B cli/archive/codex-codriver-8z3.py --demo
```

The archive retains its original live and installer options for historical inspection. Live commands depend on the Codex versions and model access available at the time and can use account quota. Compatibility with current Codex installations is unverified. Use the 8Z.5 installation instructions for setup or rollback.
