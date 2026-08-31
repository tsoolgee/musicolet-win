"""Minimal readers for Android's binary XML and resources.arsc.

Enough to walk an APK's layouts and menus and resolve the string/drawable
references they point at. No external dependencies.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Any, Iterator

# chunk types
RES_NULL = 0x0000
RES_STRING_POOL = 0x0001
RES_TABLE = 0x0002
RES_XML = 0x0003
RES_XML_START_NAMESPACE = 0x0100
RES_XML_END_NAMESPACE = 0x0101
RES_XML_START_ELEMENT = 0x0102
RES_XML_END_ELEMENT = 0x0103
RES_XML_CDATA = 0x0104
RES_XML_RESOURCE_MAP = 0x0180
RES_TABLE_PACKAGE = 0x0200
RES_TABLE_TYPE = 0x0201
RES_TABLE_TYPE_SPEC = 0x0202

UTF8_FLAG = 1 << 8

TYPE_NULL = 0x00
TYPE_REFERENCE = 0x01
TYPE_ATTRIBUTE = 0x02
TYPE_STRING = 0x03
TYPE_FLOAT = 0x04
TYPE_DIMENSION = 0x05
TYPE_FRACTION = 0x06
TYPE_INT_DEC = 0x10
TYPE_INT_HEX = 0x11
TYPE_INT_BOOLEAN = 0x12


# The framework's own attributes carry no name in the string pool, only a
# resource id. These are the ones a manifest actually needs.
SYSTEM_ATTRS = {
    0x01010000: "theme", 0x01010001: "label", 0x01010002: "icon",
    0x01010003: "name", 0x01010006: "permission", 0x01010010: "exported",
    0x01010018: "authorities", 0x0101001e: "process",
    0x01010020: "enabled", 0x01010021: "launchMode",
    0x0101021b: "versionCode", 0x0101021c: "versionName",
    0x0101026f: "required", 0x01010270: "installLocation",
    0x010102b2: "windowSoftInputMode", 0x01010271: "hardwareAccelerated",
    0x010103a8: "supportsRtl", 0x0101055f: "roundIcon",
    0x01010572: "appComponentFactory", 0x0101001d: "value",
    0x01010024: "resource", 0x0101000d: "screenOrientation",
    0x01010455: "documentLaunchMode", 0x0101054c: "directBootAware",
    0x01010440: "compileSdkVersion", 0x0101020c: "minSdkVersion",
    0x01010270: "installLocation", 0x01010204: "targetSdkVersion",
}


DIMENSION_UNITS = ("px", "dp", "sp", "pt", "in", "mm")
FRACTION_UNITS = ("%", "%p")
RADIX_SHIFT = (0.0, 7.0, 15.0, 23.0)


def format_complex(value: int, data_type: int) -> str:
    """Android packs dimensions as mantissa + radix + unit in one word."""
    mantissa = value >> 8
    radix = (value >> 4) & 0x3
    unit = value & 0xF
    number = float(mantissa) / (1 << int(RADIX_SHIFT[radix])) if radix else float(mantissa)
    if data_type == TYPE_FRACTION:
        number *= 100.0
        suffix = FRACTION_UNITS[unit] if unit < len(FRACTION_UNITS) else "?"
    else:
        suffix = DIMENSION_UNITS[unit] if unit < len(DIMENSION_UNITS) else "?"
    text = f"{number:.3f}".rstrip("0").rstrip(".")
    return text + suffix


def _u16(data: bytes, off: int) -> int:
    return struct.unpack_from("<H", data, off)[0]


def _u32(data: bytes, off: int) -> int:
    return struct.unpack_from("<I", data, off)[0]


class StringPool:
    """RES_STRING_POOL chunk."""

    def __init__(self, data: bytes, off: int) -> None:
        self.strings: list[str] = []
        chunk_size = _u32(data, off + 4)
        count = _u32(data, off + 8)
        flags = _u32(data, off + 16)
        strings_start = _u32(data, off + 20)
        utf8 = bool(flags & UTF8_FLAG)
        offsets_at = off + 28
        base = off + strings_start
        end = off + chunk_size

        for i in range(count):
            try:
                rel = _u32(data, offsets_at + i * 4)
            except struct.error:
                break
            at = base + rel
            if at >= end:
                self.strings.append("")
                continue
            self.strings.append(self._read(data, at, utf8, end))

    @staticmethod
    def _read(data: bytes, at: int, utf8: bool, end: int) -> str:
        try:
            if utf8:
                n, at = StringPool._len8(data, at)      # utf16 length (unused)
                n, at = StringPool._len8(data, at)      # byte length
                return data[at:at + n].decode("utf-8", "replace")
            n, at = StringPool._len16(data, at)
            return data[at:at + n * 2].decode("utf-16-le", "replace")
        except Exception:
            return ""

    @staticmethod
    def _len8(data: bytes, at: int) -> tuple[int, int]:
        value = data[at]
        at += 1
        if value & 0x80:
            value = ((value & 0x7F) << 8) | data[at]
            at += 1
        return value, at

    @staticmethod
    def _len16(data: bytes, at: int) -> tuple[int, int]:
        value = _u16(data, at)
        at += 2
        if value & 0x8000:
            value = ((value & 0x7FFF) << 16) | _u16(data, at)
            at += 2
        return value, at

    def get(self, index: int) -> str:
        if 0 <= index < len(self.strings):
            return self.strings[index]
        return ""


@dataclass
class Node:
    tag: str
    attrs: dict[str, Any] = field(default_factory=dict)
    children: list["Node"] = field(default_factory=list)

    def walk(self) -> Iterator["Node"]:
        yield self
        for child in self.children:
            yield from child.walk()


class BinaryXml:
    """Parses a compiled AndroidManifest.xml / res/**.xml into Nodes."""

    def __init__(self, data: bytes) -> None:
        self.pool: StringPool | None = None
        self.resource_map: list[int] = []
        self.root: Node | None = None
        self._parse(data)

    def _parse(self, data: bytes) -> None:
        if len(data) < 8 or _u16(data, 0) != RES_XML:
            raise ValueError("not a binary XML file")
        off = _u16(data, 2)          # header size
        total = _u32(data, 4)
        stack: list[Node] = []

        while off + 8 <= min(total, len(data)):
            kind = _u16(data, off)
            header_size = _u16(data, off + 2)
            size = _u32(data, off + 4)
            if size <= 0:
                break

            if kind == RES_STRING_POOL:
                self.pool = StringPool(data, off)
            elif kind == RES_XML_RESOURCE_MAP:
                count = (size - header_size) // 4
                self.resource_map = [
                    _u32(data, off + header_size + i * 4) for i in range(count)
                ]
            elif kind == RES_XML_START_ELEMENT:
                node = self._element(data, off, header_size)
                if stack:
                    stack[-1].children.append(node)
                elif self.root is None:
                    self.root = node
                stack.append(node)
            elif kind == RES_XML_END_ELEMENT:
                if stack:
                    stack.pop()
            off += size

    def _element(self, data: bytes, off: int, header_size: int) -> Node:
        body = off + header_size
        name_index = _u32(data, body + 4)
        attr_start = _u16(data, body + 8)
        attr_size = _u16(data, body + 10)
        attr_count = _u16(data, body + 12)
        tag = self._string(name_index)
        node = Node(tag=tag)

        at = body + attr_start
        for _ in range(attr_count):
            ns_index = _u32(data, at)
            attr_name = _u32(data, at + 4)
            raw_value = _u32(data, at + 8)
            data_type = data[at + 15]
            value = _u32(data, at + 16)
            name = self._string(attr_name)
            if not name and attr_name < len(self.resource_map):
                res_id = self.resource_map[attr_name]
                name = SYSTEM_ATTRS.get(res_id, f"attr_0x{res_id:08x}")
            prefix = "android:" if "android" in self._string(ns_index) else ""
            node.attrs[prefix + name] = self._value(raw_value, data_type, value)
            at += attr_size
        return node

    def _string(self, index: int) -> str:
        if self.pool is None or index == 0xFFFFFFFF:
            return ""
        return self.pool.get(index)

    def _value(self, raw: int, data_type: int, value: int) -> Any:
        if raw != 0xFFFFFFFF:
            text = self._string(raw)
            if text:
                return text
        if data_type == TYPE_STRING:
            return self._string(value)
        if data_type == TYPE_REFERENCE:
            return f"@0x{value:08x}"
        if data_type == TYPE_ATTRIBUTE:
            return f"?0x{value:08x}"
        if data_type in (TYPE_DIMENSION, TYPE_FRACTION):
            return format_complex(value, data_type)
        if data_type == TYPE_INT_BOOLEAN:
            return bool(value)
        if data_type in (TYPE_INT_DEC, TYPE_INT_HEX):
            return value if value < 0x80000000 else value - 0x100000000
        if data_type == TYPE_NULL:
            return None
        return value


class Arsc:
    """resources.arsc: maps resource ids to their type, name and value."""

    def __init__(self, data: bytes) -> None:
        self.entries: dict[int, dict[str, Any]] = {}
        self.by_name: dict[str, int] = {}
        self._parse(data)

    def _parse(self, data: bytes) -> None:
        if _u16(data, 0) != RES_TABLE:
            raise ValueError("not a resources.arsc")
        header_size = _u16(data, 2)
        package_count = _u32(data, 8)
        off = header_size
        global_pool: StringPool | None = None

        for _ in range(package_count + 1):
            if off + 8 > len(data):
                break
            kind = _u16(data, off)
            size = _u32(data, off + 4)
            if size <= 0:
                break
            if kind == RES_STRING_POOL and global_pool is None:
                global_pool = StringPool(data, off)
            elif kind == RES_TABLE_PACKAGE:
                self._package(data, off, global_pool)
            off += size

    def _package(self, data: bytes, off: int, global_pool: StringPool | None) -> None:
        header_size = _u16(data, off + 2)
        size = _u32(data, off + 4)
        package_id = _u32(data, off + 8)
        type_strings = _u32(data, off + 268)
        key_strings = _u32(data, off + 276)

        type_pool = StringPool(data, off + type_strings) if type_strings else None
        key_pool = StringPool(data, off + key_strings) if key_strings else None

        at = off + header_size
        end = off + size
        while at + 8 <= min(end, len(data)):
            kind = _u16(data, at)
            chunk_size = _u32(data, at + 4)
            if chunk_size <= 0:
                break
            if kind == RES_TABLE_TYPE:
                self._type(data, at, package_id, type_pool, key_pool, global_pool)
            at += chunk_size

    def _type(self, data: bytes, off: int, package_id: int,
              type_pool: StringPool | None, key_pool: StringPool | None,
              global_pool: StringPool | None) -> None:
        header_size = _u16(data, off + 2)
        type_id = data[off + 8]
        entry_count = _u32(data, off + 12)
        entries_start = _u32(data, off + 16)
        config_size = _u32(data, off + 20)
        # Locale lives in the config block: bytes 8..12 hold language/country.
        language = data[off + 20 + 8:off + 20 + 10].decode("ascii", "replace").strip("\x00")
        offsets_at = off + header_size

        type_name = type_pool.get(type_id - 1) if type_pool else str(type_id)
        for i in range(entry_count):
            try:
                rel = _u32(data, offsets_at + i * 4)
            except struct.error:
                break
            if rel == 0xFFFFFFFF:
                continue
            at = off + entries_start + rel
            if at + 8 > len(data):
                continue
            entry_size = _u16(data, at)
            flags = _u16(data, at + 2)
            key_index = _u32(data, at + 4)
            name = key_pool.get(key_index) if key_pool else ""
            res_id = (package_id << 24) | (type_id << 16) | i

            value: Any = None
            if flags & 0x0001:                # a bag: a style, an array, an attr
                value = self._bag(data, at, entry_size, global_pool)
            else:
                value_at = at + entry_size
                if value_at + 8 <= len(data):
                    data_type = data[value_at + 3]
                    raw = _u32(data, value_at + 4)
                    if data_type == TYPE_STRING and global_pool is not None:
                        value = global_pool.get(raw)
                    elif data_type == TYPE_REFERENCE:
                        value = f"@0x{raw:08x}"
                    elif data_type in (TYPE_DIMENSION, TYPE_FRACTION):
                        value = format_complex(raw, data_type)
                    else:
                        value = raw

            record = self.entries.setdefault(
                res_id, {"type": type_name, "name": name, "values": {}}
            )
            record["values"][language or "default"] = value
            if name:
                self.by_name[f"{type_name}/{name}"] = res_id

    def _bag(self, data: bytes, at: int, entry_size: int,
             global_pool: StringPool | None) -> dict[str, Any]:
        """Read a bag entry: parent style plus its attribute/value pairs."""
        out: dict[str, Any] = {}
        try:
            parent = _u32(data, at + 8)
            count = _u32(data, at + 12)
        except struct.error:
            return out
        if parent:
            out["__parent__"] = f"@0x{parent:08x}"
        item = at + entry_size
        for _ in range(min(count, 128)):
            if item + 12 > len(data):
                break
            name = _u32(data, item)
            data_type = data[item + 7]
            raw = _u32(data, item + 8)
            if data_type == TYPE_STRING and global_pool is not None:
                value: Any = global_pool.get(raw)
            elif data_type == TYPE_REFERENCE:
                value = f"@0x{raw:08x}"
            elif data_type in (TYPE_DIMENSION, TYPE_FRACTION):
                value = format_complex(raw, data_type)
            else:
                value = raw
            out[f"0x{name:08x}"] = value
            item += 12
        return out

    def lookup(self, res_id: int) -> dict[str, Any] | None:
        return self.entries.get(res_id)

    def text(self, res_id: int, language: str = "default") -> str | None:
        record = self.entries.get(res_id)
        if not record:
            return None
        values = record["values"]
        for key in (language, "default", *values):
            if key in values and isinstance(values[key], str):
                return values[key]
        return None
