"""Local settings and dispatch presets. Credentials never enter project or WebKit state."""
import asyncio
from decimal import Decimal
import json
import os
from pathlib import Path
import re

from adapters import local, dsh, wincli
from budget import limit_for
from common import safe_model_id, PROVIDER, atomic, check, clean, digest, stamp
from governance import _identity, project_uses_isolation
from roster import normalize_sources, SOURCES
from sources import SourceSelection, cage_auto_supported

EXTRA = ("local", "dsh")
RUNTIME = "dsh-0.3.0-rc.4"
DEFAULT_BASE = local.DEFAULT_BASE
DEFAULT_DSH = dsh.DEFAULT_MODEL
DISPATCH_DEFAULTS = dict(mode="auto", intent="", teamwork="balanced", router=True,
                         helperLimit=None, callLimit=0)

_RATE_FIELDS = frozenset(("provider", "model", "currency", "input", "cached", "output"))
_RATE_AMOUNT = re.compile(r"[0-9]{1,7}(?:\.[0-9]{1,6})?")


def validated_rates(rows):
    """Keep decimal strings lossless and allow only local price metadata."""
    check(type(rows) is list and len(rows) <= 24, "最多可设置 24 条 Token 单价。")
    seen, result = set(), []
    for row in rows:
        check(type(row) is dict and row.keys() == _RATE_FIELDS
              and all(type(value) is str for value in row.values()), "请检查 Token 单价格式。")
        provider, model = row["provider"], row["model"]
        check(provider in SOURCES and row["currency"] in ("USD", "CNY", "EUR"),
              "请选择有效的来源和币种。")
        check(not model or safe_model_id(model),
              "请填写精确的模型 ID 或留空，不能包含密钥。")
        check((provider, model) not in seen, "同一来源和模型只能设置一条单价。")
        seen.add((provider, model))
        for field in ("input", "cached", "output"):
            amount = row[field]
            if field == "cached" and not amount:
                continue
            check(_RATE_AMOUNT.fullmatch(amount) and Decimal(amount) <= 1_000_000,
                  "单价须在 0 到 100 万之间，最多保留 6 位小数。")
        result.append(row.copy())
    return result


def settings_for(name, raw, *, require_model=False):
    check(type(raw) is dict, "请检查模型设置。")
    enabled = raw.get("enabled") is True
    model = raw.get("model", "")
    check(isinstance(model, str), "模型 ID 无效。")
    model = model.strip()
    if name == "local":
        base = raw.get("baseURL", DEFAULT_BASE)
        check(isinstance(base, str), "本地地址无效。")
        values = dict(enabled=enabled, model=model, baseURL=local.validate_base(base.strip()),
                      context=raw.get("context", 0))
        local.validate_settings(values, require_model=enabled and require_model)
        return values
    check(name == "dsh", "不支持此模型来源。")
    path = raw.get("path", "")
    check(isinstance(path, str) and len(path) <= 1024 and not re.search(r"[\x00-\x1f]", path),
          "请填写 dsh 的绝对路径，或留空自动查找。")
    path = path.strip()
    if wincli.IS_WINDOWS:
        from winpaths import local_absolute
        # Only the official script; dsh.cmd/.ps1 shims would need a shell.
        check(not path or (local_absolute(path) and
                           path.replace("/", "\\").casefold().endswith("\\lib\\bin.js")),
              "请填写官方包中 lib\\bin.js 的本机绝对路径，"
              "例如 %APPDATA%\\npm\\node_modules\\@deepseek-ai\\dsh\\lib\\bin.js。")
    else:
        check(not path or (Path(path).is_absolute() and Path(path).name in ("dsh", "bin.js")),
              "请填写 dsh 或官方包中 lib/bin.js 的绝对路径。")
    check(not model or dsh.valid_model(model), "请检查 DeepSeek 模型 ID。")
    return dict(enabled=enabled, model=model, path=path)


def validated_dispatch(value):
    """Validate six controls independently of project membership and one-time consent."""
    check(type(value) is dict and value.keys() == DISPATCH_DEFAULTS.keys(), "请检查默认分配设置。")
    check(value["mode"] in ("auto", "full") and value["intent"] in ("", "deliver", "edit")
          and value["teamwork"] in ("balanced", "shared") and type(value["router"]) is bool,
          "请选择有效的默认分配方式。")
    helpers = value["helperLimit"]
    check(helpers is None or type(helpers) is int and helpers in (0, 1, 2, 4, 8, 16),
          "请选择有效的临时子智能体上限。")
    limit_for(value["callLimit"])
    return value.copy()


