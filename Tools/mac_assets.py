"""Stage only macOS runtime resources, without changing source assets."""
from pathlib import Path
import shutil
import struct
import sys
import zlib

from pack_web import bundle

ROOT = Path(__file__).resolve().parents[1]
PNG = b"\x89PNG\r\n\x1a\n"


def repack_png(data):
    # The IDAT chunks share one zlib stream. Keep the filtered scanlines and
    # every other chunk (including colour profile and EXIF) byte-for-byte.
    pos = len(PNG)
    start = end = None
    parts = []
    while pos < len(data):
        size, tag = struct.unpack_from(">I4s", data, pos)
        after = pos + 12 + size
        if after > len(data):
            raise ValueError("Truncated PNG chunk in application icon")
        crc, = struct.unpack_from(">I", data, after - 4)
        if zlib.crc32(data[pos + 4:after - 4]) != crc:
            raise ValueError("Invalid PNG chunk in application icon")
        if tag == b"IDAT":
            if start is None:
                start = pos
            elif pos != end:
                raise ValueError("Non-contiguous PNG data")
            parts.append(data[pos + 8:after - 4])
            end = after
        pos = after
    if not parts:
        raise ValueError("Missing PNG data")
    packed = zlib.compress(zlib.decompress(b"".join(parts)), level=7)
    body = b"IDAT" + packed
    chunk = struct.pack(">I", len(packed)) + body + struct.pack(">I", zlib.crc32(body))
    return data[:start] + chunk + data[end:] if len(chunk) < end - start else data


def pack_icon(data):
    if data[:8] != struct.pack(">4sI", b"icns", len(data)):
        raise ValueError("Invalid ICNS header")
    pos, items, seen = 8, bytearray(), {}
    while pos < len(data):
        tag, size = struct.unpack_from(">4sI", data, pos)
        if size < 8 or pos + size > len(data):
            raise ValueError("Invalid ICNS item")
        payload = data[pos + 8:pos + size]
        pos += size
        if payload.startswith(PNG):
            # Retina and standard slots can share an identical PNG.
            if payload not in seen:
                seen[payload] = repack_png(payload)
            payload = seen[payload]
        items.extend(struct.pack(">4sI", tag, 8 + len(payload)))
        items.extend(payload)
    return struct.pack(">4sI", b"icns", 8 + len(items)) + items


def build_assets(target):
    if sys.version_info < (3, 11):
        raise SystemExit("The Hivemind requires Python 3.11+")
    engine = ROOT / "Engine"
    paths = [engine / "CagePlugin/plugin.json", engine / "CagePlugin/server.py",
             engine / "Handbook/hivemind-supervisor/SKILL.md",
             *engine.glob("*.py"), *engine.glob("Handbook/*.md")]
    # wincli and winjob are shared by the macOS Codex and DSH adapters.
    # The Mac read-only CLI shares the verified wire format with Windows.
    paths.extend(engine.glob("adapters/*.py"))
    for source in paths:
        dest = target / source.relative_to(ROOT)
        dest.parent.mkdir(exist_ok=True, parents=True)
        shutil.copy(source, dest)
    (target / "Web").mkdir(exist_ok=True)
    (target / "Web/index.html").write_text(bundle(ROOT / "Web"), encoding="utf8")
    (target / "python.txt").write_text(sys.executable + "\n", encoding="utf8")
    icon = ROOT / "Assets/SwarmStudio.icns"
    (target / icon.name).write_bytes(pack_icon(icon.read_bytes()))


if __name__ == "__main__":
    build_assets(Path(sys.argv[1]))
