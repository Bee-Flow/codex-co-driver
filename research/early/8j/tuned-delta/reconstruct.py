"""Reconstruct the archived Phase 8J tuned encoder from a verified base."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import tempfile
import zlib


MAX_PART_BYTES = 8_000_000


def verify(data, expected, label):
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"{label} SHA-256 mismatch")


def read_header(source):
    prefix = source.read(8)
    size, = struct.unpack("<Q", prefix)
    if size > 1_000_000:
        raise ValueError("Invalid SafeTensors header size")
    return prefix + source.read(size)


def tensors(header):
    table = json.loads(header[8:])
    table.pop("__metadata__", None)
    return table


def read_frames(directory, parts):
    for part in parts:
        name = part["name"]
        if Path(name).name != name or not name.startswith("weights.part"):
            raise ValueError(f"Invalid delta part name {name}")
        with (directory / name).open("rb") as source:
            data = source.read(MAX_PART_BYTES + 1)
        if len(data) != part["bytes"] or len(data) > MAX_PART_BYTES:
            raise ValueError(f"Invalid delta part size for {name}")
        verify(data, part["sha256"], name)
        position = 0
        while position < len(data):
            size, = struct.unpack_from("<I", data, position)
            position += 4
            if position + size > len(data):
                raise ValueError(f"Truncated frame in {name}")
            yield data[position:position + size]
            position += size


def apply_frame(original, compressed):
    size = len(original)
    decoder = zlib.decompressobj()
    shuffled = decoder.decompress(compressed, size + 1)
    if len(shuffled) != size or not decoder.eof or decoder.unused_data:
        raise ValueError("Invalid compressed frame")
    delta = bytearray(size)
    plane_size = size // 4
    for lane in range(4):
        delta[lane::4] = shuffled[lane * plane_size:(lane + 1) * plane_size]
    return (int.from_bytes(original, "little") ^ int.from_bytes(delta, "little")).to_bytes(size, "little")


def reconstruct(base_path, out_path):
    directory = Path(__file__).resolve().parent
    manifest = json.loads((directory / "manifest.json").read_bytes())
    if manifest["format"] != "codex-co-driver-tensor-xor-zlib-v1":
        raise ValueError("Unsupported delta format")

    header = (directory / "tuned.header").read_bytes()
    verify(header, manifest["tuned_header_sha256"], "Tuned header")
    tuned_tensors = tensors(header)
    changed = set(manifest["changed_tensors"])
    frames = iter(read_frames(directory, manifest["parts"]))
    chunk_size = manifest["chunk_bytes"]
    if chunk_size != 1 << 20 or not changed.issubset(tuned_tensors):
        raise ValueError("Invalid chunk size or changed tensor list")

    with base_path.open("rb") as base:
        if hashlib.file_digest(base, "sha256").hexdigest() != manifest["base_sha256"]:
            raise ValueError("Base SafeTensors SHA-256 mismatch")
        base.seek(0)
        base_header = read_header(base)
        base_tensors = tensors(base_header)
        with tempfile.NamedTemporaryFile(dir=out_path.parent) as assembled:
            assembled.write(header)
            ordered = sorted(tuned_tensors.items(), key=lambda item: item[1]["data_offsets"][0])
            for name, tensor in ordered:
                start, stop = tensor["data_offsets"]
                source_tensor = base_tensors[name]
                src_start, src_stop = source_tensor["data_offsets"]
                if (
                    assembled.tell() - len(header) != start
                    or source_tensor["shape"] != tensor["shape"]
                    or source_tensor["dtype"] != tensor["dtype"]
                    or tensor["dtype"] != "F32"
                    or stop - start != src_stop - src_start
                    or (stop - start) % 4
                ):
                    raise ValueError(f"Incompatible tensor {name}")
                base.seek(len(base_header) + src_start)
                for offset in range(start, stop, chunk_size):
                    size = min(chunk_size, stop - offset)
                    data = base.read(size)
                    if len(data) != size:
                        raise ValueError(f"Truncated base tensor {name}")
                    if name in changed:
                        frame = next(frames, None)
                        if frame is None:
                            raise ValueError(f"Missing delta frame for {name}")
                        data = apply_frame(data, frame)
                    assembled.write(data)
            if next(frames, None) is not None or assembled.tell() != manifest["tuned_bytes"]:
                raise ValueError("Unexpected data after the final tensor")
            assembled.seek(0)
            if hashlib.file_digest(assembled, "sha256").hexdigest() != manifest["tuned_sha256"]:
                raise ValueError("Reconstructed SafeTensors SHA-256 mismatch")
            os.link(assembled.name, out_path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path, help="Pinned upstream model.safetensors")
    parser.add_argument("output", type=Path, help="New output model.safetensors")
    args = parser.parse_args()
    reconstruct(args.base, args.output)
