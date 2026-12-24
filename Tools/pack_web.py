"""Package the app's own static interface as one offline WKWebView document."""
import base64
import hashlib
from pathlib import Path
import re
import sys


def bundle(folder):
    folder = Path(folder)
    markup = (folder / "index.html").read_text(encoding="utf8")
    codes = []
    seen = set()

    def embed(match):
        name = match[1] or match[2]
        if name in seen:
            raise ValueError("Repeated UI asset " + name)
        seen.add(name)
        value = (folder / name).read_text(encoding="utf8")
        if match[1]:
            if "</style" in value.lower():
                raise ValueError("Unexpected style ending " + name)
            return "<style>" + value + "</style>"
        if "</script" in value.lower():
            raise ValueError("Unexpected script ending " + name)
        digest = base64.b64encode(hashlib.sha256(value.encode()).digest()).decode()
        codes.append("'sha256-" + digest + "'")
        return "<script>" + value + "</script>"

    doc = re.sub(r'<link rel="stylesheet" href="([\w.-]+\.css)">|'
                 r'<script src="([\w.-]+\.js)"></script>', embed, markup)
    if not codes or doc.count("script-src 'self'") != 1 or "<script src=" in doc or "<link " in doc:
        raise ValueError("Expected only local scripts, styles and one script policy")
    return doc.replace("script-src 'self'", "script-src " + " ".join(codes), 1)


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.parent.mkdir(exist_ok=True, parents=True)
    out.write_text(bundle(Path(__file__).resolve().parents[1] / "Web"), encoding="utf8")
