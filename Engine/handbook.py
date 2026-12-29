"""Per-member, local Markdown. Read only on enrollment, edits and task boundaries."""
import os
from pathlib import Path
import re
import stat
import tempfile

from common import ROLE, PROVIDER, check, clean, digest, private_folder
import winpaths

TEMPLATES = Path(__file__).with_name("Handbook")
BOUNDARY = "<!-- The Hivemind · 上方身份由成员设置更新，以下职责可编辑 -->\n"
ROLE_LIMIT, GUIDE_LIMIT = 2400, 4200
# Recognize only verbatim stock text. Existing files and custom notes stay on disk.
PREVIOUS_DEFAULTS = {
    "king": (429, "cfe1b35f936c8746b5e82c3a430cdbf45181d3fd4d7d02b0bb1e1ce0366ed21e"),
    "liaison": (424, "a608d109a3969be5dd8218d35871a2a7644f090e71c2948609d6d86a35907403"),
    "Models": (2273, "c7a487a328bad76e9c98b2e836033bd80d4257dddb187ab21e61b2c352595f1d")
}


# Preserve edited Markdown and recognize earlier stock openings at prompt time only.
PRE_TREE = {
    "king": (510, "3b981e5ac1488f947c0ba75d5d28a26c8a17207eb195a82db5cffd95ff0907ac"),
    "worker": (428, "6d36bfaab02d950fa10dadc3223de10fc762d22ff61608544c0283928da1b677"),
    "review": (412, "6c054189f9e79373c2c39b080e8e497c285aadf642e835e3179f70c44096ad18"),
    "Models": (2798, "9d518b2fe299a63541584b2259f0a7777a4ad26d869a7c762f9301fdf2a449f9"),
}


def current_text(body, name, defaults):
    for edition in (PRE_TREE, PREVIOUS_DEFAULTS):
        length, expected = edition.get(name, (0, ""))
        if length and digest(body[:length]) == expected:
            return defaults[name] + body[length:]
    return body


def plain(value, limit=140):
    return clean(" ".join(str(value or "").split()), limit)


def model_hint(b, providers):
    """Never infer a fixed version from a rolling alias or an old usage event."""
    engine = b["provider"]
    data = providers.get(engine, {})
    choice = b.get("model", "")
    if b.get("attached") and b.get("session") and engine in ("codex", "gravity"):
        bound = next((s for s in data.get("sessions", ()) if s["id"] == b["session"]), {})
        chosen = "原会话" + (" " + plain(bound["model"]) if bound.get("model") else "")
    else:
        chosen = choice or ("设置默认" if engine in ("dsh","local") else "账号默认")
        selected = next((m for m in data.get("models", ()) if m.get("id") == choice), {})
        resolved = selected.get("resolved") or (data.get("defaultModel") if not choice else "")
        if resolved and resolved != choice:
            chosen += "（当前 " + plain(resolved) + "）"
    latest = b.get("usage", {}).get("model")
    if latest and latest not in chosen:
        chosen += "，上次上报 " + plain(latest)
    return PROVIDER[engine] + " · " + plain(chosen, 200)


def profile_header(b, bees):
    boss = next((p["name"] for p in bees if p["id"] == b.get("parent")), "")
    if b["role"] == "king":
        reporting = "向用户汇报"
    elif boss:
        reporting = f"上级 {boss}"
    else:
        reporting = "向本次任务负责人汇报"
    scope = ("按分工提交修改文件的提案，须逐级审批，主管终审后由工作台写入" if b["role"] == "worker" and b["write"]
             else "只读，不修改项目文件")
    setting = "账号默认"
    if b["provider"] in ("local", "dsh"):
        scope, setting = "只处理派工文字，不操作文件和项目工具", "设置默认"
    duty = plain(b.get("duty"), 1000)
    return (f'# {b["name"]} · {ROLE[b["role"]]}\n\n'
            f'- {reporting}\n- 运行端与设置　{PROVIDER[b["provider"]]} · {plain(b["model"]) or setting}\n'
            f'- 工作范围　{scope}\n- 个人分工　{duty or "按以下职责和本轮任务执行"}\n')


def _read(path):
    try:
        # POSIX: O_NOFOLLOW. Windows: lstat + same-file check, rejecting reparse points.
        fd = winpaths.open_regular(path)
    except FileNotFoundError:
        return None
    except OSError:
        raise ValueError("无法读取岗位文件，请检查文件权限和链接。") from None
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        check(stat.S_ISREG(info.st_mode) and winpaths.owner_ok(info) and info.st_nlink == 1,
              "岗位文件需要是当前用户的独立文本文件。")
        raw = stream.read(32_769)
    check(len(raw) <= 32_768, "岗位文件太大。")
    try:
        return raw.decode("utf-8-sig").replace("\r\n","\n")
    except UnicodeError:
        raise ValueError("请将岗位文件保存为 UTF-8 文本。") from None


