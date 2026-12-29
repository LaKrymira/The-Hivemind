"""User-selected providers. Discovery, subscriptions and project membership are independent."""
import asyncio
import sys
from contextlib import suppress

from common import atomic, check, clean
from roster import normalize_sources, SOURCES, starter

WINDOWS = sys.platform == "win32"
DESKTOP = ("codex", "gravity") if WINDOWS else ("codex", "gravity", "cage")


def supported_sources(choices):
    # A copied macOS configuration must never fall back to a local Claude binary.
    return [p for p in choices if not WINDOWS or p != "cage"]


def cage_auto_supported(choices):
    return sys.platform == "darwin" and not WINDOWS and "cage" in (choices or ())


class SourceSelection:
    @property
    def needs_setup(self):
        return self.interactive and not self.selected_sources

    @property
    def selected_sources(self):
        if self.preferences.get("sources"):
            return tuple(supported_sources(self.preferences["sources"]))
        if self.interactive:
            return ()
        # A programmatic host already chooses which adapters to supply.
        return tuple(n for n in SOURCES if n in DESKTOP or self.preferences.get(n, {}).get("enabled"))

    def source_enabled(self, name):
        if name == "cli":
            return not WINDOWS and not self.needs_setup
        return name in self.selected_sources

    def selected_member(self, b):
        name = b["provider"]
        if WINDOWS and name == "peer":
            return False
        return self.source_enabled(b.get("client", "cli") if name == "peer" else name)

    async def update_relay(self):
        if not self.interactive or WINDOWS:
            return
        if not self.private_mode and any(self.source_enabled(p) for p in DESKTOP):
            if not self.relay.server:
                try:
                    await self.relay.start()
                except Exception as exc:
                    self.toast("外部接入暂不可用。" + clean(exc, 120), True)
        elif self.relay.server:
            await self.relay.close()

    async def apply_settings(self, new, runtime):
        """Persist the public whitelist once, then retire only affected connections."""
        old = self.preferences
        selected = set(new["sources"])
        before = set(self.selected_sources)
        disabled = before - selected
        added = selected - before
        privacy_changed = old["privateMode"] != new["privateMode"]
        desktop_changed = old.get("cageDesktopAuto", False) != new.get("cageDesktopAuto", False)
        reconnect = cage_auto_supported(selected) and (
            desktop_changed or privacy_changed or (bool(disabled) and new.get("cageDesktopAuto", False)))
        changed = {n for n in ("local", "dsh") if old[n] != new[n]}
        if privacy_changed or old["supervisorOnly"] != new["supervisorOnly"]:
            changed.update(("local", "dsh", "codex", "cage"))
        atomic(self.preference_file, new)
        self.preferences, self.runtime_info = new, runtime
        self.preference_error = ""
        self.configuring = True
        try:
            if ("local" in disabled or
                    old["local"]["baseURL"] != new["local"]["baseURL"] and
                    new["local"]["baseURL"] not in self.local_checks):
                self.reset_local_checks()
            for name in list(self.keys):
                if name not in selected or not self.key_for(name):
                    self.keys.pop(name, None)
            if self.launch_key and "dsh" in selected and self.can_use_launch_key():
                self.keys["dsh"] = (self.destination("dsh"), self.launch_key)
            self.launch_key = ""
            for name in disabled:
                self.provider_epoch[name] += 1
                self.providers.pop(name, None)
                self.state["reports"].pop(name, None)
                self.checked.pop(name, None)
            if reconnect:
                # Discard in-flight reads under the old authorization. Keep
                # account and mount failures until the fresh check resolves.
                self.provider_epoch["cage"] += 1
                self.cage_probe_pending = False
                if "cage" in self.providers:
                    self.providers["cage"].update(loading=False, refreshing=False, desktopLink="off")
            if disabled or privacy_changed:
                self.auto_budget = 0
                self.state["trust"] = self.round_trips = False
            if disabled or privacy_changed or desktop_changed:
                self.deny_all()
                if self.relay.server:
                    await self.relay.close()
                else:
                    self.relay.reset()
            if "gravity" in disabled:
                self._stop_gravity_watch()
            if "cage" in disabled:
                if self.cage_meter:
                    self.cage_meter.cancel()
                    await asyncio.gather(self.cage_meter, return_exceptions=True)
                    self.cage_meter = None
                if self.desktop_watch:
                    with suppress(Exception):
                        await self.desktop_watch.aclose()
                    self.desktop_watch = None
                self.desktop = "unknown"
                self.cage_attempt = 0
            retire = [b["id"] for b in self.bees if not self.selected_member(b) or
                      (b["provider"] in changed and not b.get("attached") and b["id"] in self.adapters)
                      or self.private_mode and b["id"] in self.observers]
            await asyncio.gather(*(self.release(ident) for ident in retire))
            for b in self.bees:
                if b["id"] in retire:
                    self.live(b["id"])["stream"] = ""
            self.sync_extras()
            await self.update_relay()
        finally:
            self.configuring = False
        if self.root:
            for name in DESKTOP:
                if name == "cage" and reconnect:
                    self.launch(self.discover("cage", desktop_connect=True))
                elif name in added:
                    self.launch(self.discover(name))
        elif self.interactive:
            self.state["bees"] = starter(new["sources"], private=self.private_mode)
            self.runtime = {}

    async def set_sources(self, raw, *, cage_auto=None):
        packet = dict(type="sourcesResult", ok=False)
        try:
            self.no_work()
            check(not self.switching, "请等待工作间切换完成。")
            choices = normalize_sources(raw)
            check(choices == supported_sources(choices), "Claude Cage 暂不支持 Windows，不会接入本机 Claude。")
            check(cage_auto is None or type(cage_auto) is bool, "Desktop 自动接入开关值无效。")
            supported = cage_auto_supported(choices)
            check(not cage_auto or supported, "请先在 Mac 上选择 Claude Cage。")
            if cage_auto is None:
                cage_auto = self.preferences.get("cageDesktopAuto", False)
            new = self.preferences | dict(sources=choices, cageDesktopAuto=supported and cage_auto)
            for p in ("local","dsh"):
                new[p] = new[p] | dict(enabled=p in choices)
            runtime = self.runtime_for(new)
            await self.apply_settings(new, runtime)
            packet.update(ok=True, preferences=self.public_preferences(),
                          detail=f"已选择 {len(choices)} 个来源。")
            if self.pending_workspace:
                value, copy_from = self.pending_workspace
                self.pending_workspace = None
                try:
                    await self.open(value, copy_from)
                except Exception as exc:
                    self.toast("请重新打开工作间。" + clean(exc, 150), True)
            self.flush()
        except ValueError as exc:
            packet["detail"] = clean(exc, 180)
        except Exception:
            packet["detail"] = "未完成接入设置，请检查本机数据目录权限。"
        self.send(packet)

