# Third-party notices

## BGE model family

The English encoder experiments build on [BAAI/bge-small-en-v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5/tree/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a). The model card identifies the MIT license. The [FlagEmbedding license](docs/third-party/FlagEmbedding-LICENSE.txt) is reproduced from the [upstream repository](https://github.com/FlagOpen/FlagEmbedding/blob/master/LICENSE).

The 8J delta represents changes to the pinned encoder. The 8S and 8T SafeTensors contain refitted encoder blocks and fitted heads. Other experiments include task-specific coefficients and adapters. Each has a separate role described in the [early research guide](research/early/README.md) or [model guide](models/README.md). The full upstream checkpoint and tokenizer must be obtained separately. Preserve applicable upstream notices with derived weights.

## External runtimes and services

- [OpenAI Codex](https://github.com/openai/codex) and its model service are external. Access depends on the user's own installation and account.
- The optional native transport uses [websockets](https://github.com/python-websockets/websockets). Model research code imports external Python packages, including PyTorch, NumPy, tokenizers, Safetensors, scikit-learn and Transformers.
- The historical NLI experiments reference [cross-encoder/nli-deberta-v3-small](https://huggingface.co/cross-encoder/nli-deberta-v3-small/tree/fa2804872c3b4bd748f38c0185cc85775361e735). The checkpoint is a separate download.
- The [historical harness](research/history/README.md) includes Co-Driver integration code for [Microsoft Agensh](https://github.com/microsoft/agensh). External project repositories and user installations are excluded.

External software, weights, services and trademarks remain subject to their own terms. See the [project licensing plan](docs/licensing.md) for the status of Bee Flow's original work.
