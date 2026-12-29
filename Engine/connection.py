"""Workspace connection checks and explicit project setup. No prompts or model calls."""
import asyncio
import re

from common import PROVIDER, check, clean, stamp
from delegation import require_team
from governance import can_protect, project_isolation_reasons
from sources import WINDOWS

_STATUS = {"ok", "warn", "fail", "unknown"}
_GUIDE = {
    "codex": ["打开 Codex 并确认已登录。", "回到工作台，重新测试连接。"],
    "cage": ["打开 Cage，解锁 Debian 并确认已联网。", "在 Cage 确认此目录已共享，再重新测试。"],
    "gravity": ["在终端运行 agy login --status 核对 CLI 账号。",
                "核对命令行版本，再重新测试。" if WINDOWS else "打开此项目的 Antigravity，再重新测试。"],
    "local": ["启动本机模型服务。", "在「个性化设置 → 本地模型」检查地址、端口和模型 ID。"],
    "dsh": ["在「个性化设置 → DeepSeek Harness」检查 dsh 与 Node.js 路径。", "使用密钥输入框提供有效密钥，再重新测试。"],
}


def _check(label, status, detail):
    return dict(label=clean(label, 48), status=status if status in _STATUS else "unknown",
                detail=clean(detail, 240))


def _steps(result):
    return [clean(s, 240) for s in result.get("steps", ()) if type(s) is str and s.strip()][:8]


def _checks(result):
    return [_check(c["label"],c.get("status"),c.get("detail","")) for c in result.get("checks", ())
            if type(c) is dict and type(c.get("label")) is str][:12]


def _model_known(b, info, *, require_index=False):
    listed = {m.get("id") for m in info.get("models", ()) if type(m) is dict}
    return not b.get("model") or (not require_index and not listed) or b["model"] in listed


def _saved_team(app):
    saved = app.project_dispatch(app.dispatch_scope())
    if not saved or not saved["valid"]:
        return None, {}
    members = {b["id"]: b for b in app.bees if b["enabled"] and b["id"] in saved["members"]}
    if set(members) != set(saved["members"]):
        return None, {}
    return saved, members


def _desktop_compatible(app, team, lead, preset, info):
    """The only protection being removed may be the temporary assistant slots."""
    if (app.private_mode or preset["mode"] != "auto" or preset["intent"] == "edit"
            or not preset["helperLimit"] or not can_protect(team, lead)
            or not any(b["role"] == "worker" for b in team.values())
            or any(b["role"] == "router" or b.get("write") or b.get("parent") for b in team.values())):
        return False
    # Without a Router or assistants, shared delivery depends on the user's
    # supervision setting and must still have two distinct executors.
    if preset["teamwork"] == "shared":
        if not app.supervisor_only:
            return False
        try:
            require_team(lead, team, teamwork="shared")
        except ValueError:
            return False
    return all(_model_known(b, info, require_index=True) for b in team.values() if b["provider"] == "gravity")


def _test_scope(app):
    # A project preset can change while the roster remains identical.
    scope = app.dispatch_scope()
    plan = app.project_dispatch(scope)
    return scope, plan and plan["revision"], tuple(app.selected_sources), app.preferences.get("cageDesktopAuto",False)


