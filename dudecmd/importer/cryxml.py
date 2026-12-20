"""CryEngine binary XML (CryXmlB) to ElementTree.

Layout after the 8-byte ``CryXmlB\\0`` signature (all little-endian u32):
file length, node table offset, node count, attribute table offset, attribute count,
child table offset, child count, string data offset, string data size.

Node (28 bytes): tag string offset, content string offset, attribute count (u16),
child count (u16), parent index, first attribute index, first child index, reserved.
Attribute (8 bytes): key string offset, value string offset.
Child table: u32 node indices. Strings are NUL-terminated UTF-8 in the string block.
"""

from __future__ import annotations

import struct
import xml.etree.ElementTree as ET

SIGNATURE = b"CryXmlB\x00"


class CryXmlError(Exception):
    pass


def is_cryxml(data: bytes) -> bool:
    return data[:8] == SIGNATURE


def parse(data: bytes) -> ET.Element:
    """Parse CryXmlB or plain XML into an Element."""
    if is_cryxml(data):
        return _parse_binary(data)
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise CryXmlError(f"Not CryXmlB and not valid XML: {exc}") from exc


def _parse_binary(data: bytes) -> ET.Element:
    if len(data) < 44:
        raise CryXmlError("CryXmlB header is truncated.")
    (
        _length,
        node_off,
        node_count,
        attr_off,
        attr_count,
        child_off,
        child_count,
        str_off,
        str_size,
    ) = struct.unpack_from("<9I", data, 8)
    if node_count == 0:
        raise CryXmlError("CryXmlB has no nodes.")
    if str_off + str_size > len(data):
        raise CryXmlError("CryXmlB string table is out of range.")

    strings = data[str_off : str_off + str_size]
    cache: dict[int, str] = {}

    def s(offset: int) -> str:
        v = cache.get(offset)
        if v is None:
            end = strings.find(b"\x00", offset)
            if end < 0:
                end = len(strings)
            v = strings[offset:end].decode("utf-8", "replace")
            cache[offset] = v
        return v

    attrs = [struct.unpack_from("<II", data, attr_off + 8 * i) for i in range(attr_count)]
    children = struct.unpack_from(f"<{child_count}I", data, child_off)

    nodes = []
    elements: list[ET.Element] = []
    for i in range(node_count):
        tag, content, n_attr, n_child, parent, first_attr, first_child, _ = struct.unpack_from(
            "<IIHHiIII", data, node_off + 28 * i
        )
        el = ET.Element(s(tag))
        for k, v in attrs[first_attr : first_attr + n_attr]:
            el.set(s(k), s(v))
        text = s(content)
        if text:
            el.text = text
        nodes.append((n_child, first_child))
        elements.append(el)

    for el, (n_child, first_child) in zip(elements, nodes, strict=True):
        for idx in children[first_child : first_child + n_child]:
            el.append(elements[idx])
    return elements[0]


def build(root: ET.Element) -> bytes:
    """Encode an Element as CryXmlB. Used by tests to make hand-made samples."""
    order: list[ET.Element] = []
    parents: dict[int, int] = {}

    def walk(el: ET.Element, parent: int) -> None:
        idx = len(order)
        order.append(el)
        parents[idx] = parent
        for c in el:
            walk(c, idx)

    walk(root, -1)
    index = {id(el): i for i, el in enumerate(order)}

    strings = bytearray()
    offsets: dict[str, int] = {}

    def so(text: str) -> int:
        if text not in offsets:
            offsets[text] = len(strings)
            strings.extend(text.encode("utf-8") + b"\x00")
        return offsets[text]

    so("")
    node_bytes = bytearray()
    attr_bytes = bytearray()
    child_bytes = bytearray()
    attr_i = 0
    child_i = 0
    # Children of each node must be contiguous in the child table.
    for i, el in enumerate(order):
        kids = list(el)
        node_bytes += struct.pack(
            "<IIHHiIII",
            so(el.tag),
            so(el.text or ""),
            len(el.attrib),
            len(kids),
            parents[i],
            attr_i,
            child_i,
            0,
        )
        for k, v in el.attrib.items():
            attr_bytes += struct.pack("<II", so(k), so(v))
        attr_i += len(el.attrib)
        for c in kids:
            child_bytes += struct.pack("<I", index[id(c)])
        child_i += len(kids)

    header_size = 8 + 9 * 4
    node_off = header_size
    child_off = node_off + len(node_bytes)
    attr_off = child_off + len(child_bytes)
    str_off = attr_off + len(attr_bytes)
    total = str_off + len(strings)
    header = SIGNATURE + struct.pack(
        "<9I",
        total,
        node_off,
        len(order),
        attr_off,
        attr_i,
        child_off,
        child_i,
        str_off,
        len(strings),
    )
    return bytes(header + node_bytes + child_bytes + attr_bytes + strings)
