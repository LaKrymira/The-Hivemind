"""Verify staged macOS resources independently from a developer's installed app."""
from io import BytesIO
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]


class MacPackage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.resources = Path(tmp.name) / "Resources"
        subprocess.run([sys.executable, "-B", ROOT / "Tools/mac_assets.py", cls.resources], check=True)

    def test_runtime_files_only(self):
        engine = ROOT / "Engine"
        expected = {p.relative_to(engine) for pattern in ("*.py", "Handbook/*.md", "adapters/*.py")
                    for p in engine.glob(pattern)}
        self.assertIn(Path("adapters/gravity_readonly.py"), expected)
        self.assertIn(Path("adapters/gravity_windows.py"), expected)
        expected.update(map(Path, ("Handbook/hivemind-supervisor/SKILL.md",
                                   "CagePlugin/plugin.json", "CagePlugin/server.py")))
        staged = self.resources / "Engine"
        self.assertEqual({p.relative_to(staged) for p in staged.rglob("*") if p.is_file()}, expected)
        for path in expected:
            self.assertEqual((staged / path).read_bytes(), (engine / path).read_bytes(), str(path))
        self.assertEqual((self.resources / "python.txt").read_text(encoding="utf8").strip(), sys.executable)
        self.assertIn("script-src 'sha256-", (self.resources / "Web/index.html").read_text(encoding="utf8"))

    @unittest.skipUnless(sys.platform == "darwin", "macOS provider selection")
    def test_load_mac_providers_without_source_tree(self):
        subprocess.run([sys.executable, "-I", "-B", "-c", """
import sys
from types import SimpleNamespace
sys.path.insert(0, "Engine")
from studio import Studio
app = SimpleNamespace(modules={})
for name in ("gravity", "cage", "codex", "local", "dsh"):
    assert Studio.module(app, name).__name__ == "adapters." + name
"""], cwd=self.resources, check=True)

    def icon_entries(self, data):
        stream = BytesIO(data)
        self.assertEqual(struct.unpack(">4sI", stream.read(8)), (b"icns", len(data)))
        while header := stream.read(8):
            name, length = struct.unpack(">4sI", header)
            self.assertGreaterEqual(length, 8)
            payload = stream.read(length - 8)
            self.assertEqual(len(payload), length - 8)
            if not payload.startswith(b"\x89PNG\r\n\x1a\n"):
                yield name, payload
                continue
            png = BytesIO(payload[8:])
            metadata, compressed = [], bytearray()
            while chunk := png.read(8):
                count, kind = struct.unpack(">I4s", chunk)
                body = png.read(count)
                self.assertEqual(png.read(4), struct.pack(">I", zlib.crc32(kind + body)))
                if kind == b"IDAT":
                    compressed.extend(body)
                else:
                    metadata.append((kind, body))
            yield name, metadata, zlib.decompress(compressed)

    def test_all_icon_slots_and_filtered_scanlines_are_lossless(self):
        source = (ROOT / "Assets/SwarmStudio.icns").read_bytes()
        packed = (self.resources / "SwarmStudio.icns").read_bytes()
        self.assertLess(len(packed), len(source))
        for original, result in zip(self.icon_entries(source), self.icon_entries(packed), strict=True):
            self.assertEqual(result, original, original[0])