def _desktop_report(app, info, result, team):
    """A signed-in desktop can receive messages even when Code cannot run."""
    project = (info.get("desktopProject") or {}).get("state")
    required = {i for i,b in team.items() if b["provider"] == "peer" and b.get("client") == "cage"}
    if "selected" not in result:
        required.update(b["id"] for b in app.bees if b["provider"] == "peer"
                        and b.get("client") == "cage" and b["enabled"])
    if required and (not project or info.get("desktopAccount") != "ready" or app.private_mode):
        result.update(status="fail",detail="本次分配包含未接入的 Claude Desktop 成员。",
                      steps=["请打开对应的 Cage 桌面对话并接收消息，或在分工中选择已就绪的成员。"])
        return result
    if info.get("available") and not required:
        # A sleeping or unpaired chat is unrelated to managed Code tasks.
        # Never clear other failures (model, mount, member, or permissions).
        extras={"Claude Desktop","Desktop 消息桥","桌面连接"}
        for row in result["checks"]:
            if row["label"] in extras and row["status"]!="ok":
                row.update(label=row["label"]+"（可选）",status="warn")
        if (info.get("codeLogin")=="signed_in" and not info.get("authIssue")
                and all(r["status"]=="ok" or r["label"] in {x+"（可选）" for x in extras}
                        for r in result["checks"]) and all(m["status"]=="ok" for m in result["members"])):
            result.update(status="ok",detail="Claude Code 已登录，可直接派工。仅使用已有桌面对话时需要打开 Desktop。",
                          steps=[])
    if not project or info.get("desktopAccount") != "ready" or app.private_mode:
        return result
    link = info.get("desktopLink")
    pairs = [b for b in app.bees if b["provider"] == "peer" and b.get("client") == "cage"
             and b["id"] in app.state["peers"]]
    receiving = {b["id"] for b in pairs if b["id"] in app.relay.receiving and app.relay.peer_active(b["id"])}
    listening = required.issubset(receiving) if required else bool(receiving)
    paired = link == "paired" or any(not app.state["peers"][b["id"]].get("desktopAuto") for b in pairs)
    live = (info.get("cageDesktop") == "awake" and info.get("bridge") == "loaded"
            and info.get("shared") and info.get("mounted") is True and app.relay.server is not None)
    ready = live and project == "ready" and (link == "ready" or paired)
    if "selected" in result:
        result["selected"] = any(b["provider"] == "cage" or b.get("client") == "cage"
                                 for b in team.values())
    # Before the first assignment, the proposed team contains enabled members.
    # A working Desktop bridge cannot supply a Code member's credentials.
    participants = team.values() if "selected" in result else (b for b in app.bees if b["enabled"])
    needs_code = any(b["provider"] == "cage" for b in participants)
    needs_peer = bool(required)
    if not info.get("shared"):
        detail, guide = "此工作间未共享给 Cage。", ["打开已在 Cage 共享的工作间。自动接入不会新增共享。"]
    elif info.get("mounted") is not True:
        detail = "项目目录尚未核实。"
        guide = (["检查 Mac 上的文件夹访问提示和 Cage 的项目挂载，再重新测试。"] if info.get("mountPending")
                 else ["在 Cage 中核对当前项目的挂载路径，再重新测试。"])
    elif info.get("cageDesktop") != "awake":
        detail = "Desktop 未唤醒。" if info.get("cageDesktop") == "asleep" else "Desktop 运行状态待确认。"
        guide = ["在 Cage 内打开 Claude Desktop，等窗口出现后重新测试。"]
    elif info.get("bridge") != "loaded":
        detail, guide = "消息桥未连接。", ["在 Cage 的插件页核对 The Hivemind 是否已启用并加载。"]
    elif app.relay.server is None:
        detail, guide = "本机消息通道未启动。", ["检查工作间的接入设置，再重新测试。"]
    elif project == "switch":
        detail, guide = "活动项目与工作间不匹配。", ["点「切换 Cage 项目」，确认后重新测试。"]
    elif project != "ready":
        detail, guide = "尚未核实桌面对话的项目。", ["在 Cage 选择此工作间对应的共享项目，再重新测试。"]
    elif listening and paired:
        detail, guide = "已配对，正在接收消息。", []
    elif paired:
        detail, guide = "已配对，当前未接收。", ["在原对话调用 swarm_receive 等待一条消息。"]
    elif link == "ready":
        detail, guide = "自动接入已就绪，等待桌面对话首次使用。", []
    elif link in ("revoked", "conflict"):
        detail, guide = "此项目的配对需要重新确认。", ["核对旧配对后，在原对话明确重新配对。"]
    elif any(app.state["peers"][b["id"]].get("desktopAuto") for b in pairs):
        detail, guide = "原有自动配对已暂停。", ["核对自动接入开关。改为手动接入前，请在原 Desktop 成员设置中点「撤销配对」。"]
    elif app.preferences.get("cageDesktopAuto"):
        detail, guide = "自动接入尚未就绪。", ["在 Cage 检查 The Hivemind 插件版本、启用状态和权限，再重新测试。"]
    else:
        detail, guide = "桌面对话尚未配对。", ["复制下方接入说明到 Cage 中的目标对话，在工作台确认首次配对。"]
    label = "桌面连接（可选）" if info.get("available") and not required and not ready else "桌面连接"
    result["checks"].insert(0,_check(label,"ok" if ready else "warn",detail))
    for b in pairs:
        waiting = ready and b["id"] in receiving
        result["members"].append(dict(id=b["id"],name=b["name"],role=b["role"],
            status="ok" if ready and (waiting or not b["enabled"]) else "warn",
            detail=("Desktop · 正在接收" if waiting else "Desktop · 已配对，未接收" if paired
                    else "Desktop · 当前不可用")))
    if needs_code or info.get("available"):
        if needs_peer and (not ready or not listening):
            result.update(status="fail", detail="当前分配需要接收中的 Claude Desktop。"+detail,
                          steps=guide+result["steps"])
        return result
    # Optional Code members stay ineligible for dispatch. Their state must not
    # turn the working message bridge into an apparent account login failure.
    for row in result["checks"]:
        if row["label"] == "Claude Code" and row["status"] != "ok":
            row.update(label="Claude Code（可选）",status="warn")
    for member in result["members"]:
        if member["status"] == "fail":
            member.update(status="warn",detail="Claude Code · "+clean(info.get("authIssue") or "未就绪",144))
    result.update(status="fail" if needs_peer and not (ready and listening) else "ok" if ready else "warn",
                  detail="Claude Desktop 已登录。"+detail, steps=guide, desktopOnly=True)
    return result