def _dispatch_revision(scope, defaults, leader, members):
    return digest(json.dumps([scope, defaults, leader, members], sort_keys=True))


def _dispatch_ids(leader, members):
    return (type(members) is list and 1 <= len(members) <= 32 and leader in members
            and all(type(i) is str and re.fullmatch(r"[\w-]{1,26}", i) for i in members)
            and len(set(members)) == len(members))


def validated(raw, *, saving=False):
    check(type(raw) is dict, "设置格式无效。")
    color = raw.get("accent", "honey")
    check(color in ("honey", "mint", "iris"), "请选择强调色。")
    for key in ("supervisorOnly", "privateMode", "compact", "trimInternal", "cageDesktopAuto"):
        check(key not in raw or type(raw[key]) is bool, "开关值无效。")
    sources = normalize_sources(raw["sources"]) if "sources" in raw else None
    return dict(sources=sources, supervisorOnly=raw.get("supervisorOnly", True),
                cageDesktopAuto=cage_auto_supported(sources) and raw.get("cageDesktopAuto", False),
                dispatchDefaults=validated_dispatch(raw.get("dispatchDefaults", DISPATCH_DEFAULTS)),
                trimInternal=raw.get("trimInternal", True),
                rates=validated_rates(raw.get("rates", [])),
                privateMode=raw.get("privateMode", False), compact=raw.get("compact", False), accent=color,
                **{k:settings_for(k, raw.get(k, {}), require_model=saving) for k in EXTRA})


def find_runtime(directory, requested=""):
    """Resolve only the official npm layout, never an executable from a workspace PATH."""
    if wincli.IS_WINDOWS:
        return find_windows_runtime(directory, requested)
    bins = [Path.home()/".local/bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin"), Path("/usr/bin")]
    pinned = directory / "runtimes" / RUNTIME / "node_modules/@deepseek-ai/dsh/lib/bin.js"
    candidates = [Path(requested)] if requested else [pinned, *(b/"dsh" for b in bins)]
    for candidate in candidates:
        try:
            executable = candidate.resolve(strict=True)
            if executable.parts[-2:] != ("lib", "bin.js") or not executable.is_file():
                continue
            package = executable.parent.parent
            meta = json.loads((package/"package.json").read_text("utf8"))
            if meta.get("name") != "@deepseek-ai/dsh" or not isinstance(meta.get("version"), str):
                continue
            node = next((b/"node" for b in bins if (b/"node").is_file() and os.access(b/"node", os.X_OK)), None)
            if node:
                return dict(path=str(executable), node=str(node.resolve()), version=clean(meta["version"], 40))
        except (OSError, ValueError, RuntimeError, AttributeError):
            continue
    return {}


def find_windows_runtime(directory, requested="", env=None):
    """Pinned runtime, %APPDATA%\\npm global package or an explicit official bin.js,
    always run by a node.exe from an official Node.js install location."""
    if requested and not wincli.is_local_absolute(requested):
        return {}
    tail = ("node_modules", "@deepseek-ai", "dsh", "lib", "bin.js")
    if requested:
        candidates = [Path(requested)]
    else:
        candidates = [Path(directory, "runtimes", RUNTIME, *tail)]
        appdata = wincli.known_dir("APPDATA", env)
        if appdata:
            candidates.append(Path(appdata, "npm", *tail))
    node = wincli.trusted_node(env)
    if not node:
        return {}
    for candidate in candidates:
        found = wincli.official_script(candidate, "@deepseek-ai/dsh", ("lib", "bin.js"))
        if found:
            return dict(path=str(found[0]), node=node, version=clean(found[1], 40))
    return {}


