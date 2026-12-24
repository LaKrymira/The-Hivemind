"""本地模型推理适配器（OpenAI 兼容接口：Ollama、LM Studio、llama.cpp）。

只用标准库和 asyncio 原生连接。只连接本机回环地址，不走代理，不跟随重定向，
每轮只发送一次请求。错误信息为中文，不回显服务器原文和 API Key。
"""
from __future__ import annotations

import asyncio
import json
import re
import ssl
import string
from typing import Callable
from urllib.parse import urlsplit

__all__ = ["Adapter", "LocalError", "discover", "list_models", "validate_base", "DEFAULT_BASE"]

DEFAULT_BASE = "http://127.0.0.1:11434/v1"
# 主机名到实际连接地址的固定映射：localhost 不经过 DNS / hosts 文件解析。
_HOSTS = {"127.0.0.1": "127.0.0.1", "localhost": "127.0.0.1", "::1": "::1"}

CONNECT_TIMEOUT = 10.0
TOTAL_TIMEOUT = 600.0
LIST_TIMEOUT = 15.0
HEADER_CAP = 64 * 1024
JSON_CAP = 4 * 1024 * 1024
STREAM_CAP = 16 * 1024 * 1024
LINE_CAP = 1024 * 1024
REQUEST_CAP = 8 * 1024 * 1024
MAX_PROMPT = 200_000
MAX_SYSTEM = 8_000
MAX_TURNS = 6
MAX_HISTORY_CHARS = 24_000
MAX_MODELS = 500

_MODEL_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._:/@+\-]{0,199}")
_PATH_RE = re.compile(r"(?:/[A-Za-z0-9._~\-]*)*")
_STATUS_RE = re.compile(rb"HTTP/1\.[01] (\d{3})(?: [^\r\n]*)?\r?\n")
_HEX_RE = re.compile(rb"[0-9A-Fa-f]{1,15}")
_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)


class LocalError(Exception):
    """简短的中文失败原因，不含服务器原文或凭据。"""


# ---------------------------------------------------------------- 地址与设置

def validate_base(url: str) -> str:
    """校验并规范化 baseURL；空字符串视为默认地址。"""
    if url is None or url == "":
        url = DEFAULT_BASE
    if not isinstance(url, str) or len(url) > 2048 or any(not 0x21 <= ord(c) <= 0x7E for c in url):
        raise LocalError("模型服务地址无效")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise LocalError("模型服务地址无效") from None
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise LocalError("模型服务地址只允许 http 或 https")
    if "@" in parts.netloc or parts.username is not None or parts.password is not None:
        raise LocalError("模型服务地址不得包含凭据")
    if parts.query or parts.fragment or "?" in url or "#" in url:
        raise LocalError("模型服务地址不得包含查询参数或片段")
    host = parts.hostname or ""
    if host not in _HOSTS:
        raise LocalError("模型服务地址只允许 127.0.0.1、::1 或 localhost")
    if port == 0:
        raise LocalError("模型服务端口无效")
    hostpart = "[::1]" if host == "::1" else host
    netloc = hostpart + (f":{port}" if port is not None else "")
    if netloc != parts.netloc.lower():
        raise LocalError("模型服务地址无效")
    path = parts.path
    if not _PATH_RE.fullmatch(path) or any(seg in (".", "..") for seg in path.split("/")):
        raise LocalError("模型服务地址路径无效")
    return f"{scheme}://{netloc}{path.rstrip('/')}"


class _Config:
    __slots__ = ("base", "model", "window", "system", "timeout", "stream", "_key")

    def __repr__(self) -> str:  # 不暴露 API Key
        return f"<local config {self.base} model={self.model!r}>"


