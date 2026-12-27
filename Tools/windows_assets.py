"""Build the offline WinForms assets and a standard Explorer-compatible ZIP."""
import argparse
from pathlib import Path
import struct
import zipfile
from pack_web import bundle

ROOT = Path(__file__).resolve().parents[1]


def icon(data):
    # Both file formats support PNG. Preserve the original artwork byte-for-byte.
    if data[:4] != b"icns":
        raise ValueError("Expected the bundled icon")
    pos, images = 8, {}
    while pos + 8 <= len(data):
        size = struct.unpack_from(">I", data, pos + 4)[0]
        if size < 8 or pos + size > len(data):
            raise ValueError("Invalid ICNS item")
        image = data[pos + 8:pos + size]
        pos += size
        if image.startswith(b"\x89PNG\r\n\x1a\n"):
            width, height = struct.unpack_from(">II", image, 16)
            if width == height and 0 < width <= 256:
                images[width] = image
    if not {32, 256} <= images.keys():
        raise ValueError("Missing required icon sizes")
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    payload = bytearray()
    for side, png in sorted(images.items()):
        header += struct.pack("<BBBBHHII", side % 256, side % 256, 0, 0, 1, 32, len(png), offset)
        payload.extend(png)
        offset += len(png)
    return header + payload


def build_assets(target):
    target.mkdir(exist_ok=True, parents=True)
    (target / "index.html").write_bytes(bundle(ROOT / "Web").encode("utf-8"))
    (target / "Hivemind.ico").write_bytes(icon((ROOT / "Assets/SwarmStudio.icns").read_bytes()))


def package(source, target):
    if not source.is_dir():
        raise NotADirectoryError(source)
    with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(source.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(source.parent).as_posix())
    with zipfile.ZipFile(target) as archive:
        if not archive.namelist() or archive.testzip() is not None:
            raise zipfile.BadZipFile("Empty or corrupt Windows package")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path, nargs="?", default=ROOT / "build/windows/assets")
    parser.add_argument("--zip-dir", type=Path)
    args = parser.parse_args()
    if args.zip_dir:
        package(args.zip_dir, args.target)
    else:
        build_assets(args.target)
