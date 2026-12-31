# Co-Driver experimental checkpoints, 8S–8Y

This pack contains the learned Co-Driver weights, calibration values and training and inference source for seven research phases. The checkpoints provide advisory scores for scope, action intent, task retrieval and English speech acts. A host must make its own authorization decisions. These were offline experiments.

From the repository root, run `python3 -IB tools/models.py verify` to verify all 23 references. Run `python3 -IB tools/models.py restore` to assemble the three split SafeTensors files for 8S and 8T. Both commands use the standard library and local files only. Restoration checks the complete digest before creating each file and refuses to replace conflicting files.

See [earlier fitted models](../research/early/README.md), [8J encoder reconstruction](../research/early/8j/tuned-delta/README.md) and [third-party notices](../THIRD_PARTY_NOTICES.md). Using these files is independent of the [8Z.5 CLI](../docs/cli.md).

## Checkpoints

| Phase | Fitted artifact | Inference |
| --- | --- | --- |
| 8S | `final.safetensors` replaces BGE encoder blocks 10 and 11 and adds a binary scope head. `heads.npz` holds the fitted LinS and action coefficients. | The final scope head uses a goal and a proposed change, with its threshold in `final.json`. The archived `predictor8s.py` also implements the LinS comparator. |
| 8T | `action.safetensors` and `v1-action.safetensors` are distinct CPU-refitted action candidates. `switch.json` and `v1-switch.json` hold fitted logistic policies. `cleanup.json` holds the 384-feature recovery supplement and operating point. | The scorer exposes the action heads. The full historical switching study requires its state features and earlier phase harness. The final CPU refit uses its own qualified cutoff. |
| 8U | `intent.f16` contains rank-4 attention adaptations and seven outputs. | CPU context-aware action inference includes the conservative cutoff. Prior user text and verified observations can be supplied directly or as events with trusted IDs. |
| 8V | `action.f16`, `rank.f16` and `universal.f16` are independently addressable continuations. `initial` refers to the same bytes as 8U. | The release command scores action or query–passage rows. Historical retrieval evaluation needs the original controls, public upstream source and evaluation inputs. |
| 8W | `w_action.f16` and `w_rank.f16` distinguish immediate action from holds and rank candidates against the current task. The older 8V rank and universal weights are shared by digest. | The scorer returns raw margins. The archived pointer and reader implement task-role formatting and candidate selection. |
| 8X | `best.f16` is the condition-aware action continuation. The 8W action and ranking checkpoints are frozen references. | CUDA was the reference runtime. The archived GPU router combines model scores and host facts. The release scorer returns individual head margins. |
| 8Y | `adapter.f16` is the original eight-class speech-act head. `r2_adapter.f16` is the second fit. The original 8W action weights are a frozen reference. | The release scorer runs BGE speech-act classification on CUDA. The archived two-task demo also uses a separate public NLI model for low-confidence rows. |

The FP16 files are little-endian arrays. Through 8X, each contains 57,991 parameters in the order specified by its phase's `intent_model.py`. The 8Y arrays contain 58,376 parameters in the order specified by `brain.py`. The three SafeTensors checkpoints contain 34 tensors each and are 14,200,908 bytes each. `models/manifest.json` maps every phase reference to a single verified copy and lists the ordered parts of the three split files. Original 8T calibration data was reduced to inference fields.

## Run inference

Supply the public [BAAI BGE-small-en-v1.5 checkpoint](https://huggingface.co/BAAI/bge-small-en-v1.5/tree/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a) and tokenizer from revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`. Put `model.safetensors` and `tokenizer.json` in the same local directory and pass that directory as `--base`. The loaders verify both hashes. Dependencies are Python 3.11 or later, NumPy, PyTorch, tokenizers, safetensors and scikit-learn. The 8X CUDA replay and 8Y CUDA classification require a GPU build of PyTorch. The historical 8Y hybrid demo additionally requires transformers, sentencepiece and the public `cross-encoder/nli-deberta-v3-small` checkpoint pinned in `brain.py`.

Run from the repository root after setting `BGE_DIRECTORY` to that local directory. Each command reads one JSON object per line from standard input. Supply your own test input.

```sh
echo '{"goal":"Review the queue","change":"Inspect the retry policy"}' | python3 research/score_checkpoint.py 8s final --base "$BGE_DIRECTORY"
python3 research/score_checkpoint.py 8u intent --base "$BGE_DIRECTORY"
python3 research/score_checkpoint.py 8w w_rank --base "$BGE_DIRECTORY"
python3 research/score_checkpoint.py 8x best --base "$BGE_DIRECTORY"
python3 research/score_checkpoint.py 8y adapter --base "$BGE_DIRECTORY"
```

| Scorer | Required fields |
| --- | --- |
| `8s final` | `goal`, `change` |
| `8t action` or `8t v1-action` | `current_user` |
| `8u intent`, action variants in 8V–8X | `prior_user`, `observation`, `current_user` |
| Rank variants in 8V–8X | `query`, `passage` |
| `8y adapter` or `8y r2_adapter` | `current_user` |

The release scorer validates checkpoint integrity and emits raw advisory scores or, for 8Y, temperature-scaled class probabilities. The pack was checked against the original archives and model formats. The inference entry point was syntax-checked. No model execution or retraining was performed during release preparation.

## Training source

Each `research/8*` folder retains the phase-specific trainer and checkpoint loader. The archived scripts expect their original relative layouts in disposable research directories. Datasets, prompts, token caches, predictions, notebooks, credentials and third-party model weights are excluded.

- **8S.** `run/gpu_folds.py` is the original paired CUDA trainer. `run/select8s.py` and `run/refit.py` implement development selection and the final CPU refit. Exact replay requires the original fold inputs and receipts.
- **8T.** `run/gpu_t.py` and `run/fit_t.py` contain the BGE action fit and refit. `run/clean_local.py` produced the supplement. `run/clean_gpu.py` records the alternate path, which returned no usable checkpoint. `eval/learn_t.py` retains the switch fit for the original feature-producing harness.
- **8U–8W.** `src/train.py` retains the phase's GPU fitting loop and model definition. Use compatible user-supplied training and development inputs. Original run specs contain input hashes and must be revised for new corpora.
- **8X.** `src/fitx.py` runs the continuation. This copy reads caller-supplied `train.jsonl` and `dev.jsonl` against `pins.json`. It expects the parent 8W action checkpoint as `initial.f16`. `src/nli_model.py` is the separate third-party NLI diagnostic source.
- **8Y.** `src/brain.py` trains from `sets.json` with `train` and `dev` arrays of text and class-label pairs. `src/second_gpu.py` adds a second set of caller-supplied examples and fits R2. The historical `remote.py` and `demo.py` use the reference modules in `ref/`.
