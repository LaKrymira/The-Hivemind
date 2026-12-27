"""DeepSeek Harness (dsh) headless adapter for The Hivemind.

Each ``run`` performs exactly one isolated, read-only, tool-less headless
invocation of the official ``dsh`` CLI (verified against
@deepseek-ai/dsh 0.3.0-rc.4)::

    dsh --profile headless --patch <private>/readonly.yml --json \
        --permission-mode read-only --approval-policy never -

The task is written to stdin (with a trailing newline) and stdin is closed.
Only public NDJSON on stdout is parsed; stderr is discarded. Only a matching
``{type:'final', reason:{kind:'completed'}}`` event combined with exit status
0 counts as delivery. Every turn is independent (no session reuse).

Settings are supplied by the upper layer in ``bee["settings"]``:
``path`` (verified absolute path), ``node`` (absolute node path or ""),
``apiKey`` (credential for this turn or ""), ``model`` (selected model or "").
This module never searches for executables or reads credential stores.

Windows: only ``node.exe`` + the official ``lib/bin.js`` (no ``dsh.cmd``/shell),
a hidden console (CREATE_NO_WINDOW) and a kill-on-close Job Object in place of
a POSIX process group. The private environment adds SYSTEMROOT/WINDIR and
points USERPROFILE/APPDATA/LOCALAPPDATA/TEMP into the private directory.
"""

from __future__ import annotations

import asyncio
import json
import ntpath
import os
from pathlib import Path
import re
import signal
import tempfile
from typing import Any, Callable

from . import wincli, winjob

DEFAULT_MODEL = "deepseek-flash"
MAX_LINE_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 8 * 1024 * 1024
DEFAULT_TIMEOUT = 1800.0
TERM_GRACE = 3.0
SYSTEM_PATH = ("/usr/bin", "/bin", "/usr/sbin", "/sbin")
PATCH_NAME = "readonly.yml"

MISSING_KEY = "未配置 DeepSeek API 密钥，请在个性化设置中录入后重试。"

_MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_KIND_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,31}")
# Used only to classify failures; matched text is never shown.
_BALANCE_RE = re.compile(r"\b402\b|insufficient[ _-]?balance|payment[ _-]?required", re.I)
_AUTH_RE = re.compile(
    r"\b40[13]\b|unauthori[sz]ed|unauthenticated|authenticat|invalid[ _-]?api[ _-]?key|api[ _-]?key",
    re.I,
)


def valid_model(model: str) -> bool:
    return bool(_MODEL_RE.fullmatch(model))


def build_patch(model: str) -> list[dict[str, Any]]:
    """Profile patch: all native tools disabled, fixed model, no extras."""
    return [
        {"id": "tool-registry-native", "config": {"allow": []}},
        {"id": "agent-default-model", "config": {"provider": "deepseek-official", "model": model}},
        {"id": "session-title-llm", "disabled": True},
        {"id": "agent-instructions", "disabled": True},
        {"id": "llm-retry", "disabled": True},
    ]


async def discover(workspace: str) -> dict:
    # No filesystem access, no command lookup, no account data.
    return {
        "available": True,
        "detail": "DeepSeek Harness 只读 headless：每轮独立运行，不使用工具；程序路径与密钥由个性化设置提供。",
        "models": [
            {"id": "", "label": f"默认（{DEFAULT_MODEL}）"},
            {"id": DEFAULT_MODEL, "label": DEFAULT_MODEL},
        ],
        "sessions": [],
        "actions": [],
    }


class _DshError(Exception):
    """Failure with a concise, public Chinese message."""


def _count(value: Any) -> int | None:
    if type(value) is int and 0 <= value < 10**14:
        return value
    return None


class _Turn:
    def __init__(self) -> None:
        self.session_id: str | None = None
        self.protocol_bad = False
        self.final_seen = False
        self.final_kind: str | None = None
        self.completed_text: str | None = None
        self.auth_error = False
        self.balance_error = False
        self.input = 0
        self.output = 0
        self.total = 0
        self.cached = 0
        self.complete_cache = True
        self.incomplete = False
        self.last_step = None
        self.steps = 0