def _report(app, provider, info, *, protected_rows=None, isolation=()):
    # Only allow descriptions of checks and the names of local members. Omit
    # account details, endpoint URLs, session titles, logs and model responses.
    ok = bool(info.get("available"))
    status = "ok" if ok else "fail"
    detail = clean(info.get("detail"), 240)
    rows, steps = _checks(info), _steps(info)
    extra = info.get("readonly") if provider == "gravity" and not WINDOWS else None
    saved, team = _saved_team(app)
    result = {}
    if saved:
        result["selected"] = any(b["provider"] == provider for b in team.values())
    protected = {}
    if extra is not None:
        personal = bool(saved and result["selected"])
        if personal:
            preset, lead = saved["defaults"], team[saved["leader"]]
        if protected_rows is not None:
            protected = protected_rows
        elif personal:
            isolation = project_isolation_reasons(saved, team)
            if isolation:
                protected = team
        # Without a matching preset we can only confirm ordinary desktop
        # work. An actual protected request always overrides that assessment.
        desktop = not protected
        rows.insert(0,_check("桌面项目", "ok" if ok else "fail",detail))
        usable = extra.get("available") is True
        # A retry can follow a rejected protected assignment even when the
        # project has no default. Keep its route distinct from ordinary work.
        result["isolation"] = dict(available=usable, reason="ready" if usable else
                                   "isolated_login" if extra.get("reason")=="isolated_login" else "other")
        secondary = _checks(extra) or [_check("隔离执行", "ok" if usable else "fail", extra.get("detail"))]
        if not usable and desktop:
            secondary.insert(0, _check("适用范围", "ok", "临时子智能体、独立 Router、文件提案或多级审批可能需要隔离执行。不需要单独申请只读授权。"))
        if desktop:
            if ok:
                detail = "项目默认使用桌面端，已连接。" if personal else "桌面已连接，可用于普通派工。"
                detail += "隔离执行也已通过检查。" if usable else "需要隔离执行的任务暂不可用。"
                if extra.get("reason") == "isolated_login":
                    detail += "无需重复登录。"
            else:
                detail = "请先连接此项目的 Antigravity 桌面端，再重新测试。"
            # Keep the diagnostic visible without telling a desktop user to
            # sign in again or silently changing a saved assignment.
            if not usable:
                for item in secondary:
                    if item["status"] != "ok":
                        item.update(label=item["label"]+"（可选）", status="warn")
        elif not usable:
            steps = _steps(extra) + steps
            status = "fail"
            need = "本次派工需要隔离执行。" + ("当前分工包含" + "、".join(isolation) + "。" if isolation else "")
            detail = need + (clean(extra.get("detail"), 180) or "隔离环境尚未就绪。")
            if ok and extra.get("reason") == "isolated_login":
                detail = need + "桌面端已连接，隔离环境未能识别本机登录。"
                steps = ["无需重复登录，也不需要单独申请只读授权。",
                         "请保留隔离要求，在分工中改选可用成员，或在隔离环境恢复后重新测试。"]
                if (personal and info.get("available") is True and extra.get("available") is False
                        and (protected_rows is None or set(protected_rows) == set(team))
                        and _desktop_compatible(app, team, lead, preset, info)):
                    result["desktopRevision"] = saved["revision"]
                    steps = ["无需重复登录。点「一键设置并复测」可为本项目关闭临时子智能体，保留现有成员。桌面端沿用原项目权限。",
                             "需要隔离派工时，请在分配设置中改选其他已就绪的成员。"]
        elif ok:
            detail = "桌面与受控派工通道均已连接。"
        else:
            status = "fail"
            detail = "只读 CLI 可用。请先连接项目，才能从工作台派工。"
        if not ok:
            steps += ["在 Antigravity 打开当前项目，按需绑定桌面通道。"]
        rows += secondary
    elif not rows:
        rows.append(_check(PROVIDER[provider], status, detail))
    members=[]
    for b in app.bees:
        if b["provider"]!=provider or not b["enabled"]:
            continue
        issue = app.policy_issue(b)
        channel = info
        if b["id"] in protected and not b["attached"]:
            channel = extra
        if not issue and not channel.get("available"):
            issue = channel.get("detail") or "此通道未就绪。"
        if not issue and b.get("attached"):
            issue = app.auto_issue(b)
            if not issue and not any(s.get("id")==b.get("session") for s in info.get("sessions",())):
                issue = "原会话未连接，请在成员设置中重新选择会话。"
        state = "fail" if issue else "ok"
        if not issue and not _model_known(b,channel):
            state,issue = "warn","未在此通道的模型列表中找到所选模型。"
            steps.append("打开成员设置，核对模型或选择默认模型。")
        if issue and status=="ok":
            status="warn"
        members.append(dict(id=b["id"],name=b["name"],role=b["role"],status=state,
                            detail=clean(issue, 180) or ("受控派工" if channel is extra else "连接已就绪")))
    if (status=="ok" and not (extra is not None and desktop)
            and any(c["status"] in ("fail","warn","unknown") for c in rows)):
        status="warn"
    # A successful desktop check is scoped to a validated roster revision.
    # Never use it as evidence about a protected send or an unknown CLI error.
    if (extra is not None and desktop and personal and status == "ok" and protected_rows is None
            and not app.private_mode and info.get("available") is True and not info.get("loading")
            and extra.get("available") is False and extra.get("reason") == "isolated_login"
            and all(_model_known(b, info, require_index=True) and not app.auto_issue(b)
                    for b in team.values() if b["provider"] == "gravity")):
        result["desktopReadyFor"] = saved["revision"]
        detail = "本项目的默认分工使用 Antigravity 桌面端，已连接，无需重复登录。"
        for item in secondary:
            item["optional"] = True
    if not steps and status=="warn" and provider=="cage" and ok:
        steps = ["自动派工可以使用 Claude Code。仅在需要连接已有对话时，打开 Cage 内的 Desktop 并检查消息桥。"]
    if not steps and status!="ok":
        steps = _GUIDE[provider] if not ok else ["检查上方未就绪的成员，并在成员设置中核对接入方式。"]
    actions = [dict(id=opt["id"],label=clean(opt["label"],48)) for opt in info.get("actions", ())
               if opt.get("id")!="refresh_limits" and opt.get("label")]
    report = dict(provider=provider,status=status,detail=detail,checks=rows,steps=list(dict.fromkeys(steps)),
                  members=members,actions=actions,**result)
    if provider == "cage" and not WINDOWS:
        return _desktop_report(app, info, report, team)
    return report