def _parse(settings, bee_model: str = "", need_model: bool = True) -> _Config:
    if settings is None:
        settings = {}
    if not isinstance(settings, dict):
        raise LocalError("本地模型设置格式无效")
    cfg = _Config()

    base = settings.get("baseURL")
    if base is None:
        base = ""
    if not isinstance(base, str):
        raise LocalError("模型服务地址无效")
    cfg.base = validate_base(base.strip())

    model = bee_model if isinstance(bee_model, str) and bee_model.strip() else settings.get("model")
    if model is None:
        model = ""
    if not isinstance(model, str):
        raise LocalError("模型名称无效")
    model = model.strip()
    if model and not _MODEL_RE.fullmatch(model):
        raise LocalError("模型名称无效")
    if need_model and not model:
        raise LocalError("未指定本地模型，请在设置中选择模型")
    cfg.model = model

    window = settings.get("context")
    if window is None:
        window = 0
    if type(window) is not int or not 0 <= window <= 100_000_000:
        raise LocalError("上下文上限必须是正整数")
    cfg.window = window

    key = settings.get("apiKey")
    if key is None:
        key = ""
    if not isinstance(key, str) or len(key) > 1024 or any(not 0x21 <= ord(c) <= 0x7E for c in key):
        raise LocalError("API Key 格式无效")
    cfg._key = key

    system = settings.get("system")
    if system is None:
        system = ""
    if not isinstance(system, str) or len(system) > MAX_SYSTEM:
        raise LocalError("系统提示格式无效或过长")
    cfg.system = system.strip()

    timeout = settings.get("timeout")
    if timeout is None:
        timeout = TOTAL_TIMEOUT
    if type(timeout) not in (int, float) or not 1 <= timeout <= 3600:
        raise LocalError("超时设置无效")
    cfg.timeout = float(timeout)

    stream = settings.get("stream")
    if stream is None:
        stream = True
    if type(stream) is not bool:
        raise LocalError("流式设置无效")
    cfg.stream = stream
    return cfg


def validate_settings(settings, *, require_model=False):
    _parse(settings, need_model=require_model)


def _translate(exc: BaseException) -> LocalError:
    if isinstance(exc, LocalError):
        return exc
    if isinstance(exc, TimeoutError):
        return LocalError("本地模型响应超时")
    if isinstance(exc, ConnectionRefusedError):
        return LocalError("无法连接本地模型服务，请确认服务已启动")
    if isinstance(exc, (ssl.SSLError, ssl.CertificateError)):
        return LocalError("与本地模型服务的 TLS 握手失败")
    if isinstance(exc, asyncio.IncompleteReadError):
        return LocalError("本地模型服务响应不完整")
    if isinstance(exc, OSError):
        return LocalError("与本地模型服务的连接中断")
    if isinstance(exc, ValueError):  # 含 JSONDecodeError、UnicodeDecodeError、行过长
        return LocalError("本地模型服务响应格式无效")
    return LocalError("本地模型请求失败")


# ---------------------------------------------------------------- HTTP/1.1

async def _read_head(reader: asyncio.StreamReader) -> tuple[int, dict]:
    total = 0
    while True:
        line = await reader.readline()
        total += len(line)
        if not line.endswith(b"\n"):
            raise LocalError("本地模型服务响应不完整")
        m = _STATUS_RE.fullmatch(line)
        if not m:
            raise LocalError("本地模型服务响应格式无效")
        status = int(m.group(1))
        headers: dict[str, str] = {}
        count = 0
        while True:
            raw = await reader.readline()
            total += len(raw)
            count += 1
            if total > HEADER_CAP or count > 128:
                raise LocalError("本地模型服务响应头过大")
            if not raw.endswith(b"\n"):
                raise LocalError("本地模型服务响应不完整")
            raw = raw.rstrip(b"\r\n")
            if not raw:
                break
            name, sep, value = raw.partition(b":")
            if not sep:
                raise LocalError("本地模型服务响应格式无效")
            key = name.strip().lower().decode("latin-1")
            val = value.strip().decode("latin-1")
            if key in headers:
                if key in ("content-length", "transfer-encoding") and headers[key] != val:
                    raise LocalError("本地模型服务响应格式无效")
                continue
            headers[key] = val
        if 100 <= status < 200:
            if status == 101:
                raise LocalError("本地模型服务响应格式无效")
            continue
        return status, headers