class Preferences(SourceSelection):
    def load_preferences(self):
        self.pending_workspace = None
        self.provider_epoch = dict.fromkeys(SOURCES, 0)
        self.launch_key = ""
        self.preference_file = self.store.directory / "preferences.json"
        self.keys = {}
        self.model_lists = {}
        self.local_checks = {}
        self.probe_serial = 0
        self.preference_error = ""
        try:
            self.preferences = validated(json.loads(self.preference_file.read_text("utf8")))
        except FileNotFoundError:
            self.preferences = validated({})
        except (ValueError, OSError, local.LocalError):
            # A damaged file must not silently disable a previously selected privacy boundary.
            self.preferences = validated(dict(privateMode=True))
            self.preference_error = "设置文件无法读取，已临时限制为私密协作。请检查并重新保存。"
        if self.preferences.get("sources"):
            for name in EXTRA:
                self.preferences[name]["enabled"] = name in self.selected_sources
        self.runtime_info = self.runtime_for(self.preferences)

    def runtime_for(self, prefs):
        if prefs["dsh"]["enabled"] and prefs.get("sources"):
            return find_runtime(self.store.directory, prefs["dsh"]["path"])
        return {}

    def can_use_launch_key(self):
        default = self.store.directory / "runtimes" / RUNTIME / "node_modules/@deepseek-ai/dsh/lib/bin.js"
        return (not self.preferences["dsh"]["path"] and self.destination("dsh") == str(default.resolve())
                and default.is_file())

    @property
    def supervisor_only(self):
        return self.preferences["supervisorOnly"]

    @property
    def private_mode(self):
        return self.preferences["privateMode"]

    def dispatch_scope(self):
        if not self.root:
            return ""
        # Live activity, token reports and sessions created during ordinary
        # work vary frequently. Only a change in recipients or policy matters.
        # A newly paired Desktop conversation is message-only. Include it in
        # the scope as soon as it participates or acquires any other access.
        def messages_only(b):
            return (b["provider"] == "peer" and b.get("client") == "cage" and b.get("enabled") is False
                    and not b.get("write") and not b.get("attached") and not b.get("session"))

        roster = [(_identity(b), self.selected_member(b), b.get("session") if b.get("attached") else "")
                  for b in self.bees if not messages_only(b)]
        settings = {p:self.preferences[p] for p in EXTRA if any(b["provider"] == p for b in self.bees)}
        # Forwarding permissions expire independently on close. A preset
        # neither records nor renews them and cannot include an outside session.
        return digest(json.dumps([self.root, self.supervisor_only, self.private_mode,
                                  roster, settings], sort_keys=True))

    def project_dispatch(self, scope):
        raw = self.state.get("projectDispatch")
        if (not scope or type(raw) is not dict or raw.keys() != {"defaults", "leader", "members", "revision"}
                or not _dispatch_ids(raw["leader"], raw["members"])
                or type(raw["revision"]) is not str or not re.fullmatch(r"[0-9a-f]{64}", raw["revision"])):
            return None
        try:
            defaults = validated_dispatch(raw["defaults"])
        except ValueError:
            return None
        revision = _dispatch_revision(scope, defaults, raw["leader"], raw["members"])
        return dict(defaults=defaults, leader=raw["leader"], members=list(raw["members"]),
                    revision=raw["revision"], valid=raw["revision"] == revision)

    def save_project_dispatch(self, params):
        check(self.root and params.get("projectDefault") is True and "dispatchDefaults" in params,
              "请先打开工作间并检查项目默认设置。")
        # The roster scope alone cannot detect a newer budget or routing choice.
        # A conditional save (including undo) must still match the exact preset.
        if "expectedRevision" in params:
            current = self.project_dispatch(self.dispatch_scope())
            check(current and current["valid"] and current["revision"] == params["expectedRevision"],
                  "项目默认设置已变化，请重新核对后再保存。")
        updated = self.state.copy()
        if params["dispatchDefaults"] is None:
            if "projectDispatch" not in updated:
                return
            del updated["projectDispatch"]
        else:
            defaults = validated_dispatch(params["dispatchDefaults"])
            scope = self.dispatch_scope()
            check(params.get("dispatchScope") == scope, "成员或协作设置已变化，请重新确认项目默认分配。")
            leader, members = params.get("leader"), params.get("members")
            rows = {b["id"]:b for b in self.bees if b["enabled"]}
            check(_dispatch_ids(leader, members) and all(i in rows and self.selected_member(rows[i]) for i in members),
                  "请重新确认参与成员。")
            owner = rows[leader]
            if defaults["mode"] == "full":
                check(owner["role"] == "king" and members == list(self.pipeline_rows(rows)),
                      "流水线成员已变化，请重新确认。")
            else:
                check(members[0] == leader and owner["provider"] != "peer"
                      and (owner["role"] == "king" or not self.supervisor_only and owner["role"] == "worker")
                      and all(rows[i]["role"] != "king" for i in members[1:]),
                      "请选择有效的自动派工负责人。")
                check(defaults["router"] or not any(rows[i]["role"] == "router" for i in members),
                      "请重新核对 Router 设置。")
            updated["projectDispatch"] = dict(defaults=defaults, leader=leader, members=list(members),
                                              revision=_dispatch_revision(scope, defaults, leader, members))
            if self.state.get("projectDispatch") == updated["projectDispatch"]:
                return
        # Commit to the existing private project file before updating the live
        # settings. A failed write must leave the prior confirmation intact.
        self.store.save(updated)
        if self.save_handle:  # The same snapshot already includes any pending layout or history changes.
            self.save_handle.cancel()
            self.save_handle = None
        if "projectDispatch" in updated:
            self.state["projectDispatch"] = updated["projectDispatch"]
        else:
            self.state.pop("projectDispatch", None)

    def check_project_dispatch(self, params):
        """Check a one-click send against the saved scope before ordinary admission."""
        if "projectRevision" not in params:
            return
        stale = "项目默认分配或参与范围已变化，请重新确认。"
        saved = self.project_dispatch(self.dispatch_scope())
        check(saved and saved["valid"] and saved["revision"] == params["projectRevision"]
              and params.get("root") == self.root and params.get("target") == "flow", stale)
        preset = saved["defaults"]
        auto = preset["mode"] == "auto"
        request = params.get("delegate" if auto else "flow")
        check(type(request) is dict and params.get("flow" if auto else "delegate") is None
              and request.get("supervisorOnly") is self.supervisor_only
              and request.get("privateMode") is self.private_mode
              and request.get("members") == saved["members"], stale)
        rows = {i:self.member(i) for i in saved["members"]}
        check(not any(b["provider"] == "peer" or b.get("attached") for b in rows.values()),
              "原会话或外部成员需要逐次确认。")
        check(not request.get("shareFollow") and (auto or not request.get("follow")),
              "分享上轮内容需要逐次确认。")
        owner = rows[saved["leader"]]
        if request.get("follow"):
            prior = next((r for r in self.state["runs"] if r["id"] == request["follow"]), None)
            check(prior and prior.get("end") and prior.get("leader") == owner["id"]
                  and prior.get("participants", {}).get(owner["id"], {}).get("provider") == owner["provider"],
                  "上次任务的负责人或接入来源不同，请核对摘录接收人。")
        sessions = self.room_sessions(rows, owner if auto else None)
        check(request.get("temporary") == sessions["temporary"], stale)
        if not auto:
            check(request.get("primary") == sessions["primary"], stale)
            return
        check(request.get("leader") == saved["leader"] and request.get("intent") == preset["intent"]
              and request.get("teamwork") == preset["teamwork"]
              and type(request.get("callLimit", 0)) is int
              and request.get("callLimit", 0) == preset["callLimit"], stale)
        helpers = preset["helperLimit"]
        if helpers is None:
            helpers = 2 if any(b["role"] == "router" for b in rows.values()) else 0
        if owner["role"] != "king" or not any(b["role"] == "worker" for b in rows.values()):
            helpers = 0
        check(type(request.get("helperLimit")) is int and request["helperLimit"] == helpers, stale)

    def public_preferences(self):
        scope = self.dispatch_scope()
        plan = self.project_dispatch(scope)
        ids = set(plan["members"]) if plan and plan["valid"] else set()
        team = {b["id"]: b for b in self.bees if b["enabled"] and b["id"] in ids} if ids else {}
        return {**self.preferences, "error":self.preference_error, "sources":list(self.selected_sources),
                "dispatchScope":scope, "projectDispatch":plan, "projectUsesIsolation":project_uses_isolation(plan, team),
                "needsSetup":self.needs_setup,
                "credentials":{name:bool(self.key_for(name)) for name in EXTRA},
                "dshPath":self.runtime_info.get("path",""), "dshVersion":self.runtime_info.get("version", "")}

    def destination(self, name, config=None):
        config = self.preferences[name] if config is None else config
        if name == "local":
            return config["baseURL"]
        if config["path"] == self.preferences[name]["path"]:
            return self.runtime_info.get("path", "")
        return find_runtime(self.store.directory, config["path"]).get("path", "")

    def key_for(self, name, config=None):
        if name not in self.keys:
            return ""
        destination, value = self.keys[name]
        return value if destination and self.destination(name, config) == destination else ""

    def policy_issue(self, b):
        name = b["provider"]
        if not self.selected_member(b):
            return f"{PROVIDER.get(name, '此来源')} 未接入，请从接入清单中勾选或更换成员。"
        if wincli.IS_WINDOWS and (b.get("attached") or b.get("session") and
                (name != "codex" or b["session"] != b.get("windowsOwnedSession"))):
            return "Windows 只支持工作台创建的专属会话，请清除原绑定。"
        if self.private_mode:
            if name == "gravity":
                return "Antigravity 暂无临时会话，已在临时协作中排除。"
            if b.get("attached") or name not in ("codex", "cage", *EXTRA):
                return "临时协作不会向已绑定的客户端或外部成员发送消息。"
        if name not in EXTRA:
            return ""
        config = self.preferences[name]
        if not config["enabled"]:
            return f"请在个性化设置中启用{PROVIDER[name]}。"
        if b.get("session") or b.get("attached") or b.get("write"):
            return "文字模型不能绑定会话或获得文件写入权，请重新保存成员。"
        if name == "dsh":
            if not self.runtime_info:
                return "找不到官方 dsh 与 Node.js，请在设置中检查路径。"
            if not self.key_for(name):
                return dsh.MISSING_KEY
        elif not (b.get("model") or config["model"]):
            return "请先设置本地模型 ID。"
        return ""

    def with_settings(self, spec):
        name = spec["provider"]
        if name in EXTRA:
            issue = self.policy_issue(spec)
            check(not issue, issue)
            cfg = dict(self.preferences[name])
            if name == "dsh":
                cfg.update(self.runtime_info)
            cfg["apiKey"] = self.key_for(name)
            spec.update(settings=cfg, write=False, session="", attached=False)
        return spec

    def reset_local_checks(self):
        self.probe_serial += 1
        self.local_checks.clear()
        self.model_lists.clear()

    async def probe_local(self, cfg):
        # An explicit GET is not evidence that this model can run an inference.
        # A late result must never resurrect a previous endpoint or credential.
        self.probe_serial += 1
        serial, url = self.probe_serial, cfg["baseURL"]
        ids = None
        try:
            ids = await local.list_models(cfg | dict(apiKey=self.key_for("local", cfg)))
        finally:
            if self.probe_serial == serial and not self.closed:
                self.local_checks = {url:dict(status="responded" if ids is not None else "failed", at=stamp())}
                self.model_lists = {url:ids} if ids is not None else {}
                self.sync_extras()
                self.changed(False)
        check(serial == self.probe_serial, "模型设置已更新，请重新测试。")
        return ids

    def sync_extras(self):
        # key_for also verifies that the approved runtime still matches.
        binding = (self.keys.get("dsh") if self.source_enabled("dsh") and
                   self.preferences["dsh"]["enabled"] and self.key_for("dsh") else None)
        self.balance.bind(binding)
        for name in EXTRA:
            cfg = self.preferences[name]
            if not cfg["enabled"] or not self.source_enabled(name):
                self.providers.pop(name, None)
                continue
            default = cfg["model"] or (DEFAULT_DSH if name == "dsh" else "")
            ids = [default]
            if name == "local":
                ids.extend(self.model_lists.get(cfg["baseURL"], ()))
                detail = "本机文字推理 · " + cfg["baseURL"] + " · 发送时连接"
            else:
                ids.extend([DEFAULT_DSH, "deepseek-v4-pro"])
                detail = "独立只读进程 · dsh " + self.runtime_info.get("version", "")
            # A per-member model can make the local service usable even when the
            # machine-wide default was left empty. Other members still need an ID.
            explicit = next((b["model"] for b in self.bees if b["provider"] == "local"
                             and b["enabled"] and b.get("model")), "") if name == "local" else ""
            problem = self.policy_issue({"provider":name, "model":explicit})
            if explicit and not default:
                detail = "按成员指定模型 · " + cfg["baseURL"] + " · 发送时连接"
            models = [{"id":"", "label":"默认 · " + default if default else "请在设置中指定模型"}]
            models.extend({"id":i,"label":i} for i in dict.fromkeys(ids) if i)
            self.providers[name] = dict(available=not problem, models=models, actions=[], defaultModel=default, sessions=[],
                                        detail=problem or detail, checkedAt=stamp(), configured=True)
            if name == "local" and (probe := self.local_checks.get(cfg["baseURL"])):
                self.providers[name]["probe"] = probe


    async def preference_command(self, action, params):
        op = {"testPreferences":"test", "savePreferences":"save", "updateCredential":"credential"}[action]
        name = params.get("provider") if op != "save" else ""
        if op == "save" and ("dispatchDefaults" in params or "projectDefault" in params or "expectedRevision" in params):
            op = "dispatch"
        packet = dict(type="preferencesResult", operation=op, provider=name, ok=False,
                      token=clean(params.get("token") or "", 48))
        try:
            if op == "test":
                cfg = settings_for(name, params.get("settings"))
                if name == "local":
                    ids = await self.probe_local(cfg)
                    packet.update(models=ids, detail=f"服务已响应 · {len(ids)} 个可选模型" if ids
                                  else "服务已响应，未列出模型。可以手动输入 ID。")
                else:
                    info = find_runtime(self.store.directory, cfg["path"])
                    check(info, "未找到官方 @deepseek-ai/dsh 或 Node.js，请检查路径。")
                    if cfg["path"] == self.preferences["dsh"]["path"]:
                        self.runtime_info = info
                        self.sync_extras()
                        self.changed(False)
                    packet.update(models=[DEFAULT_DSH, "deepseek-v4-pro"],
                                  detail="已找到 dsh " + info["version"] + " 和 Node.js，未调用 API。")
            else:
                self.no_work()
                check(not self.switching, "请等待工作间切换完成。")
                if op == "dispatch":
                    # Save from a live confirmation sheet without replaying an old
                    # snapshot of provider settings or reopening any connections.
                    check(params.get("root") == self.root, "工作间已更改，请重新确认。")
                    check(not self.preference_error, self.preference_error)
                    if "expectedRevision" in params:
                        check(params.get("projectDefault") is True, "请仅对当前项目应用这次更改。")
                        check(not self.pending, "请先处理当前审批，再调整项目默认分配。")
                    if "projectDefault" in params:
                        self.save_project_dispatch(params)
                        packet["detail"] = ("已恢复每次确认分配方式。" if params["dispatchDefaults"] is None
                                            else "已记为本项目默认分配方式。")
                    else:
                        new = self.preferences | dict(dispatchDefaults=validated_dispatch(params["dispatchDefaults"]))
                        atomic(self.preference_file, {k:v for k,v in new.items() if v is not None})
                        self.preferences = new
                        packet["detail"] = "已记为本机默认分配方式。"
                    packet.update(ok=True, preferences=self.public_preferences())
                    self.flush()
                    self.send(packet)
                    return
                if op == "save":
                    new = validated(params.get("preferences"))
                    # Keep newer settings when an older client saves an unrelated field.
                    for key in ("rates", "dispatchDefaults"):
                        if key not in params["preferences"]:
                            new[key] = self.preferences[key]
                    selected = [n for n in self.selected_sources if n not in EXTRA or new[n]["enabled"]]
                    selected.extend(n for n in EXTRA if new[n]["enabled"] and n not in selected)
                    new["sources"] = normalize_sources(selected)
                    # Only explicit source enrollment can change Desktop consent.
                    new["cageDesktopAuto"] = (cage_auto_supported(selected)
                                              and self.preferences.get("cageDesktopAuto", False))
                    runtime = self.runtime_for(new)
                    if new["dsh"]["enabled"] and new["dsh"]["path"]:
                        check(runtime, "找不到官方 dsh 或 Node.js。请在 DeepSeek Harness 中检查路径。")
                    await self.apply_settings(new, runtime)
                    changed = []
                    packet["detail"] = "本机设置已保存。"
                else:
                    check(name in EXTRA, "不支持此凭据来源。")
                    check(self.preferences[name]["enabled"], "请先启用模型来源并保存设置。")
                    destination = self.destination(name)
                    check(destination and params.get("destination") == destination,
                          "连接信息已改变，请保存后重新录入。")
                    value = params.get("value", "")
                    check(isinstance(value, str) and len(value) <= 1024 and
                          all(32 < ord(c) < 127 for c in value), "密钥格式无效。")
                    if value:
                        self.keys[name] = (destination, value)
                    else:
                        self.keys.pop(name, None)
                    if name == "local":
                        self.reset_local_checks()
                    changed = [name]
                    packet["detail"] = "仅本次启动有效。" if value else "本次密钥已移除。"
                self.sync_extras()
                self.configuring = True
                try:
                    await asyncio.gather(*(self.release(b["id"]) for b in self.bees if
                        b["provider"] in changed and not b.get("attached") and b["id"] in self.adapters))
                finally:
                    self.configuring = False
                packet["preferences"] = self.public_preferences()
                self.flush()
            packet["ok"] = True
        except (ValueError, local.LocalError) as exc:
            packet["detail"] = clean(exc, 220)
        except Exception:
            packet["detail"] = "操作未完成，请检查本机设置和文件权限。"
        self.send(packet)