class ConnectionIssue(ValueError):
    def __init__(self, text, report):
        super().__init__(text)
        self.report = report


async def check_protected(app, rows, isolation):
    """Check the channel that will actually run, before any task or paid planner turn."""
    if WINDOWS or not any(b["provider"] == "gravity" for b in rows.values()):
        return
    probe = getattr(app.module("gravity"), "probe_readonly", None)
    if probe is None:  # Custom adapters use their own transport.
        return
    root, generation, scope = app.root, app.generation, app.dispatch_scope()
    info = app.providers.get("gravity", {})
    current = info.get("readonly", {})
    # Use a recent positive diagnostic for a single admission. The actual
    # worker always rechecks credentials and sandbox scope before reading input.
    if not (current.get("available") and 0 <= stamp() - current.get("at", 0) < 60000):
        try:
            current = await asyncio.wait_for(probe(root), 28)
        except Exception:
            current = dict(available=False, detail="无法核实受控派工连接。", steps=["请检查网络，点「重新测试」。"])
        check(not app.closed and not app.switching and generation == app.generation
              and root == app.root and scope == app.dispatch_scope(), "工作间或成员已变化，请重新确认。")
        app.no_work()
        info = app.providers.get("gravity", {})
        info["readonly"] = current | dict(at=stamp())
        app.changed(False)
    if not info.get("available") or not current.get("available") or any(
            not _model_known(b, current) for b in rows.values() if b["provider"] == "gravity"):
        report = _report(app, "gravity", info, protected_rows=rows, isolation=isolation)
        report.update(status="fail")
        if info.get("available") and current.get("available"):
            report.update(detail="隔离通道无法确认所选模型。请在成员设置中核对模型或选择默认模型。")
        raise ConnectionIssue("本次未派工，草稿已保留。请点「测试连接」。" + report["detail"], report)


