"""Read the metadata header of a GGUF model file (llama.cpp / Ollama format) without loading the model.

Only scalar values are kept; arrays (the tokenizer vocabulary) are skipped. This gives the real architecture,
context length, quantisation and size label from the file itself instead of guessing from the file name.
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any, BinaryIO

_SCALAR = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}
# llama.cpp general.file_type values (subset)
FILE_TYPES = {0: "F32", 1: "F16", 2: "Q4_0", 3: "Q4_1", 7: "Q8_0", 8: "Q5_0", 9: "Q5_1", 10: "Q2_K", 11: "Q3_K_S",
              12: "Q3_K_M", 13: "Q3_K_L", 14: "Q4_K_S", 15: "Q4_K_M", 16: "Q5_K_S", 17: "Q5_K_M", 18: "Q6_K",
              19: "IQ2_XXS", 20: "IQ2_XS", 23: "IQ3_XXS", 30: "IQ4_XS", 32: "BF16"}


class GGUFError(ValueError):
    pass


def _read(f: BinaryIO, fmt: str) -> Any:
    size = struct.calcsize(fmt)
    data = f.read(size)
    if len(data) != size:
        raise GGUFError("file ends inside the header")
    return struct.unpack(fmt, data)[0]


def _string(f: BinaryIO, keep: bool = True) -> str | None:
    n = _read(f, "<Q")
    if n > 1 << 24:
        raise GGUFError("string too long; not a GGUF file")
    if not keep:
        f.seek(n, 1)
        return None
    return f.read(n).decode("utf-8", "replace")


def _value(f: BinaryIO, vtype: int, keep: bool = True) -> Any:
    if vtype in _SCALAR:
        return _read(f, _SCALAR[vtype])
    if vtype == 8:
        return _string(f, keep)
    if vtype == 9:
        itype, n = _read(f, "<I"), _read(f, "<Q")
        if itype in _SCALAR:
            f.seek(struct.calcsize(_SCALAR[itype]) * n, 1)
        else:
            for _ in range(n):
                _value(f, itype, keep=False)
        return None
    raise GGUFError(f"unknown value type {vtype}")


def read_metadata(path: Path | str) -> dict[str, Any]:
    p = Path(path)
    with p.open("rb") as f:
        if f.read(4) != b"GGUF":
            raise GGUFError("not a GGUF file")
        version = _read(f, "<I")
        if version < 2:
            raise GGUFError(f"GGUF version {version} is too old")
        tensors, kv_count = _read(f, "<Q"), _read(f, "<Q")
        kv: dict[str, Any] = {}
        for _ in range(min(kv_count, 100000)):
            key = _string(f) or ""
            vtype = _read(f, "<I")
            val = _value(f, vtype)
            if val is not None:
                kv[key] = val
    arch = kv.get("general.architecture", "")
    ftype = kv.get("general.file_type")
    return {"file": p.name, "path": str(p), "size_mb": p.stat().st_size // 2**20, "gguf_version": version,
            "tensors": tensors, "architecture": arch, "name": kv.get("general.name"),
            "size_label": kv.get("general.size_label"), "context_length": kv.get(f"{arch}.context_length"),
            "quantization": FILE_TYPES.get(ftype, str(ftype) if ftype is not None else None),
            "license": kv.get("general.license")}


def write_test_file(path: Path, kv: dict[str, Any]) -> None:
    """Write a minimal GGUF header (used by tests and by the self-check of the import function)."""
    out = bytearray(b"GGUF") + struct.pack("<IQQ", 3, 0, len(kv))
    for k, v in kv.items():
        kb = k.encode()
        out += struct.pack("<Q", len(kb)) + kb
        if isinstance(v, str):
            vb = v.encode()
            out += struct.pack("<IQ", 8, len(vb)) + vb
        elif isinstance(v, list):
            out += struct.pack("<IIQ", 9, 8, len(v))
            for s in v:
                sb = s.encode()
                out += struct.pack("<Q", len(sb)) + sb
        else:
            out += struct.pack("<II", 4, int(v))
    path.write_bytes(bytes(out))
