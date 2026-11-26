"""Deterministic pure-Python MessagePack subset matching FishMsgpack.java."""
from __future__ import annotations

import struct
from typing import Any


class MsgpackError(ValueError):
    """Raised on unsupported or malformed MessagePack data."""


def packb(value: Any) -> bytes:
    out = bytearray()
    _pack_into(value, out)
    return bytes(out)


def _pack_into(val: Any, out: bytearray) -> None:
    if val is None:
        out.append(0xC0)
    elif isinstance(val, bool):
        out.append(0xC3 if val else 0xC2)
    elif isinstance(val, int):
        if 0 <= val <= 0x7F:
            out.append(val)
        elif -32 <= val < 0:
            out.append(val & 0xFF)
        elif 0 <= val <= 0xFF:
            out.extend((0xCC, val))
        elif 0 <= val <= 0xFFFF:
            out.append(0xCD)
            out.extend(struct.pack(">H", val))
        elif 0 <= val <= 0xFFFFFFFF:
            out.append(0xCE)
            out.extend(struct.pack(">I", val))
        elif 0 <= val:
            out.append(0xCF)
            out.extend(struct.pack(">Q", val))
        elif -128 <= val < 0:
            out.append(0xD0)
            out.extend(struct.pack(">b", val))
        elif -32768 <= val < 0:
            out.append(0xD1)
            out.extend(struct.pack(">h", val))
        elif -0x80000000 <= val < 0:
            out.append(0xD2)
            out.extend(struct.pack(">i", val))
        else:
            out.append(0xD3)
            out.extend(struct.pack(">q", val))
    elif isinstance(val, float):
        out.append(0xCB)
        out.extend(struct.pack(">d", val))
    elif isinstance(val, str):
        raw = val.encode("utf-8")
        n = len(raw)
        if n <= 31:
            out.append(0xA0 | n)
        elif n <= 0xFF:
            out.extend((0xD9, n))
        elif n <= 0xFFFF:
            out.append(0xDA)
            out.extend(struct.pack(">H", n))
        else:
            out.append(0xDB)
            out.extend(struct.pack(">I", n))
        out.extend(raw)
    elif isinstance(val, (bytes, bytearray, memoryview)):
        raw = bytes(val)
        n = len(raw)
        if n <= 0xFF:
            out.extend((0xC4, n))
        elif n <= 0xFFFF:
            out.append(0xC5)
            out.extend(struct.pack(">H", n))
        else:
            out.append(0xC6)
            out.extend(struct.pack(">I", n))
        out.extend(raw)
    elif isinstance(val, (list, tuple)):
        n = len(val)
        if n <= 15:
            out.append(0x90 | n)
        elif n <= 0xFFFF:
            out.append(0xDC)
            out.extend(struct.pack(">H", n))
        else:
            out.append(0xDD)
            out.extend(struct.pack(">I", n))
        for item in val:
            _pack_into(item, out)
    elif isinstance(val, dict):
        n = len(val)
        if n <= 15:
            out.append(0x80 | n)
        elif n <= 0xFFFF:
            out.append(0xDE)
            out.extend(struct.pack(">H", n))
        else:
            out.append(0xDF)
            out.extend(struct.pack(">I", n))
        for k, v in val.items():
            _pack_into(k, out)
            _pack_into(v, out)
    else:
        raise MsgpackError(f"Unsupported type for MessagePack: {type(val).__name__}")


def unpackb(data: bytes | bytearray | memoryview) -> Any:
    buf = memoryview(data)
    val, pos = _unpack_at(buf, 0)
    if pos != len(buf):
        raise MsgpackError(f"Trailing bytes after MessagePack object: {len(buf) - pos}")
    return val


def _read_exact(buf: memoryview, pos: int, n: int) -> tuple[bytes, int]:
    end = pos + n
    if end > len(buf):
        raise MsgpackError("Truncated MessagePack payload")
    return bytes(buf[pos:end]), end


def _unpack_at(buf: memoryview, pos: int) -> tuple[Any, int]:
    if pos >= len(buf):
        raise MsgpackError("Unexpected EOF in MessagePack")
    tag = buf[pos]
    pos += 1

    if tag <= 0x7F:
        return tag, pos
    if tag >= 0xE0:
        return tag - 0x100, pos
    if 0x80 <= tag <= 0x8F:
        return _unpack_map(buf, pos, tag & 0x0F)
    if 0x90 <= tag <= 0x9F:
        return _unpack_array(buf, pos, tag & 0x0F)
    if 0xA0 <= tag <= 0xBF:
        raw, pos = _read_exact(buf, pos, tag & 0x1F)
        return raw.decode("utf-8", errors="replace"), pos

    if tag == 0xC0:
        return None, pos
    if tag == 0xC1:
        raise MsgpackError("Reserved 0xc1 byte")
    if tag == 0xC2:
        return False, pos
    if tag == 0xC3:
        return True, pos
    if tag in (0xC4, 0xC5, 0xC6):
        fmt = {0xC4: "B", 0xC5: ">H", 0xC6: ">I"}[tag]
        sz = struct.calcsize(fmt)
        hdr, pos = _read_exact(buf, pos, sz)
        n = struct.unpack(fmt, hdr)[0]
        return _read_exact(buf, pos, n)
    if tag == 0xCA:
        raw, pos = _read_exact(buf, pos, 4)
        return struct.unpack(">f", raw)[0], pos
    if tag == 0xCB:
        raw, pos = _read_exact(buf, pos, 8)
        return struct.unpack(">d", raw)[0], pos
    if tag in (0xCC, 0xCD, 0xCE, 0xCF, 0xD0, 0xD1, 0xD2, 0xD3):
        fmt = {
            0xCC: "B",
            0xCD: ">H",
            0xCE: ">I",
            0xCF: ">Q",
            0xD0: "b",
            0xD1: ">h",
            0xD2: ">i",
            0xD3: ">q",
        }[tag]
        raw, pos = _read_exact(buf, pos, struct.calcsize(fmt))
        return struct.unpack(fmt, raw)[0], pos
    if tag in (0xD9, 0xDA, 0xDB):
        fmt = {0xD9: "B", 0xDA: ">H", 0xDB: ">I"}[tag]
        hdr, pos = _read_exact(buf, pos, struct.calcsize(fmt))
        n = struct.unpack(fmt, hdr)[0]
        raw, pos = _read_exact(buf, pos, n)
        return raw.decode("utf-8", errors="replace"), pos
    if tag in (0xDC, 0xDD):
        fmt = ">H" if tag == 0xDC else ">I"
        hdr, pos = _read_exact(buf, pos, struct.calcsize(fmt))
        return _unpack_array(buf, pos, struct.unpack(fmt, hdr)[0])
    if tag in (0xDE, 0xDF):
        fmt = ">H" if tag == 0xDE else ">I"
        hdr, pos = _read_exact(buf, pos, struct.calcsize(fmt))
        return _unpack_map(buf, pos, struct.unpack(fmt, hdr)[0])

    raise MsgpackError(f"Unsupported MessagePack tag 0x{tag:02x}")


def _unpack_array(buf: memoryview, pos: int, count: int) -> tuple[list[Any], int]:
    out: list[Any] = []
    for _ in range(count):
        item, pos = _unpack_at(buf, pos)
        out.append(item)
    return out, pos


def _unpack_map(buf: memoryview, pos: int, count: int) -> tuple[dict[Any, Any], int]:
    out: dict[Any, Any] = {}
    for _ in range(count):
        k, pos = _unpack_at(buf, pos)
        v, pos = _unpack_at(buf, pos)
        out[k] = v
    return out, pos