async def _extra(app, name):
    if name=="local":
        ids = await app.probe_local(dict(app.preferences[name]))
        return dict(available=True, detail=f"本地服务已响应，列出 {len(ids)} 个模型。",
                    models=[dict(id=i) for i in ids],
                    checks=[_check("模型列表","ok" if ids else "warn","仅查询模型列表，未发送对话。")])
    app.sync_extras()
    if not app.runtime_info:
        return dict(available=False,detail="找不到 dsh 或 Node.js。")
    if not app.key_for("dsh"):
        return dict(available=False,detail="dsh 已安装，尚未提供密钥。",
                    steps=["打开「个性化设置 → DeepSeek Harness」。","在密钥输入框输入密钥，点「本次使用」，完成后重新测试。"])
    balance=await app.balance.check_now()
    ready=balance.get("status")=="ready"
    ok=ready and balance.get("available") is True
    return dict(available=ok,detail="dsh 已安装，余额接口可用。" if ok else
                "已连接，余额不足。" if ready else "暂未核实 DeepSeek 账号，请检查网络与密钥。",
                checks=[_check("dsh 和 Node.js","ok","已检测到运行环境。"),
                        _check("余额接口","ok" if ok else "fail","已验证账号。" if ready else "未能验证账号。")],
                steps=["检查 DeepSeek 账号余额后重新测试。"] if ready and not ok else [])


