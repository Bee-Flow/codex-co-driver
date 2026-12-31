# Reconstruct the 8J encoder

The 8J experiment continued training the BGE encoder using SetFit. This directory contains all changes to the encoder in eight lossless binary parts. It also contains the original SafeTensors header and a [manifest](manifest.json). The [training code](../compare.py) compares the tuned encoder with a frozen reference. The separate `en.npz` classifier uses the frozen reference.

1. Obtain `model.safetensors` from [BAAI/bge-small-en-v1.5 at the pinned revision](https://huggingface.co/BAAI/bge-small-en-v1.5/tree/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a).
2. Set `BGE_DIRECTORY` to its local directory. From the repository root, run the following with Python 3.11 or later. Choose an output path that does not exist.

```sh
python3 -IB research/early/8j/tuned-delta/reconstruct.py \
  "$BGE_DIRECTORY/model.safetensors" ./8j-tuned.safetensors
```

The script checks the base, header and each part locally. It restores the tensor bytes and checks the complete result before linking it to the output path. Allow at least 134 MB for the output and use a filesystem with hard-link support. The output contains the weights only. Use the architecture configuration and tokenizer from the pinned BGE snapshot.

| File | SHA-256 |
| --- | --- |
| Upstream base | `3c9f31665447c8911517620762200d2245a2518d6e7208acc78cd9db317e21ad` |
| Reconstructed 133,462,128-byte encoder | `76474f41cda794f9c267e600eaec985c8e7e06c9a3a92defd16c239d0fed8dfb` |

The restored file matched the original encoder byte for byte in the packaging check. The original task data and the external encoder are not included. See [third-party notices](../../../../THIRD_PARTY_NOTICES.md).
