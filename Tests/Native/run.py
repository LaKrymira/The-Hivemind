"""Run a disposable macOS AppKit + WebKit integration test. No provider executables."""
import os
from pathlib import Path
import platform
import plistlib
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def compile_test(stage, bundle_id):
    name = 'SwarmNativeCheck'
    app = stage / (name + '.app') / 'Contents'
    resources = app / 'Resources'
    engine = resources / 'Engine'
    (app / 'MacOS').mkdir(parents=True)
    (engine / 'adapters').mkdir(parents=True)
    plist = plistlib.loads((ROOT / 'Info.plist').read_bytes())
    plist.update(CFBundleIdentifier=bundle_id,
                 CFBundleName=name, CFBundleDisplayName=name, CFBundleExecutable=name,
                 LSBackgroundOnly=True)
    plist.pop('CFBundleIconFile', None)
    (app / 'Info.plist').write_bytes(plistlib.dumps(plist))
    (resources / 'python.txt').write_text(sys.executable + '\n')
    subprocess.run([sys.executable, '-B', ROOT/'Tools/pack_web.py', resources/'Web/index.html'], check=True)
    for path in (ROOT / 'Engine').glob('*.py'):
        shutil.copyfile(path, engine / path.name)
    # Stub the only update transport in the disposable engine, not the
    # controller. Test the native version, cache and UI without external I/O.
    with (engine / 'updates.py').open('a', encoding='utf8') as fixture:
        fixture.write("""
import hashlib
import io
import packages
import zipfile
def fixture_archive():
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("The Hivemind.app/Contents/Info.plist", "local verification only")
    return stream.getvalue()

_fixture = fixture_archive()
def _offline_package(item, cancel):
    yield _fixture
packages._chunks = _offline_package

async def read_github(etag):
    version = "9.8.8" if etag else "9.8.7"
    return version, '"native-fixture"', dict(name=f"The-Hivemind-{version}-macos-arm64.zip",
        size=len(_fixture), sha256=hashlib.sha256(_fixture).hexdigest())
""")
    shutil.copytree(ROOT / 'Engine' / 'Handbook', engine / 'Handbook')
    # Build the disposable package from scratch. Never include the real providers.
    (engine / 'adapters' / '__init__.py').touch()
    shutil.copyfile(ROOT / 'Engine/adapters/file_events.py', engine / 'adapters/file_events.py')
    for extra in ("local", "dsh", "wincli", "winjob"):
        shutil.copyfile(ROOT/'Engine/adapters'/(extra+'.py'), engine/'adapters'/(extra+'.py'))
    for provider in ('codex', 'gravity', 'cage'):
        shutil.copyfile(HERE / 'provider.py', engine / 'adapters' / (provider + '.py'))
    shutil.copyfile(ROOT / 'Engine' / 'CagePlugin' / 'server.py', resources / 'server.py')
    for support in ('scenario.js', 'quota.js', 'peer.py'):
        shutil.copyfile(HERE / support, resources / support)

    source = (ROOT / 'Sources/main.swift').read_text()
    for old, new in (
        ('app.setActivationPolicy(.regular)', 'app.setActivationPolicy(.prohibited)'),
        ('window.setFrameAutosaveName("SwarmStudio.Window")', 'window.ignoresMouseEvents = true'),
        ('window.makeKeyAndOrderFront(nil)\n        NSApp.activate()',
         'window.alphaValue = 0\n        window.orderBack(nil)'),
        ('NSApp.activate()\n        window.makeKeyAndOrderFront(nil)',
         'precondition(!NSApp.isActive)'),
        ('pageReady = true', 'pageReady = true\n            Task { await self.runNativeCheck() }')
    ):
        if source.count(old) != 1:
            raise SystemExit('Native test integration point has changed: ' + old)
        source = source.replace(old, new, 1)
    (stage / 'main.swift').write_text(source + '\n' + (HERE / 'Harness.swift').read_text() + '\n' +
                                        (HERE / 'QuotaCheck.swift').read_text())
    binary = app / 'MacOS' / name
    quota = (ROOT / 'Sources/QuotaPanel.swift').read_text()
    if quota.count('p.orderFront(nil)') != 1:
        raise SystemExit('Quota test integration point has changed')
    (stage / 'QuotaPanel.swift').write_text(quota.replace('p.orderFront(nil)',
        'p.ignoresMouseEvents = true; p.alphaValue = 0; p.orderBack(nil)'))
    events = (ROOT / 'Sources/WorkspaceEvents.swift').read_text()
    declaration = 'private func makeStream() -> Stream? {'
    if events.count(declaration) != 1:
        raise SystemExit('File event test integration point has changed')
    # Simulate a slow access prompt without requesting real system permissions.
    (stage / 'WorkspaceEvents.swift').write_text(events.replace(declaration,
        declaration + '\n        precondition(!Thread.isMainThread)\n        Thread.sleep(forTimeInterval: 0.45)'))
    others = sorted(p for p in (ROOT / 'Sources').glob('*.swift')
                    if p.name not in ('main.swift', 'QuotaPanel.swift', 'WorkspaceEvents.swift'))
    others.append(stage / 'WorkspaceEvents.swift')
    others.append(stage / 'QuotaPanel.swift')
    subprocess.run(['xcrun', '--sdk', 'macosx', 'swiftc', '-swift-version', '5',
                    '-target', platform.machine() + '-apple-macosx14.0',
                    '-framework', 'AppKit', '-framework', 'WebKit', '-framework', 'CoreServices',
                    stage / 'main.swift', *others, '-o', binary], check=True)
    subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', '--timestamp=none', app.parent],
                   check=True)
    return binary