def _retryable(name, info):
    """Only repeat a local status read. Never repeat a model call, mount or login."""
    if info.get("available") or info.get("mountPending") or info.get("mounted") is False:
        return False
    if name == "cage":
        return (info.get("guestReady") is not False and info.get("shared") is not False
                and info.get("codeStatus") not in ("signed_out","conflict")
                and info.get("codeLogin") == "unknown" and not info.get("actions"))
    return name in ("codex","gravity") and not (info.get("checks") or info.get("actions") or info.get("authIssue"))


def _repair_summary(name, before, info, report, changes):
    if name == "cage" and info.get("codeLogin") == "signed_in" and not info.get("authIssue"):
        if before.get("authIssue") or before.get("codeLogin") in ("signed_out","unknown"):
            changes.append("已重新核对 Cage 默认账号，Claude Code 已登录")
        if before.get("mounted") is False and info.get("mounted") is True:
            changes.append("已恢复项目目录访问")
        if before.get("desktopLink") in ("off","unavailable","conflict") and info.get("desktopLink") in ("ready","paired"):
            changes.append("已恢复 Desktop 消息桥")
    if report["status"] == "ok":
        if not changes and before.get("available") is False and info.get("available"):
            changes.append("已重新连接"+PROVIDER[name])
        if changes:
            return dict(status="fixed",detail="。".join(changes)+"。")
        return dict(status="ok",detail="连接正常，无需修复。")
    retry = _retryable(name,info)
    action = "连接暂时无响应，稍后可以再试。" if retry else "仍有需要你确认的步骤，请查看下方说明。"
    return dict(status="retry" if retry else "manual", detail="。".join([*changes,action]))