class _Body:
    """按 Content-Length / chunked / 连接关闭读取响应体，并限制总量。"""

    def __init__(self, reader: asyncio.StreamReader, headers: dict, cap: int):
        self.reader = reader
        self.cap = cap
        self.total = 0
        self.done = False
        self.remaining = 0
        encoding = headers.get("content-encoding", "").strip().lower()
        if encoding not in ("", "identity"):
            raise LocalError("本地模型服务返回了不支持的压缩编码")
        te = headers.get("transfer-encoding", "").strip().lower()
        if te:
            if te != "chunked":
                raise LocalError("本地模型服务返回了不支持的传输编码")
            self.mode = "chunked"
        elif "content-length" in headers:
            value = headers["content-length"].strip()
            if not value.isdigit() or len(value) > 15:
                raise LocalError("本地模型服务响应格式无效")
            self.remaining = int(value)
            if self.remaining > cap:
                raise LocalError("本地模型服务响应过大")
            self.mode = "length"
        else:
            self.mode = "eof"

    async def chunk(self) -> bytes:
        if self.done:
            return b""
        r = self.reader
        if self.mode == "length":
            if self.remaining == 0:
                self.done = True
                return b""
            data = await r.read(min(65536, self.remaining))
            if not data:
                raise LocalError("本地模型服务响应不完整")
            self.remaining -= len(data)
        elif self.mode == "eof":
            data = await r.read(65536)
            if not data:
                self.done = True
                return b""
        else:
            if self.remaining == 0:
                line = await r.readline()
                if not line.endswith(b"\n"):
                    raise LocalError("本地模型服务响应不完整")
                size = line.split(b";", 1)[0].strip()
                if not _HEX_RE.fullmatch(size):
                    raise LocalError("本地模型服务响应格式无效")
                self.remaining = int(size, 16)
                if self.remaining == 0:
                    self.done = True  # 末尾 trailer 不再读取，连接随后直接关闭
                    return b""
            data = await r.read(min(65536, self.remaining))
            if not data:
                raise LocalError("本地模型服务响应不完整")
            self.remaining -= len(data)
            if self.remaining == 0:
                end = await r.readline()
                if end not in (b"\r\n", b"\n"):
                    raise LocalError("本地模型服务响应格式无效")
        self.total += len(data)
        if self.total > self.cap:
            raise LocalError("本地模型服务响应过大")
        return data

    async def all(self) -> bytes:
        parts = []
        while chunk := await self.chunk():
            parts.append(chunk)
        return b"".join(parts)


class _Exchange:
    """一次请求/响应；退出时立即中止连接（abort），不等待对端。"""

    def __init__(self, cfg: _Config, method: str, suffix: str, payload, cap: int):
        self.cfg = cfg
        self.method = method
        self.suffix = suffix
        self.payload = payload
        self.cap = cap
        self.writer = None
        self.body: _Body | None = None
        self.ctype = ""

    def _abort(self) -> None:
        w, self.writer = self.writer, None
        if w is not None:
            w.transport.abort()

    async def __aenter__(self) -> "_Exchange":
        parts = urlsplit(self.cfg.base)
        https = parts.scheme == "https"
        host = parts.hostname
        port = parts.port or (443 if https else 80)
        ctx = ssl.create_default_context() if https else None
        try:
            async with asyncio.timeout(CONNECT_TIMEOUT):
                reader, self.writer = await asyncio.open_connection(
                    _HOSTS[host], port, ssl=ctx,
                    server_hostname=host if ctx else None, limit=HEADER_CAP)
        except TimeoutError:
            self._abort()
            raise LocalError("连接本地模型服务超时") from None
        except BaseException:
            self._abort()
            raise
        try:
            data = b""
            if self.payload is not None:
                data = json.dumps(self.payload, ensure_ascii=False).encode("utf-8")
                if len(data) > REQUEST_CAP:
                    raise LocalError("请求内容过长")
            accept = "text/event-stream, application/json" if self.method == "POST" else "application/json"
            lines = [
                f"{self.method} {parts.path}{self.suffix} HTTP/1.1",
                f"Host: {parts.netloc}",
                "User-Agent: Hivemind-Local/1",
                f"Accept: {accept}",
                "Accept-Encoding: identity",
                "Connection: close",
            ]
            if self.payload is not None:
                lines += ["Content-Type: application/json", f"Content-Length: {len(data)}"]
            if self.cfg._key:
                lines.append(f"Authorization: Bearer {self.cfg._key}")
            self.writer.write(("\r\n".join(lines) + "\r\n\r\n").encode("ascii") + data)
            await self.writer.drain()
            status, headers = await _read_head(reader)
            if 300 <= status < 400:
                raise LocalError("本地模型服务返回重定向，已拒绝跟随")
            if status in (401, 403):
                raise LocalError(f"本地模型服务拒绝访问（HTTP {status}），请检查 API Key")
            if status == 404:
                raise LocalError("本地模型服务未找到接口或模型（HTTP 404）")
            if 400 <= status < 500:
                raise LocalError(f"本地模型服务拒绝了请求（HTTP {status}）")
            if status >= 500:
                raise LocalError(f"本地模型服务内部错误（HTTP {status}）")
            if status != 200:
                raise LocalError(f"本地模型服务返回了意外状态（HTTP {status}）")
            self.ctype = headers.get("content-type", "").lower()
            self.body = _Body(reader, headers, self.cap)
        except BaseException:
            self._abort()
            raise
        return self

    async def __aexit__(self, *exc) -> None:
        self._abort()


