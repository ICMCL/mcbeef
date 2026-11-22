"""Zero-dependency binary NBT reader & writer supporting Minecraft Java Edition up to 26.3+."""
from __future__ import annotations

import gzip
from pathlib import Path
import struct
from typing import Any

TAG_END = 0
TAG_BYTE = 1
TAG_SHORT = 2
TAG_INT = 3
TAG_LONG = 4
TAG_FLOAT = 5
TAG_DOUBLE = 6
TAG_BYTE_ARRAY = 7
TAG_STRING = 8
TAG_LIST = 9
TAG_COMPOUND = 10
TAG_INT_ARRAY = 11
TAG_LONG_ARRAY = 12


class Byte(int):
    tag_id = TAG_BYTE


class Short(int):
    tag_id = TAG_SHORT


class Int(int):
    tag_id = TAG_INT


class Long(int):
    tag_id = TAG_LONG


class Float(float):
    tag_id = TAG_FLOAT


class Double(float):
    tag_id = TAG_DOUBLE


class ByteArray(list):
    tag_id = TAG_BYTE_ARRAY


class IntArray(list):
    tag_id = TAG_INT_ARRAY


class LongArray(list):
    tag_id = TAG_LONG_ARRAY

    def __init__(self, items: Any = (), *, raw_be: bytes | None = None) -> None:
        super().__init__(items)
        self.raw_be = raw_be

    def __bool__(self) -> bool:
        return bool(self.raw_be) or super().__bool__()


class ListTag:
    tag_id = TAG_LIST

    def __init__(self, elem_tag: int, items: list[Any]) -> None:
        self.elem_tag = elem_tag
        self.items = items


def _infer_tag(val: Any) -> int:
    if hasattr(val, "tag_id"):
        return val.tag_id
    if isinstance(val, bool):
        return TAG_BYTE
    if isinstance(val, int):
        return TAG_INT
    if isinstance(val, float):
        return TAG_DOUBLE
    if isinstance(val, str):
        return TAG_STRING
    if isinstance(val, dict):
        return TAG_COMPOUND
    if isinstance(val, list):
        return TAG_LIST
    raise TypeError(f"Unsupported NBT value type: {type(val)!r}")


def _write_str(out: bytearray, s: str) -> None:
    raw = s.encode("utf-8")
    out.extend(struct.pack(">H", len(raw)))
    out.extend(raw)


def _to_s64(v: int) -> int:
    v &= (1 << 64) - 1
    return v - (1 << 64) if v >= (1 << 63) else v