class ConnectionTest:
    def __init__(self, app, token, repair=False, revision=None):
        self.app,self.token=app,token
        self.repair=repair
        self.revision=revision
        self.cancelled=False
        self.setup_result=self.checked_desktop=None
        self.started=stamp()
        self.root,self.generation=app.root,app.generation
        self.names=tuple(app.selected_sources)
        self.scope=_test_scope(app)
        self.reports={}

    def current(self):
        return (not self.app.closed and not self.app.switching and self.app.root==self.root
                and self.app.generation==self.generation and self.app.connection_test is self)

    def publish(self, done=False):
        if self.current():
            self.app.send(dict(type="connectionResult",token=self.token,root=self.root,at=stamp(),
                               **({"repair":True} if self.repair else {}),
                               **({"desktopSetup":self.setup_result} if done and self.setup_result else {}),
                               reports=[self.reports[n] for n in self.names if n in self.reports],done=done))

    def eligible(self):
        a = self.app
        return (self.repair and self.current() and not (a.jobs or a.stopping or a.configuring or a.pending)
                and self.scope == _test_scope(a))

    def desktop_allowed(self):
        a = self.app
        return (not WINDOWS and self.eligible() and a.source_enabled("cage") and not a.private_mode
                and a.preferences.get("cageDesktopAuto") is True and not a.state.get("desktopLinkRevoked"))

    async def probe(self, name, changes):
        a = self.app
        if name in ("local","dsh"):
            return await _extra(a,name)
        if name=="cage" and self.desktop_allowed() and a.relay.server is None:
            await a.update_relay()
            if a.relay.server is not None:
                changes.append("已恢复本机消息通道")
        if not self.current():
            return None
        info = await a.discover(name,diagnostic=True)
        if not self.eligible() or not info:
            return info
        if _retryable(name,info):
            info = await a.discover(name,diagnostic=True)
            if not info or not self.eligible():
                return info
            if info.get("available"):
                changes.append("重新检查后连接已恢复")
        # The persistent, existing-share-only opt-in is the only permission
        # used here. No configuration action is inferred from a button label.
        if (name=="cage" and self.desktop_allowed() and a.relay.server is not None
                and info.get("desktopProject",{}).get("state")=="switch" and info.get("bridgeVerified") is True
                and info.get("desktopAccount")=="ready" and info.get("guestReady") is True
                and info.get("shared") is True and info.get("mounted") is True and not info.get("mountPending")):
            activate=getattr(a.module(name),"activate_desktop",None)
            choice=next((x["id"] for x in info.get("actions",()) if x.get("id","").startswith("desktop_project_")),None)
            if activate and choice:
                try:
                    await activate(self.root,choice,current=self.desktop_allowed)
                except (OSError,RuntimeError,ValueError):
                    pass  # Always verify the final selection. Never repeat the change.
                if self.desktop_allowed():
                    info=await a.discover(name,diagnostic=True)
                    if info and info.get("desktopProject",{}).get("state")=="ready":
                        changes.append("已匹配现有的 Cage 共享项目")
        return info

    async def one(self, name):
        app=self.app
        changes=[]
        before=dict(app.providers.get(name,{}))
        try:
            if not self.current() or not app.source_enabled(name):
                return
            async with asyncio.timeout(72 if self.repair else 38):
                info=await self.probe(name,changes)
                if not self.current() or not app.source_enabled(name):
                    return
                if info is None:
                    info=dict(available=False,detail="连接状态刚刚变化，请重新测试。")
                self.reports[name]=_report(app,name,info)
                if self.revision and name=="gravity":
                    current=app.providers.get(name,{})
                    probe=info.get("readonly")
                    if probe and probe is current.get("readonly") and type(probe.get("at")) is int:
                        self.checked_desktop=(current,probe,probe["at"])
                if self.repair:
                    self.reports[name]["repair"]=_repair_summary(name,before,info,self.reports[name],changes)
        except Exception as error:
            # Never forward arbitrary CLI output, paths or provider error bodies.
            reason="检查超时。请确认客户端已启动并联网。" if isinstance(error,TimeoutError) else "未能完成连接检查。"
            self.reports[name]=dict(provider=name,status="fail",detail=reason,steps=_GUIDE[name],
                                    checks=[_check("连接检查","fail",reason)],members=[],actions=[])
            if self.repair:
                self.reports[name]["repair"]=dict(status="retry",detail=reason)
            if self.current():
                saved, team = _saved_team(app)
                if saved:
                    self.reports[name]["selected"] = any(b["provider"] == name for b in team.values())
        if self.current() and _test_scope(app)==self.scope and len(self.reports)<len(self.names):
            self.publish()

    def setup_desktop(self):
        """Commit only the option the user selected, synchronously after every probe."""
        app, before = self.app, self.revision
        def result(status, detail, after=before):
            return dict(status=status, before=before, after=after, detail=detail)

        if self.cancelled:
            return result("unchanged", "已取消本次设置，未写入项目默认分配。")
        saved, team = _saved_team(app)
        if not saved or saved["revision"] != before or self.scope != _test_scope(app):
            return result("failed", "项目设置或成员已变化。请核对项目默认分配后重新测试。")
        if (WINDOWS or app.private_mode or app.preference_error or not self.eligible() or app.pipeline):
            return result("failed", "当前协作模式、任务或审批不允许更改项目设置。请核对后重新测试。")
        info = app.providers.get("gravity", {})
        observed, probe, at = self.checked_desktop or (None, None, 0)
        if (observed is not info or info.get("loading") or info.get("refreshing")
                or info.get("readonly") is not probe or probe.get("at") != at
                or at < self.started or not 0 <= stamp()-at < 60000):
            detail = "没有取得本轮有效的 Antigravity 检查结果。请重新测试连接。"
            if observed is not None:
                self.reports["gravity"] = dict(provider="gravity", status="unknown", selected=True, detail=detail,
                    checks=[], steps=["请重新测试当前项目的桌面连接。"], members=[], actions=[],
                    repair=dict(status="retry", detail=detail))
            return result("failed", detail)
        if info.get("available") is not True:
            return result("failed", "请先在 Antigravity 中打开并连接当前项目，然后重新测试。")
        if probe.get("available") is True:
            return result("unchanged", "隔离通道已通过检查，保留原项目设置和临时子智能体。")
        # Check both this request's result and the live roster. A second
        # discovery, lost desktop or different model invalidates the offer.
        if (self.reports.get("gravity", {}).get("desktopRevision") != before
                or _report(app, "gravity", info).get("desktopRevision") != before):
            return result("failed", "当前分工不能切换到桌面端。请核对隔离检查、模型和审批要求，或改选可用成员。")
        for member in team.values():
            provider = member["provider"]
            report = self.reports.get(provider, {})
            if (app.auto_issue(member) or not _model_known(member, app.providers.get(provider, {}), require_index=True)
                    or provider != "gravity" and report.get("status") not in ("ok", "warn")):
                return result("failed", "仍有项目成员未通过连接或模型检查。请核对成员和模型后重新测试。")
        try:
            app.save_project_dispatch(dict(projectDefault=True, dispatchScope=app.dispatch_scope(),
                expectedRevision=before, leader=saved["leader"], members=saved["members"],
                dispatchDefaults=saved["defaults"] | dict(helperLimit=0)))
        except (OSError, ValueError, RuntimeError):
            return result("failed", "项目设置保存失败。请核对项目设置和本地存储后重试。")
        detail = "本项目已关闭临时子智能体，桌面通道检查通过。未发送任务，隔离执行仍受限。"
        self.reports["gravity"] = _report(app, "gravity", info) | dict(repair=dict(status="fixed", detail=detail))
        return result("applied", detail, app.state["projectDispatch"]["revision"])

    async def run(self):
        self.publish()
        await asyncio.gather(*(self.one(n) for n in self.names))
        if not self.current():
            return
        if self.revision:
            if _test_scope(self.app)!=self.scope:
                self.reports.clear()
            self.setup_result=self.setup_desktop()
            self.checked_desktop=None
        elif _test_scope(self.app)!=self.scope:
            self.app.send(dict(type="notice", request="testConnections", token=self.token, error=True,
                               text="项目成员或连接设置已变化，请重新测试。"))
            return
        # Clear only past local failures, and only for members verified now.
        # Historical steps and live remote errors keep their own evidence.
        for report in self.reports.values():
            for member in report["members"]:
                live = self.app.live(member["id"])
                if (member["status"]=="ok" and live.get("status")=="error"
                        and not self.app.jobs and not self.app.stopping):
                    live.update(status="idle", lastOutcome="error")
        self.app.flush()
        self.publish(True)


