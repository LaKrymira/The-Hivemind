"""One explicitly requested or opted-in update download, independent of project state."""
import asyncio
from pathlib import Path
import threading
from time import monotonic

from common import check
from packages import PackageError, download, select_asset, verified
import winpaths


def edition():
    if not winpaths.WINDOWS:
        return "macos-arm64"
    # Both Windows editions contain Engine/ next to the executable. Only
    # the self-contained distribution ships the runtime next to that directory.
    return ("win-x64" if (Path(__file__).resolve().parent.parent / "coreclr.dll").is_file()
            else "win-x64-framework-dependent")


def saved_asset(raw, version):
    """Do not trust a file path, provider link or package name from a cache."""
    if type(raw) is not dict or not version or type(raw.get("sha256")) is not str:
        return None
    release = dict(tag_name="v"+version, draft=False, prerelease=False, assets=[
        dict(name=raw.get("name"), state="uploaded", size=raw.get("size"), digest="sha256:"+raw["sha256"])])
    return select_asset(release, version, edition())


class Downloads:
    def __init__(self, directory, notify):
        self.folder = directory / "downloads"
        self.edition = edition()
        self.next_request = None
        self.notify = notify
        self.automatic = self.closed = self.background = False
        self.asset = self.job = self.stop = None
        self.received = 0
        self.status, self.detail = "idle", ""

    @property
    def public(self):
        data = self.asset or dict(name="", size=0, sha256="")
        return dict(automatic=self.automatic, edition=self.edition, status=self.status, detail=self.detail,
                    received=self.received, **data)

    def select(self, asset, available):
        if not available:
            asset = None
        if self.asset != asset:
            self.next_request = None
            self.cancel()
            self.asset = asset
            self.received = 0
            self.status, self.detail = "ready", ""
        if not asset:
            self.status = "unavailable" if available else "idle"
            self.detail = "未找到匹配且可校验的安装包，请查看发布页。" if available else ""

    def cancel(self, *, automatic_only=False):
        if self.next_request is not None and (not automatic_only or self.next_request):
            self.next_request = None
            self.status, self.detail = "cancelled", "已取消下载。"
            self.notify()
        if self.job and (not automatic_only or self.background):
            self.stop.set()

    def request(self, *, automatic=False, reveal=None):
        check(not self.closed and self.asset, "没有可下载的新版安装包，请先检查更新。")
        if automatic and (not self.automatic or self.status in ("cancelled", "verified")):
            return
        if reveal is not None:
            check(self.status == "verified", "请先完成安装包校验。")
        if self.job:
            # A newer stable asset can arrive while the old worker is winding
            # down. Coalesce the latest selection, never start two transfers.
            if self.stop.is_set() and self.status in ("ready", "cancelled"):
                self.next_request = automatic
                self.status, self.detail = "downloading", "正在结束旧版下载。"
                self.notify()
            return
        self.stop, self.background = threading.Event(), automatic
        self.status = "checking" if reveal else "downloading"
        self.received = self.asset["size"] if reveal else 0
        self.detail = ""
        self.job = asyncio.create_task(self._work(self.asset, self.stop, reveal))
        self.notify()

    async def _work(self, asset, stop, reveal):
        loop = asyncio.get_running_loop()
        done = loop.create_future()
        last = 0

        def update(count):
            if not self.closed and self.asset is asset and not stop.is_set() and self.stop is stop:
                self.received = count
                if count == asset["size"]:
                    self.status = "checking"
                self.notify()

        def progress(count):
            nonlocal last
            now = monotonic()
            if count == asset["size"] or now - last >= .20:
                last = now
                loop.call_soon_threadsafe(update, count)

        def finish(result):
            if not done.done():
                done.set_result(result)

        def worker():
            try:
                if reveal:
                    if not verified(asset, self.folder):
                        raise PackageError("integrity")
                else:
                    download(asset, self.folder, stop, progress)
                outcome = None
            except PackageError as exc:
                outcome = exc
            except Exception:
                outcome = PackageError("network")
            try:
                loop.call_soon_threadsafe(finish, outcome)
            except RuntimeError:
                pass

        try:
            threading.Thread(target=worker, name="GitHub package", daemon=True).start()
            error = await done
        except RuntimeError:
            error = PackageError("save")
        self.job = self.stop = None
        if self.closed:
            return
        if self.asset is not asset:
            pending, self.next_request = self.next_request, None
            if pending is not None and self.asset:
                self.request(automatic=pending)
            return
        if stop.is_set() or error and error.kind == "cancelled":
            self.status, self.detail = "cancelled", "已取消下载。"
        elif error:
            self.status, self.detail = "error", str(error)
        else:
            self.received = asset["size"]
            self.status, self.detail = "verified", "SHA-256 和 ZIP 完整性校验通过。"
            if reveal:
                reveal(asset["name"])
        self.notify()

    async def close(self):
        self.closed = True
        self.next_request = None
        self.cancel()
        if self.job:
            # Existing transfers stop at the next network read or CRC chunk.
            # DNS runs before temporary files are created and never blocks exit.
            await asyncio.wait((self.job,), timeout=10.5)