def _write_payload(out: bytearray, tag: int, val: Any) -> None:
    if tag == TAG_BYTE:
        out.extend(struct.pack(">b", int(val)))
    elif tag == TAG_SHORT:
        out.extend(struct.pack(">h", int(val)))
    elif tag == TAG_INT:
        out.extend(struct.pack(">i", int(val)))
    elif tag == TAG_LONG:
        out.extend(struct.pack(">q", _to_s64(int(val))))
    elif tag == TAG_FLOAT:
        out.extend(struct.pack(">f", float(val)))
    elif tag == TAG_DOUBLE:
        out.extend(struct.pack(">d", float(val)))
    elif tag == TAG_BYTE_ARRAY:
        if isinstance(val, (bytes, bytearray, memoryview)):
            out.extend(struct.pack(">i", len(val)))
            out.extend(val)
        else:
            out.extend(struct.pack(">i", len(val)))
            if val:
                out.extend(struct.pack(f">{len(val)}b", *(int(x) for x in val)))
    elif tag == TAG_STRING:
        _write_str(out, str(val))
    elif tag == TAG_LIST:
        if isinstance(val, ListTag):
            elem_tag = val.elem_tag
            items = val.items
        elif not val:
            elem_tag = TAG_END
            items = []
        else:
            elem_tag = _infer_tag(val[0])
            items = val
        out.append(elem_tag)
        out.extend(struct.pack(">i", len(items)))
        for item in items:
            _write_payload(out, elem_tag, item)
    elif tag == TAG_COMPOUND:
        for k, v in val.items():
            vt = _infer_tag(v)
            out.append(vt)
            _write_str(out, k)
            _write_payload(out, vt, v)
        out.append(TAG_END)
    elif tag == TAG_INT_ARRAY:
        raw_b = getattr(val, "raw_be", None)
        if raw_b is not None:
            out.extend(struct.pack(">i", len(raw_b) // 4))
            out.extend(raw_b)
        else:
            out.extend(struct.pack(">i", len(val)))
            if val:
                out.extend(struct.pack(f">{len(val)}i", *(int(x) for x in val)))
    elif tag == TAG_LONG_ARRAY:
        raw_b = getattr(val, "raw_be", None)
        if raw_b is not None:
            out.extend(struct.pack(">i", len(raw_b) // 8))
            out.extend(raw_b)
        else:
            out.extend(struct.pack(">i", len(val)))
            if val:
                out.extend(struct.pack(f">{len(val)}q", *(_to_s64(int(x)) for x in val)))
    else:
        raise ValueError(f"Unsupported NBT tag id: {tag}")


def dumps_nbt(root: dict[str, Any], root_name: str = "") -> bytes:
    out = bytearray()
    out.append(TAG_COMPOUND)
    _write_str(out, root_name)
    _write_payload(out, TAG_COMPOUND, root)
    return bytes(out)


def loads_nbt(buf: bytes | memoryview) -> dict[str, Any]:
    mv = memoryview(buf)
    pos = 0

    def r_u8() -> int:
        nonlocal pos
        v = mv[pos]
        pos += 1
        return v

    def r_u16() -> int:
        nonlocal pos
        v = struct.unpack_from(">H", mv, pos)[0]
        pos += 2
        return v

    def r_str() -> str:
        nonlocal pos
        n = r_u16()
        s = bytes(mv[pos : pos + n]).decode("utf-8", errors="replace")
        pos += n
        return s

    def r_payload(t: int) -> Any:
        nonlocal pos
        if t == TAG_BYTE:
            v = struct.unpack_from(">b", mv, pos)[0]
            pos += 1
            return Byte(v)
        if t == TAG_SHORT:
            v = struct.unpack_from(">h", mv, pos)[0]
            pos += 2
            return Short(v)
        if t == TAG_INT:
            v = struct.unpack_from(">i", mv, pos)[0]
            pos += 4
            return Int(v)
        if t == TAG_LONG:
            v = struct.unpack_from(">q", mv, pos)[0]
            pos += 8
            return Long(v)
        if t == TAG_FLOAT:
            v = struct.unpack_from(">f", mv, pos)[0]
            pos += 4
            return Float(v)
        if t == TAG_DOUBLE:
            v = struct.unpack_from(">d", mv, pos)[0]
            pos += 8
            return Double(v)
        if t == TAG_BYTE_ARRAY:
            n = struct.unpack_from(">i", mv, pos)[0]
            pos += 4
            vals = list(struct.unpack_from(f">{n}b", mv, pos)) if n else []
            pos += n
            return ByteArray(vals)
        if t == TAG_STRING:
            return r_str()
        if t == TAG_LIST:
            et = r_u8()
            n = struct.unpack_from(">i", mv, pos)[0]
            pos += 4
            return [r_payload(et) for _ in range(n)]
        if t == TAG_COMPOUND:
            d: dict[str, Any] = {}
            while True:
                et = r_u8()
                if et == TAG_END:
                    break
                k = r_str()
                d[k] = r_payload(et)
            return d
        if t == TAG_INT_ARRAY:
            n = struct.unpack_from(">i", mv, pos)[0]
            pos += 4
            vals = list(struct.unpack_from(f">{n}i", mv, pos)) if n else []
            pos += 4 * n
            return IntArray(vals)
        if t == TAG_LONG_ARRAY:
            n = struct.unpack_from(">i", mv, pos)[0]
            pos += 4
            raw_slice = bytes(mv[pos : pos + 8 * n]) if n else b""
            pos += 8 * n
            return LongArray(raw_be=raw_slice)
        raise ValueError(f"Unknown NBT tag {t} at offset {pos}")

    root_tag = r_u8()
    if root_tag != TAG_COMPOUND:
        raise ValueError(f"Expected root TAG_Compound (10), got {root_tag}")
    _ = r_str()
    return r_payload(TAG_COMPOUND)


def write_gzip_nbt(path: Path, root: dict[str, Any], root_name: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = dumps_nbt(root, root_name=root_name)
    path.write_bytes(gzip.compress(raw, mtime=0))


def read_gzip_nbt(path: Path) -> dict[str, Any]:
    return loads_nbt(gzip.decompress(path.read_bytes()))
