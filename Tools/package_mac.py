"""Package a signed Apple Silicon build beside the app. Never modify the app."""
import argparse
import hashlib
from io import BytesIO
import os
from pathlib import Path
import plistlib
import re
import stat
import subprocess
import tempfile
import zipfile

from mac_assets import pack_icon
from pack_web import bundle

ROOT = Path(__file__).resolve().parents[1]
APP = "The Hivemind.app"
EXE = "Contents/MacOS/The Hivemind"
PYTHON = "Contents/Resources/python.txt"
SIGNATURE = "Contents/_CodeSignature/CodeResources"

# Keep this list independent of the build's globs. A local helper dropped into
# Engine must not become part of a public release merely because it ends in .py.
MODULES = """approval_tree assistants attachments automatic balance budget canvas change_set common connection delegation downloads fairness governance handbook history https_client main metering onboarding packages preferences
             progress project relay roster sources studio supervisor updates usage winpaths workflow workload""".split()
ADAPTERS = """__init__ cage cage_models cage_presence codex counter_samples desktop_link dsh file_events gravity
              gravity_binding gravity_events gravity_quota gravity_ready gravity_sidecar
              gravity_readonly gravity_usage gravity_windows local status_watch wincli winjob""".split()
ENGINE = [*(f"{name}.py" for name in MODULES), *(f"adapters/{name}.py" for name in ADAPTERS),
          *(f"Handbook/{name}.md" for name in ("Models", "king", "liaison", "review", "router", "worker", "novice")),
          "Handbook/hivemind-supervisor/SKILL.md", "CagePlugin/plugin.json", "CagePlugin/server.py"]


def source_files():
    files = {f"Contents/Resources/Engine/{name}": (ROOT / "Engine" / name).read_bytes()
             for name in ENGINE}
    files["Contents/Info.plist"] = (ROOT / "Info.plist").read_bytes()
    files["Contents/Resources/Web/index.html"] = bundle(ROOT / "Web").encode("utf8")
    files["Contents/Resources/SwarmStudio.icns"] = pack_icon((ROOT / "Assets/SwarmStudio.icns").read_bytes())
    # Generated locally. Validate their content and the complete signature separately.
    files.update({EXE: None, SIGNATURE: None, PYTHON: None})
    return files


def read_bundle(app, expected):
    if app.name != APP or not stat.S_ISDIR(app.lstat().st_mode):
        raise ValueError(f"Expected a real {APP} directory")
    dirs = {str(d) for name in expected for d in Path(name).parents}
    files = {}
    for path in app.rglob("*"):
        name = path.relative_to(app).as_posix()
        info = path.lstat()
        if name in dirs and stat.S_ISDIR(info.st_mode):
            continue
        if name not in expected or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError(f"Unexpected bundle entry {name}")
        # A private build may use umask 077. Only the owner needs execute
        # access here. The release entry gets standard application permissions.
        mode_ok = info.st_mode & stat.S_IXUSR if name == EXE else not info.st_mode & 0o111
        if not mode_ok or info.st_mode & 0o7000:
            raise ValueError(f"Unexpected permissions on {name}")
        data = path.read_bytes()
        if expected[name] is not None and data != expected[name]:
            raise ValueError(f"Content mismatch in {name}")
        files[name] = data
    missing = expected.keys() - files.keys()
    if missing:
        raise ValueError(f"Missing bundle entry {min(missing)}")
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", "--deep", app], check=True)
    return files