class Adapter:
    steer_supported = False

    def __init__(self, workspace: str, bee: dict, emit: Callable[[dict], None]) -> None:
        # Only used to exclude project-relative runtimes. Never passed to dsh.
        self.workspace = workspace
        self.bee = bee if isinstance(bee, dict) else {}
        self.emit = emit
        self.timeout = DEFAULT_TIMEOUT
        self.max_line = MAX_LINE_BYTES
        self.max_total = MAX_TOTAL_BYTES
        self.term_grace = TERM_GRACE
        self._proc: asyncio.subprocess.Process | None = None
        self._busy = False
        self._cancelled = False
        self._closed = False

    # ------------------------------------------------------------------ API

    async def run(self, prompt: str) -> str:
        if self._closed:
            raise Exception("DSH 适配器已关闭。")
        if self._busy:
            raise Exception("DSH 上一轮仍在运行。")
        if self.bee.get("session"):
            raise Exception("DSH 适配器每轮独立运行，不支持续接已有会话。")
        if not isinstance(prompt, str) or not prompt.strip():
            raise Exception("任务内容为空。")
        cfg = self._settings()
        self._busy = True
        self._cancelled = False
        try:
            return await self._run_turn(prompt, cfg)
        except _DshError as exc:
            raise Exception(str(exc)) from None
        finally:
            self._busy = False

    async def steer(self, text: str) -> bool:
        return False

    async def cancel(self) -> None:
        if self._busy:
            self._cancelled = True
        proc = self._proc
        if proc is None:
            return
        await self._terminate(proc)
        if proc.returncode is None:
            raise Exception("无法中止 DSH 进程。")

    async def close(self) -> None:
        self._closed = True
        await self.cancel()

    # ------------------------------------------------------------ internals

    def _emit(self, event: dict) -> None:
        try:
            self.emit(event)
        except Exception:
            pass

    def _settings(self) -> dict[str, str]:
        s = self.bee.get("settings")
        if not isinstance(s, dict):
            s = {}
        key = s.get("apiKey")
        key = key.strip() if isinstance(key, str) else ""
        if not key:
            raise Exception(MISSING_KEY)
        if any(ord(c) < 32 or ord(c) == 127 for c in key):
            raise Exception("DeepSeek API 密钥格式无效，请在个性化设置中重新录入。")

        path = s.get("path")
        if not isinstance(path, str) or not path or "\x00" in path or not os.path.isabs(path):
            raise Exception("DSH 程序路径未配置或不是绝对路径，请在个性化设置中检查。")
        node = s.get("node") or ""
        if not isinstance(node, str) or (node and ("\x00" in node or not os.path.isabs(node))):
            raise Exception("node 路径不是绝对路径，请在个性化设置中检查。")
        if wincli.IS_WINDOWS:
            command = wincli.dsh_command(self.workspace, path, node)
            if not command:
                raise Exception("请使用项目外的官方 DSH 包 lib/bin.js 和已安装的 node.exe，未发送凭据。")
            node, path = command

        model = ""
        for candidate in (self.bee.get("model"), s.get("model")):
            if isinstance(candidate, str) and candidate.strip():
                model = candidate.strip()
                break
        model = model or DEFAULT_MODEL
        if not _MODEL_RE.fullmatch(model):
            raise Exception("模型 ID 含不允许的字符，请重新选择模型。")
        return {"key": key, "path": path, "node": node, "model": model}

    @staticmethod
    def _prepare(root: str, model: str) -> dict[str, str]:
        os.chmod(root, 0o700)
        names = {
            "home": "home",
            "dsh": "dsh-home",
            "tmp": "tmp",
            "work": "work",
            "config": "xdg/config",
            "cache": "xdg/cache",
            "data": "xdg/data",
            "state": "xdg/state",
            "runtime": "xdg/runtime",
        }
        if wincli.IS_WINDOWS:
            # Per-user profile folders that Node/npm consult on Windows.
            names.update(appdata="home/AppData/Roaming", localappdata="home/AppData/Local")
        os.mkdir(os.path.join(root, "xdg"), 0o700)
        dirs: dict[str, str] = {}
        for k, rel in names.items():
            p = os.path.join(root, *rel.split("/"))
            if k == "appdata":
                os.mkdir(os.path.dirname(p), 0o700)
            os.mkdir(p, 0o700)
            dirs[k] = p
        patch_path = os.path.join(root, PATCH_NAME)
        body = json.dumps(build_patch(model), ensure_ascii=False, indent=2) + "\n"
        flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
                 | getattr(os, "O_BINARY", 0))
        fd = os.open(patch_path, flags, 0o600)
        try:
            # Python 3.12 has no os.fchmod on Windows; the per-user temp ACL applies there.
            if hasattr(os, "fchmod"):
                os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fd = -1
                fh.write(body)
        finally:
            if fd >= 0:
                os.close(fd)
        dirs["patch"] = patch_path
        return dirs

    @staticmethod
    def _env(dirs: dict[str, str], node: str, key: str) -> dict[str, str]:
        if wincli.IS_WINDOWS:
            return Adapter._windows_env(dirs, node, key)
        path_entries: list[str] = []
        if node:
            path_entries.append(os.path.dirname(node))
        for p in SYSTEM_PATH:
            if p not in path_entries:
                path_entries.append(p)
        return {
            "HOME": dirs["home"],
            "DSH_HOME": dirs["dsh"],
            "TMPDIR": dirs["tmp"],
            "XDG_CONFIG_HOME": dirs["config"],
            "XDG_CACHE_HOME": dirs["cache"],
            "XDG_DATA_HOME": dirs["data"],
            "XDG_STATE_HOME": dirs["state"],
            "XDG_RUNTIME_DIR": dirs["runtime"],
            "PATH": ":".join(path_entries),
            "DEEPSEEK_API_KEY": key,
            "DSH_PERMISSION_MODE": "read-only",
            "DSH_TELEMETRY_DISABLED": "1",
        }

    @staticmethod
    def _windows_env(dirs: dict[str, str], node: str, key: str, sysroot: str | None = None) -> dict[str, str]:
        """Same isolation as POSIX; nothing inherited except the fixed system root."""
        sysroot = sysroot or wincli.system_root()
        path_entries = [ntpath.dirname(node)] if node else []
        system32 = sysroot.rstrip("\\/") + "\\System32"
        if system32 not in path_entries:
            path_entries.append(system32)
        return {
            "HOME": dirs["home"],
            "USERPROFILE": dirs["home"],
            "APPDATA": dirs["appdata"],
            "LOCALAPPDATA": dirs["localappdata"],
            "DSH_HOME": dirs["dsh"],
            "TMPDIR": dirs["tmp"],
            "TEMP": dirs["tmp"],
            "TMP": dirs["tmp"],
            "XDG_CONFIG_HOME": dirs["config"],
            "XDG_CACHE_HOME": dirs["cache"],
            "XDG_DATA_HOME": dirs["data"],
            "XDG_STATE_HOME": dirs["state"],
            "XDG_RUNTIME_DIR": dirs["runtime"],
            # Node/libuv and Windows crypto need these to start.
            "SYSTEMROOT": sysroot,
            "WINDIR": sysroot,
            "PATH": ";".join(path_entries),
            "DEEPSEEK_API_KEY": key,
            "DSH_PERMISSION_MODE": "read-only",
            "DSH_TELEMETRY_DISABLED": "1",
        }

    @staticmethod
    def _argv(path: str, node: str, patch: str) -> list[str]:
        base = [node, path] if node else [path]
        return base + [
            "--profile", "headless",
            "--patch", patch,
            "--json",
            "--permission-mode", "read-only",
            "--approval-policy", "never",
            "-",
        ]

    async def _run_turn(self, prompt: str, cfg: dict[str, str]) -> str:
        turn = _Turn()
        data = (prompt if prompt.endswith("\n") else prompt + "\n").encode("utf-8")
        if wincli.IS_WINDOWS and Path(tempfile.gettempdir()).resolve().is_relative_to(Path(self.workspace).resolve()):
            raise _DshError("DSH 临时目录位于项目内，未启动程序或发送凭据。")
        with tempfile.TemporaryDirectory(prefix="hivemind-dsh-", ignore_cleanup_errors=True) as root:
            try:
                dirs = self._prepare(root, cfg["model"])
            except OSError:
                raise _DshError("无法创建 DSH 私有临时目录。") from None
            env = self._env(dirs, cfg["node"], cfg["key"])
            argv = self._argv(cfg["path"], cfg["node"], dirs["patch"])
            self._emit({"type": "status", "text": "DSH 只读运行中"})
            try:
                proc = await winjob.spawn(
                    *argv,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                    cwd=dirs["work"],
                    env=env,
                    start_new_session=True,
                )
            except (OSError, ValueError, NotImplementedError):
                raise _DshError("无法启动 DSH，请在个性化设置中检查程序路径。") from None
            self._proc = proc
            writer = asyncio.create_task(self._feed(proc, data))
            try:
                if self._cancelled:
                    raise _DshError("DSH 本轮已取消。")
                try:
                    async with asyncio.timeout(self.timeout):
                        await self._read(proc, turn, cfg["model"])
                        rc = await proc.wait()
                except TimeoutError:
                    raise _DshError(
                        f"DSH 运行超过 {int(self.timeout)} 秒未完成，已终止本轮（未自动重试）。"
                    ) from None
            finally:
                try:
                    writer.cancel()
                    await asyncio.gather(writer, return_exceptions=True)
                    await self._terminate(proc)
                finally:
                    winjob.release(proc)
                    self._proc = None
        return self._result(turn, rc, cfg["key"])

    @staticmethod
    async def _feed(proc: asyncio.subprocess.Process, data: bytes) -> None:
        stdin = proc.stdin
        if stdin is None:
            return
        try:
            stdin.write(data)
            await stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            try:
                stdin.close()
            except Exception:
                pass

    async def _read(self, proc: asyncio.subprocess.Process, turn: _Turn, model: str) -> None:
        stdout = proc.stdout
        assert stdout is not None
        buf = bytearray()
        total = 0
        while True:
            chunk = await stdout.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > self.max_total:
                raise _DshError("DSH 输出超出总大小限制，已终止本轮。")
            buf += chunk
            while True:
                i = buf.find(b"\n")
                if i < 0:
                    break
                if i > self.max_line:
                    raise _DshError("DSH 单行输出超出大小限制，已终止本轮。")
                line = bytes(buf[:i])
                del buf[: i + 1]
                self._handle_line(line, turn, model)
            if len(buf) > self.max_line:
                raise _DshError("DSH 单行输出超出大小限制，已终止本轮。")
        if buf:
            self._handle_line(bytes(buf), turn, model)

    @staticmethod
    def _classify(turn: _Turn, event: dict) -> None:
        try:
            blob = json.dumps(event, ensure_ascii=False)[:65536]
        except (TypeError, ValueError):
            return
        if _BALANCE_RE.search(blob):
            turn.balance_error = True
        elif _AUTH_RE.search(blob):
            turn.auth_error = True

    def _handle_line(self, raw: bytes, turn: _Turn, model: str) -> None:
        line = raw.strip()
        if not line:
            return
        try:
            event = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            return  # Non-JSON output is ignored, never forwarded.
        if not isinstance(event, dict):
            return
        kind = event.get("type")

        if turn.session_id is None:
            if turn.protocol_bad:
                if kind == "error":
                    self._classify(turn, event)
                return
            sid = event.get("sessionId")
            if kind == "session" and isinstance(sid, str) and sid:
                turn.session_id = sid
            else:
                turn.protocol_bad = True
                if kind == "error":
                    self._classify(turn, event)
            return

        if kind == "status":
            if event.get("phase") == "step_end":
                # Ordered headless stream. Retries are included in step_end.
                # Repeated samples for an identified step must not be re-billed.
                key = (_count(event.get("turn")), _count(event.get("step")))
                if None not in key:
                    if turn.last_step is not None and key <= turn.last_step:
                        return
                    turn.last_step = key
                self._add_usage(turn, event.get("usage"), model)
        elif kind == "final":
            if event.get("sessionId") != turn.session_id:
                return
            turn.final_seen = True
            reason = event.get("reason")
            rkind = reason.get("kind") if isinstance(reason, dict) else None
            text = event.get("text")
            if rkind == "completed" and isinstance(text, str):
                turn.final_kind = "completed"
                turn.completed_text = text
            else:
                turn.final_kind = rkind if isinstance(rkind, str) else None
                turn.completed_text = None
                self._classify(turn, event)
        elif kind == "error":
            self._classify(turn, event)
        # thinking / text / tool / anything else: never forwarded.

    def _add_usage(self, turn: _Turn, usage: Any, model: str) -> None:
        usage = usage if isinstance(usage, dict) else {}
        inp = _count(usage.get("inputTokens"))
        out = _count(usage.get("outputTokens"))
        if inp is None or out is None:
            turn.incomplete = True
            self._emit(dict(type="usage", scope="turn", model=model, incomplete=True))
            return
        cache_read = _count(usage.get("cacheReadTokens"))
        cache_write = _count(usage.get("cacheWriteTokens")) or 0
        step_in = (inp or 0) + (cache_read or 0) + cache_write
        step_out = out or 0
        step_total = _count(usage.get("totalTokens"))
        if step_total is None:
            step_total = step_in + step_out
        turn.steps += 1
        turn.input += step_in
        turn.output += step_out
        turn.total += step_total
        if cache_read is None:
            turn.complete_cache = False
        else:
            turn.cached += cache_read
        event = {
            "type": "usage",
            "scope": "turn",
            "model": model,
            "input": turn.input,
            "output": turn.output,
            "total": turn.total,
        }
        if turn.complete_cache:
            event["cached"] = turn.cached
        if turn.incomplete:
            event["incomplete"] = True
        self._emit(event)

    def _result(self, turn: _Turn, rc: int, key: str) -> str:
        if self._cancelled:
            raise _DshError("DSH 本轮已取消。")
        if turn.final_kind == "completed" and turn.completed_text is not None and rc == 0:
            text = turn.completed_text
            if key and key in text:
                text = text.replace(key, "[已隐去]")
            if not text.strip():
                raise _DshError("DSH 已完成但未返回可用答复。")
            return text
        if turn.balance_error:
            raise _DshError("DeepSeek 账户余额不足或需付费，请检查账户后重试。")
        if turn.auth_error:
            raise _DshError("DeepSeek 凭据无效或无权限，请在个性化设置中检查 API 密钥。")
        if turn.protocol_bad or turn.session_id is None:
            raise _DshError("DSH 输出格式不符合预期（未收到本轮会话信息），可能是启动失败或版本不兼容。")
        if turn.final_seen and turn.final_kind != "completed":
            kind = turn.final_kind if turn.final_kind and _KIND_RE.fullmatch(turn.final_kind) else "未知原因"
            raise _DshError(f"DSH 本轮未完成（{kind}）。")
        if rc != 0:
            raise _DshError(f"DSH 进程异常退出（退出码 {rc}），本轮不视为完成。")
        raise _DshError("DSH 未返回本轮最终答复。")

    async def _terminate(self, proc: asyncio.subprocess.Process) -> None:
        if wincli.IS_WINDOWS:
            if proc.returncode is None:
                try:
                    await winjob.stop(proc)
                except OSError:
                    raise _DshError("无法确认 DSH 已停止，请在任务管理器核对。") from None
            else:
                winjob.release(proc)
            return
        pgid = proc.pid
        if proc.returncode is None:
            self._signal_group(pgid, proc, signal.SIGTERM)
            try:
                await asyncio.wait_for(proc.wait(), self.term_grace)
            except TimeoutError:
                self._signal_group(pgid, proc, signal.SIGKILL)
                await proc.wait()
        # Sweep any remaining members of this turn's process group.
        try:
            os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    @staticmethod
    def _signal_group(pgid: int, proc: asyncio.subprocess.Process, sig: int) -> None:
        try:
            os.killpg(pgid, sig)
            return
        except ProcessLookupError:
            return
        except PermissionError:
            pass
        try:
            proc.send_signal(sig)
        except ProcessLookupError:
            pass