def _is_json(ctype: str) -> bool:
    return ctype == "" or "json" in ctype


# ---------------------------------------------------------------- 文本过滤

def _partial(s: str, tag: str) -> int:
    for k in range(min(len(tag) - 1, len(s)), 0, -1):
        if s.endswith(tag[:k]):
            return k
    return 0


class _ThinkFilter:
    """去除 <think>…</think>（大小写不敏感），可跨任意片段边界。"""
    OPEN, CLOSE = "<think>", "</think>"

    def __init__(self):
        self.buf = ""
        self.inside = False

    def feed(self, text: str) -> str:
        self.buf += text
        out = []
        while True:
            low = self.buf.translate(_LOWER)  # 只转 ASCII，长度不变
            if self.inside:
                i = low.find(self.CLOSE)
                if i < 0:
                    keep = _partial(low, self.CLOSE)
                    self.buf = self.buf[len(self.buf) - keep:] if keep else ""
                    break
                self.buf = self.buf[i + len(self.CLOSE):]
                self.inside = False
                continue
            i, j = low.find(self.OPEN), low.find(self.CLOSE)
            if j >= 0 and (i < 0 or j < i):  # 孤立的结束标签：只去掉标签本身
                out.append(self.buf[:j])
                self.buf = self.buf[j + len(self.CLOSE):]
                continue
            if i < 0:
                keep = max(_partial(low, self.OPEN), _partial(low, self.CLOSE))
                cut = len(self.buf) - keep
                out.append(self.buf[:cut])
                self.buf = self.buf[cut:]
                break
            out.append(self.buf[:i])
            self.buf = self.buf[i + len(self.OPEN):]
            self.inside = True
        return "".join(out)

    def finish(self) -> str:
        rest, self.buf = ("" if self.inside else self.buf), ""
        self.inside = False
        return rest


class _Collector:
    def __init__(self, emit: Callable[[dict], None], key=""):
        self.key = key
        self.carry = ""
        self.emit = emit
        self.filter = _ThinkFilter()
        self.parts: list[str] = []
        self.started = False

    def feed(self, text: str) -> None:
        if text:
            self._push(self.filter.feed(text))

    def finish(self) -> str:
        self._push(self.filter.finish(), final=True)
        return "".join(self.parts).rstrip()

    def _push(self, piece: str, *, final=False) -> None:
        piece = piece.replace("\x00", "")
        if self.key:
            # A service may echo a bearer token across several SSE frames.
            piece = (self.carry + piece).replace(self.key, "[已隐去]")
            keep = _partial(piece, self.key) if not final else 0
            self.carry = piece[-keep:] if keep else ""
            if keep:
                piece = piece[:-keep]
        if not self.started:
            piece = piece.lstrip()
            if not piece:
                return
            self.started = True
        if piece:
            self.parts.append(piece)
            self.emit({"type": "delta", "text": piece})


def _content_text(value) -> str:
    """只取公开文本内容；reasoning_content / reasoning 等字段从不读取。"""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(p["text"] for p in value
                       if isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str))
    return ""


def _usage_event(raw, model: str, window: int) -> dict | None:
    if not isinstance(raw, dict):
        return None

    def num(v):
        return v if type(v) is int and 0 <= v < 10**12 else None

    inp, out, tot = num(raw.get("prompt_tokens")), num(raw.get("completion_tokens")), num(raw.get("total_tokens"))
    details = raw.get("prompt_tokens_details")
    cached = num(details.get("cached_tokens")) if isinstance(details, dict) else None
    ev: dict = {"type": "usage", "scope": "turn", "model": model}
    for name, value in (("input", inp), ("output", out), ("total", tot), ("cached", cached)):
        if value is not None:
            ev[name] = value
    if len(ev) == 3:
        return None
    if inp is not None and out is not None:
        ev["context"] = inp + out  # 本轮结束后上下文实际占用（服务器实测值之和）
    if window > 0:
        ev["window"] = window
    return ev