def start(app, params):
    token, repair = params.get("token"), params.get("repair", False)
    check(type(token) is str and 0<len(token)<=64, "测试编号无效，请重新测试。")
    previous=app.connection_test
    if "cancelDesktopSetup" in params:
        check(params["cancelDesktopSetup"] is True and
              params.keys() <= {"action","root","token","cancelDesktopSetup"}, "取消设置参数无效。")
        if (previous and previous.current() and previous.token == token and previous.revision
                and not previous.setup_result):
            previous.cancelled=True
        return
    app.no_work()
    check(type(repair) is bool, "请选择测试连接或一键检查并修复。")
    check(not repair or not app.pending, "请先处理当前审批，再检查并修复。")
    revision=None
    if "desktopSetup" in params:
        setup=params["desktopSetup"]
        check(repair and params.keys() <= {"action","root","token","repair","desktopSetup"} and
              type(setup) is dict and setup.keys()=={"revision"} and
              type(setup["revision"]) is str and re.fullmatch(r"[0-9a-f]{64}",setup["revision"]),
              "请核对本项目默认分配后再执行一键设置并复测。")
        revision=setup["revision"]
        if previous and previous.current() and previous.cancelled and previous.token==token:
            check(not previous.setup_result, "这次设置已取消，请重新检查后再选择。")
            return
    if previous and previous.current() and app.connection_job and not app.connection_job.done():
        if (previous.scope == _test_scope(app) and previous.repair == repair and previous.revision==revision
                and (not revision or previous.token==token)):
            previous.token=token
            previous.publish()
            return
        app.connection_job.cancel()
    app.connection_test=ConnectionTest(app,token,repair,revision)
    app.connection_job=app.launch(app.connection_test.run())
