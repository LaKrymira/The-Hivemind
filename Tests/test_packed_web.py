"""The same document is used in the desktop bundle and offline WebKit tests."""
import base64
import hashlib
import importlib.util
from pathlib import Path
import re
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("pack_web",ROOT / "Tools/pack_web.py")
pack_web = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pack_web)


class TestLocalPage(unittest.TestCase):
    def test_pack_all_static_assets_with_exact_policy(self):
        folder = ROOT / 'Web'
        doc = pack_web.bundle(folder)
        self.assertNotIn('<script src=',doc)
        self.assertNotIn('<link ',doc)
        self.assertIn("default-src 'none'",doc)
        expected = {"'sha256-" + base64.b64encode(hashlib.sha256(content.encode()).digest()).decode() + "'"
                    for content in re.findall(r'<script>(.*?)</script>',doc,re.S)}
        self.assertEqual(len(expected),len(list(folder.glob("*.js"))))
        self.assertEqual(doc.count("<style>"), len(list(folder.glob("*.css"))))
        self.assertEqual(set(re.search('script-src ([^;]+);',doc)[1].split()),expected)
        self.assertTrue(doc.index('function messageMarkdown') < doc.index('function chatItem'))

    def test_invalid_assets_fail_before_packaging(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            page = path/"index.html"
            for asset in ('https://example.invalid/other.js','../other.js','app.js'):
                with self.subTest(asset=asset):
                    page.write_text(f"""script-src 'self';<script src="{asset}"></script>""")
                    (path/"app.js").write_text('const example="</script>";')
                    with self.assertRaises(ValueError):
                        pack_web.bundle(path)