# ---------------------------------------------------------------- 模块接口

async def list_models(settings: dict) -> list[str]:
    """GET {baseURL}/models，返回经过校验的模型 ID。"""
    cfg = _parse(settings, "", need_model=False)
    try:
        async with asyncio.timeout(min(cfg.timeout, LIST_TIMEOUT)):
            async with _Exchange(cfg, "GET", "/models", None, JSON_CAP) as ex:
                if not _is_json(ex.ctype):
                    raise LocalError("本地模型服务返回了未知的内容类型")
                raw = await ex.body.all()
        obj = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise _translate(exc) from None
    data = obj.get("data") if isinstance(obj, dict) else None
    if not isinstance(data, list):
        raise LocalError("本地模型服务的模型列表格式无效")
    ids: list[str] = []
    for item in data:
        mid = item.get("id") if isinstance(item, dict) else None
        if (isinstance(mid, str) and _MODEL_RE.fullmatch(mid) and mid not in ids
                and not (cfg._key and cfg._key in mid)):
            ids.append(mid)
            if len(ids) >= MAX_MODELS:
                break
    return ids


async def discover(workspace: str) -> dict:
    """只探测默认地址的模型列表；不读取工作间，不推理。"""
    result = {"available": False, "detail": "", "sessions": [], "actions": [],
              "models": [{"id": "", "label": "默认（设置中的模型）"}]}
    try:
        ids = await list_models({})
    except Exception:
        result["detail"] = "默认地址未检测到本地模型服务"
        return result
    result["available"] = True
    result["detail"] = f"本地模型服务可用，{len(ids)} 个模型"
    result["models"] += [{"id": m, "label": m} for m in ids]
    return result