def run(stage):
    first, second, home, settings = (stage / p for p in ('示例 工作间', '另外一组', 'h', 'settings'))
    for path in (first, second, home, settings):
        path.mkdir(mode=0o700)
    if '--quota-only' in sys.argv:
        (home/'preferences.json').write_text('{"supervisorOnly":false,"sources":["codex","gravity","cage"]}')
    if len(os.fsencode(home / 'relay.sock')) >= 104:
        raise SystemExit('Checkout path is too long for the macOS socket. Use a shorter local path.')
    bundle_id = 'local.swarmstudio.nativecheck.' + secrets.token_hex(16)
    binary = compile_test(stage, bundle_id)
    env = {k: v for k, v in os.environ.items() if k in ('LANG', 'LC_ALL', 'TMPDIR', 'USER', 'LOGNAME')}
    env.update(HOME=str(settings), CFFIXED_USER_HOME=str(settings), PATH='/usr/bin:/bin:/usr/sbin:/sbin',
               SWARM_STUDIO_HOME=str(home), SWARM_NATIVE_DIR=str(stage),
               SWARM_QUOTA_ONLY='1' if '--quota-only' in sys.argv else '0')
    if '--quota-preview' in sys.argv:
        output = Path(os.environ.get('SWARM_SCREENSHOTS_DIR') or tempfile.gettempdir()).resolve()
        output.mkdir(parents=True, exist_ok=True)
        target = tempfile.mkdtemp(prefix='native-preview-', dir=output)
        env['SWARM_QUOTA_PREVIEW'] = str(target)
        print('Panel previews:', target, flush=True)
    try:
        result = subprocess.run([binary, '--workspace', first], env=env, cwd=stage,
                                timeout=100, stdout=subprocess.PIPE, text=True)
    finally:
        # macOS cfprefsd may ignore HOME. Remove only this test's fresh, random bundle domain.
        subprocess.run(['/usr/bin/defaults', 'delete', bundle_id], stderr=subprocess.DEVNULL)
        # On some releases defaults leaves an empty plist behind.
        empty = Path.home() / 'Library' / 'Preferences' / (bundle_id + '.plist')
        if empty.is_file() and not empty.is_symlink() and plistlib.loads(empty.read_bytes()) == {}:
            empty.unlink(missing_ok=True)
    print(result.stdout, end='')
    result.check_returncode()
    if 'NATIVE PASS' not in result.stdout or (home / 'relay.sock').exists():
        raise RuntimeError('Missing success marker or listening socket left after exit')
    print('PASS  Normal exit, relay socket closed')


if __name__ == '__main__':
    if platform.system() != 'Darwin' or sys.version_info < (3, 11):
        raise SystemExit('Requires macOS and Python 3.11+')

    # Unwind subprocess.run and the private stage on terminal or CI cancellation.
    def cancelled(signum, frame):
        raise SystemExit(128 + signum)

    for signum in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, cancelled)
    # The standalone check also needs a short path for its Unix socket.
    parent = os.environ.get('SWARM_VERIFY_DIR') or '/tmp'
    with tempfile.TemporaryDirectory(prefix='native-test-swarm-', dir=parent) as stage:
        run(Path(stage).resolve())