def _replace(path, raw, expected):
    tmp = None
    try:
        # newline="": write "\n" verbatim, so Windows never turns "\r\n" into "\r\r\n".
        # Close before replace/unlink, which Windows refuses on an open file.
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", newline="", dir=path.parent,
                                         delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(raw)
            stream.flush()
        check(_read(path) == expected, "文件刚刚被修改，请重新打开。")
        winpaths.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def _body(text, limit):
    check(isinstance(text, str) and text.strip() and "\x00" not in text, "Markdown 不能为空或含空字符。")
    text = text.replace("\r\n", "\n")  # Editors on Windows submit CRLF; files are stored with LF.
    check(BOUNDARY.strip() not in text and len(text.strip()) <= limit, f"Markdown 正文限 {limit} 字。")
    return text.strip()


class Books:
    def __init__(self, home):
        self.home = Path(home) / "handbooks"
        self.defaults = {k:(TEMPLATES / (k + ".md")).read_text(encoding="utf8").strip()
                         for k in (*ROLE, "Models")}

    def folder(self, root):
        check(root, "请先打开工作间。")
        private_folder(self.home)
        folder = self.home / digest(root)
        private_folder(folder)
        return folder

    def path(self, root, b=None):
        folder = self.folder(root)
        if b is None:
            return folder / "Supervisor-Models.md"
        ident = b["id"]
        check(isinstance(ident, str) and re.fullmatch("[A-Za-z0-9_-]{1,64}",ident),
              "成员编号无效，无法定位岗位文件。")
        # The ID keeps two independent workers separate even after renaming.
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", b["name"])[:26].strip(". ") or ROLE[b["role"]]
        return folder / f"{name}--{ident}.md"

    def read(self, root, bees, b=None, before=None, *, sync=False, for_editor=True):
        path = self.path(root, b)
        template = self.defaults[b["role"] if b else "Models"]
        header = profile_header(b, bees) if b else ""
        limit = ROLE_LIMIT if b else GUIDE_LIMIT
        original = _read(path)
        prior = None
        if b and before and before["id"] == b["id"] and before["name"] != b["name"]:
            prior = self.path(root, before)
            if prior != path and original is None and _read(prior) is not None:
                check(not path.exists() and not path.is_symlink() and not winpaths.is_link_like(path),
                      "名称已存在，岗位文件未改名。")
                prior.rename(path)
                original = _read(path)
        if original is None:
            body = template
        else:
            body = original.split(BOUNDARY,1)[-1] if b else original
            if b and before and b["role"] != before["role"]:
                body = current_text(body.strip(), before["role"], self.defaults)
                old = self.defaults[before["role"]]
                if body.strip().startswith(old):
                    body = template + body.strip()[len(old):]
        body = _body(body, limit)
        prefix = header + "\n" + BOUNDARY + "\n" if b else ""
        raw = prefix + body + "\n"
        # Opening an existing project must not rewrite old headers solely to
        # change the wording of the write grant. Show the current rules in memory.
        legacy = raw.replace("按分工提交修改文件的提案，须逐级审批，主管终审后由工作台写入",
                             "只有明确派给我的执行步骤才能在项目内修改文件", 1)
        if original is None or (sync and b and BOUNDARY in original and original not in (raw, legacy)):
            _replace(path, raw, original)
            original = raw
        row = dict(header=header, body=body, filename=path.name, revision=digest(original),
                   limit=limit, template=template, path=str(path))
        if for_editor and not sync and b and b["role"] == "review":
            # Optional, app-owned copy for the editor. Never merge at enrollment or dispatch.
            try:
                row["noviceTemplate"] = _body((TEMPLATES / "novice.md").read_text(encoding="utf8"), ROLE_LIMIT)
            except (OSError, ValueError):
                pass  # A missing add-on must not prevent editing the original duties.
        return row

    def save(self, root, bees, b, body, revision):
        current = self.read(root, bees, b, for_editor=False)
        check(current["revision"] == revision, "此 Markdown 已在别处修改，未覆盖。请重新打开。")
        text = _body(body, current["limit"])
        prefix = current["header"] + "\n" + BOUNDARY + "\n" if b else ""
        path = self.path(root,b)
        old = _read(path)
        check(old is not None and digest(old) == revision, "此 Markdown 已在别处修改，未覆盖。")
        _replace(path, prefix + text + "\n", old)

    def sync(self, root, bees, previous=()):
        old = {b["id"]:b for b in previous}
        self.read(root, bees)
        for b in bees:
            self.read(root, bees, b, old.get(b["id"]), sync=True)

    def role(self, root, bees, b):
        row = self.read(root, bees, b, for_editor=False)
        return clean(row["header"] + "\n" + current_text(row["body"], b["role"], self.defaults), 4500)

    def guide(self, root, bees):
        return clean(current_text(self.read(root, bees)["body"], "Models", self.defaults), GUIDE_LIMIT)

