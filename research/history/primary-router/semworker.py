"""One isolated INT4 invocation. Read sanitized text from a pipe, never from argv."""

import json
import sys
import time
from pathlib import Path


def main():
    sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path.cwd())]
    from backend import make_gpu
    from experiment import memory, sample

    import semjudge

    text = sys.stdin.buffer.read(1101).decode("utf-8")
    if len(text.encode()) > 1100 or not text or memory() < 14 or sample()[0] > 75:
        return 75
    model = make_gpu()
    try:
        start = time.monotonic()
        result, tokens = semjudge.predict(model, text)
        print(
            json.dumps(
                {
                    "output": result,
                    "tokens": tokens,
                    "ms": int(1000 * (time.monotonic() - start)),
                }
            )
        )
    finally:
        model.model.engine.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