def release_version(app, files):
    meta = plistlib.loads(files["Contents/Info.plist"])
    version = meta.get("CFBundleShortVersionString")
    if (meta.get("CFBundleIdentifier") != "local.swarmstudio.mac"
            or meta.get("CFBundleExecutable") != "The Hivemind"
            or meta.get("CFBundlePackageType") != "APPL"
            or not re.fullmatch(r"[1-9][0-9]*", str(meta.get("CFBundleVersion")))
            or not isinstance(version, str)
            or not re.fullmatch(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}", version)):
        raise ValueError("Invalid app identity or version")
    if subprocess.check_output(["/usr/bin/lipo", "-archs", app / EXE]).strip() != b"arm64":
        raise ValueError("Expected an arm64 application")
    # Editing python.txt to hide a local interpreter path would break the signature.
    if not re.fullmatch(rb"(?:/Library/Frameworks/Python\.framework/Versions/3\.(?:1[1-9]|[2-9][0-9])"
                        rb"|/(?:opt/homebrew|usr/local)(?:/opt/python@3\.[0-9]+)?)/bin/python3(?:\.[0-9]+)?\n",
                        files[PYTHON]):
        raise ValueError("Rebuild with a system-wide Python 3.11+ interpreter")
    prefixes = ("/Users/", "/tmp/", "/var/folders/", "/Volumes/", str(ROOT), str(app.parent))
    private = [p.encode(enc) for p in prefixes if p != "/" for enc in ("utf8", "utf-16-le", "utf-16-be")]
    for name, data in files.items():
        if any(marker in data for marker in private):
            raise ValueError(f"Local build path found in {name}")
    return version


def archive_bytes(files):
    # Supply all metadata ourselves. Never include Finder attributes, local
    # timestamps, extended ZIP fields or paths outside the one application.
    entries = {f"{APP}/{name}": data for name, data in files.items()}
    entries.update({f"{parent}/": b"" for name in tuple(entries) for parent in Path(name).parents
                    if parent != Path(".")})
    store = set()
    while True:
        output = BytesIO()
        with zipfile.ZipFile(output, "w") as archive:
            for name, data in sorted(entries.items()):
                item = zipfile.ZipInfo(name, date_time=(2001, 1, 1, 0, 0, 0))
                item.create_system = 3
                mode = 0o100755 if name == f"{APP}/{EXE}" else 0o100644
                item.external_attr = (0o40755 << 16 | 0x10) if item.is_dir() else mode << 16
                method = zipfile.ZIP_DEFLATED if data and name not in store else zipfile.ZIP_STORED
                archive.writestr(item, data, compress_type=method, compresslevel=9)
        expanded = {i.filename for i in archive.infolist() if i.compress_size > i.file_size}
        if not expanded:
            break
        store.update(expanded)
    if output.tell() >= sum(map(len, files.values())):
        raise ValueError("ZIP exceeds the original bundle size")
    return output.getvalue()


def matches(path, data):
    info = path.lstat()
    return (stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            and info.st_size == len(data) and path.read_bytes() == data)


def package(app):
    app = app.absolute()
    if app.parent.is_symlink():
        raise ValueError("Refusing to publish through a directory link")
    files = read_bundle(app, source_files())
    version = release_version(app, files)
    target = app.parent / f"The-Hivemind-{version}-macos-arm64.zip"
    check = target.with_suffix(".zip.sha256")
    data = archive_bytes(files)
    digest = hashlib.sha256(data).hexdigest()
    checksum = f"{digest}  {target.name}\n".encode("ascii")
    if os.path.lexists(target) or os.path.lexists(check):
        if (os.path.lexists(target) and os.path.lexists(check)
                and matches(target, data) and matches(check, checksum)):
            return target, digest, "Reused"
        raise FileExistsError(f"Conflicting or incomplete release pair for {target.name}")

    with tempfile.TemporaryDirectory(dir=app.parent, prefix=".package-") as tmp:
        stage = Path(tmp)
        archive, sidecar = stage / target.name, stage / check.name
        archive.write_bytes(data)
        sidecar.write_bytes(checksum)
        extracted = stage / "extracted"
        subprocess.run(["/usr/bin/ditto", "-x", "-k", archive, extracted], check=True)
        if list(extracted.iterdir()) != [extracted / APP]:
            raise ValueError("Unexpected top-level archive entries")
        read_bundle(extracted / APP, files)
        # Both links are exclusive. Never replace a file created by another run.
        os.link(archive, target)
        try:
            os.link(sidecar, check)
        except BaseException:
            if os.path.lexists(target) and os.path.samestat(target.lstat(), archive.stat()):
                target.unlink()
            raise
    return target, digest, "Created"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", nargs="?", type=Path, default=ROOT / "build" / APP)
    try:
        path, sha, action = package(parser.parse_args().app)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Packaging failed. {exc}\n")
    print(f"{action} {path.name} and {path.name}.sha256 ({path.stat().st_size} bytes)\nSHA-256 {sha}")