class Adapter:
    def __init__(self, workspace: str, bee: dict, emit: Callable[[dict], None]):
        self.workspace = workspace  # 不读取工作间文件
        bee = bee if isinstance(bee, dict) else {}
        self._emit = emit
        self._resume = bee.get("session") if isinstance(bee.get("session"), str) else ""
        mode = bee.get("mode")
        self._persist = not (mode in ("managed", "ephemeral")
                             or bee.get("managed") is True or bee.get("ephemeral") is True)
        bee_model = bee.get("model") if isinstance(bee.get("model"), str) else ""
        self._cfg: _Config | None = None
        self._cfg_error = ""
        try:
            self._cfg = _parse(bee.get("settings"), bee_model)
        except LocalError as exc:
            self._cfg_error = str(exc)
        self._history: list[tuple[str, str]] = []
        self._inner: asyncio.Task | None = None
        self._closed = False

    # -- 接口 ---------------------------------------------------------
    async def run(self, prompt: str) -> str:
        if self._closed:
            raise LocalError("本地模型适配器已关闭")
        if self._inner is not None and not self._inner.done():
            raise LocalError("上一轮仍在进行")
        if self._cfg is None:
            raise LocalError(self._cfg_error or "本地模型设置无效")
        if self._resume:
            raise LocalError("本地模型不支持恢复已有会话，请新建会话")
        if not isinstance(prompt, str) or not prompt.strip():
            raise LocalError("提问内容为空")
        if len(prompt) > MAX_PROMPT:
            raise LocalError("提问内容过长")
        history = list(self._history) if self._persist else []
        messages = []
        if self._cfg.system:
            messages.append({"role": "system", "content": self._cfg.system})
        for q, a in history:
            messages += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
        messages.append({"role": "user", "content": prompt})

        task = asyncio.create_task(self._turn(messages))
        self._inner = task
        try:
            answer = await task
        except asyncio.CancelledError:
            current = asyncio.current_task()
            if current is not None and current.cancelling():
                raise  # 调用方自身被取消：照常传播
            raise LocalError("本轮已取消") from None
        finally:
            if self._inner is task:
                self._inner = None
        if self._persist and not self._closed:
            self._remember(prompt, answer)
        return answer

    async def steer(self, text: str) -> bool:
        return False  # 不支持中途插话，由调用方排队

    async def cancel(self) -> None:
        task = self._inner
        if task is None or task.done():
            return
        task.cancel()
        await asyncio.wait({task})
        if not task.done():
            raise LocalError("无法确认本轮已停止")

    async def close(self) -> None:
        self._closed = True
        try:
            await self.cancel()
        finally:
            self._history.clear()

    # -- 内部 ---------------------------------------------------------
    def _remember(self, prompt: str, answer: str) -> None:
        self._history.append((prompt, answer))
        del self._history[:-MAX_TURNS]
        while self._history and sum(len(q) + len(a) for q, a in self._history) > MAX_HISTORY_CHARS:
            self._history.pop(0)

    def _usage(self, raw) -> None:
        ev = _usage_event(raw, self._cfg.model, self._cfg.window)
        if ev:
            self._emit(ev)

    async def _turn(self, messages: list) -> str:
        cfg = self._cfg
        payload = {"model": cfg.model, "messages": messages, "stream": cfg.stream}
        if cfg.stream:
            payload["stream_options"] = {"include_usage": True}
        self._emit({"type": "activity", "text": "正在请求本地模型"})
        try:
            async with asyncio.timeout(cfg.timeout):
                async with _Exchange(cfg, "POST", "/chat/completions", payload, STREAM_CAP) as ex:
                    if "text/event-stream" in ex.ctype:
                        return await self._read_sse(ex.body)
                    if _is_json(ex.ctype):
                        ex.body.cap = JSON_CAP
                        return self._read_json(await ex.body.all())
                    raise LocalError("本地模型服务返回了未知的内容类型")
        except Exception as exc:
            raise _translate(exc) from None

    def _read_json(self, raw: bytes) -> str:
        obj = json.loads(raw.decode("utf-8"))
        if not isinstance(obj, dict):
            raise LocalError("本地模型服务响应格式无效")
        if obj.get("error") is not None:
            raise LocalError("本地模型服务报告了错误")
        collector = _Collector(self._emit, self._cfg._key)
        choices = obj.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            msg = choices[0].get("message")
            if isinstance(msg, dict):
                collector.feed(_content_text(msg.get("content")))
        self._usage(obj.get("usage"))
        answer = collector.finish()
        if not answer:
            raise LocalError("本地模型未返回公开回答")
        return answer

    async def _read_sse(self, body: _Body) -> str:
        collector = _Collector(self._emit, self._cfg._key)
        buf = bytearray()
        data: list[bytes] = []
        state = {"done": False, "finished": False}

        def dispatch() -> None:
            if not data:
                return
            text = b"\n".join(data).decode("utf-8")
            data.clear()
            if text.strip() == "[DONE]":
                state["done"] = True
                return
            obj = json.loads(text)
            if not isinstance(obj, dict):
                raise LocalError("本地模型服务响应格式无效")
            if obj.get("error") is not None:
                raise LocalError("本地模型服务在生成过程中报告了错误")
            self._usage(obj.get("usage"))
            choices = obj.get("choices")
            if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                choice = choices[0]
                delta = choice.get("delta")
                if isinstance(delta, dict):
                    collector.feed(_content_text(delta.get("content")))
                if choice.get("finish_reason"):
                    state["finished"] = True

        def line(raw: bytes) -> None:
            if raw.endswith(b"\r"):
                raw = raw[:-1]
            if not raw:
                dispatch()
            elif not raw.startswith(b":"):
                field, _, value = raw.partition(b":")
                if field == b"data":
                    data.append(value[1:] if value.startswith(b" ") else value)

        while not state["done"]:
            chunk = await body.chunk()
            if not chunk:
                break
            buf += chunk
            while not state["done"]:
                i = buf.find(b"\n")
                if i < 0:
                    if len(buf) > LINE_CAP:
                        raise LocalError("本地模型服务的流式数据行过长")
                    break
                raw = bytes(buf[:i])
                del buf[:i + 1]
                line(raw)
        if not state["done"]:
            if buf:
                line(bytes(buf))
            dispatch()
        if not state["done"] and not state["finished"]:
            raise LocalError("本地模型的流式响应意外中断")
        answer = collector.finish()
        if not answer:
            raise LocalError("本地模型未返回公开回答")
        return answer
