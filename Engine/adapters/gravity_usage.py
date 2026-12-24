"""Counters from one selected desktop session. No account store or local API tokens."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime
import math
from pathlib import Path
import re
import sqlite3

from .gravity_sidecar import valid_id


def _count(*values):
    for value in values:
        if isinstance(value, str) and re.fullmatch(r"[0-9]{1,14}", value):
            value = int(value)
        if type(value) is int and 0 <= value < 10**14:
            return value
    return None


def _object(value):
    return value if isinstance(value, dict) else {}


def _quota(info, model):
    """Use only an explicitly reported fraction and reset, never an estimated plan."""
    fraction = info.get("remainingFraction")
    if type(fraction) not in (float, int) or not math.isfinite(fraction) or not 0 <= fraction <= 1:
        return None
    reset = info.get("resetTime")
    if isinstance(reset, str):
        try:
            dt = datetime.fromisoformat(reset.replace("Z", "+00:00"))
            if dt.tzinfo is not None:
                reset = int(dt.timestamp())
        except (ValueError, OSError, OverflowError):
            pass
    if not _count(reset) or int(reset) > 10**10:
        return None
    return [dict(name=model or "Antigravity", percent=round(100 * (1 - fraction), 2), reset=int(reset))]


def _varint(blob, end):
    value = 0
    for shift in range(0, 70, 7):
        if blob.tell() >= end:
            break
        byte = blob.read(1)[0]
        value |= (byte & 127) << shift
        if byte < 128:
            return value
    raise ValueError("invalid numeric field")


def _fields(blob, start, end):
    """Seek past all other content, including prompts, tool definitions and headers."""
    blob.seek(start)
    fields = 0
    while blob.tell() < end:
        fields += 1
        number, kind = divmod(_varint(blob, end), 8)
        if not number or fields > 20000:
            raise ValueError("invalid metadata")
        if kind == 0:
            yield number, kind, _varint(blob, end), 0
        elif kind in (1, 2, 5):
            size = _varint(blob, end) if kind == 2 else (8 if kind == 1 else 4)
            begin = blob.tell()
            if begin + size > end:
                raise ValueError("invalid length")
            if kind == 2:
                yield number, kind, begin, begin + size
            blob.seek(begin + size)
        else:
            raise ValueError("unsupported wire type")


def _window(blob, step):
    """Antigravity 2.42 CortexStepGeneratorMetadata → chat_model → chat_start_metadata
    → context_window_metadata → max_context_tokens. Require a matching step index.
    """
    span = (0, len(blob))
    for depth, wanted in enumerate((1, 9, 10, 4)):
        nested = None
        matched = depth > 0
        for number, wire, value, end in _fields(blob, *span):
            if depth == 0 and number == 2:
                if wire == 0:
                    matched |= value == step
                elif end - value <= 4096:
                    while blob.tell() < end:
                        matched |= _varint(blob, end) == step
            if number == wanted:
                if wire == 0 and depth == 3:
                    return value if 0 < value <= 10**9 else None
                if wire == 2:
                    nested = (value, end)
            if matched and nested:
                break
        if not matched or nested is None:
            return None
        span = nested
    return None


def metadata_file(paths, cid):
    if not valid_id(cid):
        raise ValueError("invalid conversation")
    return paths.app / "conversations" / (cid + ".db")


def read_window(path, step):
    """Read only the numeric window of this model call, using SQLite's BLOB seek API."""
    wal = Path(str(path) + "-wal")
    shm = Path(str(path) + "-shm")
    try:
        if not path.is_file() or any(p.resolve() != p for p in (path, wal, shm)):
            return None
        live = wal.exists() and wal.stat().st_size > 0
        if live and not shm.is_file():
            return None
        suffix = "?mode=ro" if live else "?mode=ro&immutable=1"
        with closing(sqlite3.connect(path.as_uri() + suffix, uri=True, timeout=.15)) as db:
            db.execute("PRAGMA query_only=ON")
            rows = db.execute("SELECT rowid FROM gen_metadata ORDER BY idx DESC LIMIT 4")
            for (rowid,) in rows:
                with db.blobopen("gen_metadata", "data", rowid, readonly=True) as blob:
                    window = _window(blob, step)
                if window:
                    return window
    except (OSError, ValueError, AttributeError, IndexError, sqlite3.Error):
        pass  # Optional metadata must never break chat or be replaced with a fixed estimate.
    return None


class Meter:
    """Track the append-only log. A truncated initial tail supports only complete turns."""
    def __init__(self, path):
        self.path = path
        self._window = self._signature = None
        self.reset(False)

    def reset(self, partial):
        self.scope = "turn" if partial else "session"
        self.complete = not partial
        self.calls = {}
        self.latest = {}

    def record(self, row):
        if row.get("type") == "USER_INPUT" and self.scope == "turn":
            self.calls.clear()
            self.latest = {}
            self.complete = True
            return
        if row.get("type") != "PLANNER_RESPONSE" or row.get("status") != "DONE":
            return
        step = row["step_index"]
        chat = _object(row.get("chatModel"))
        usage = _object(chat.get("usage"))
        model = chat.get("responseModel") or row.get("model") or chat.get("model")
        record = {}
        if isinstance(model, str) and re.fullmatch("[A-Za-z0-9._-]{1,120}", model):
            record["model"] = model
        uncached = _count(row.get("input_tokens"), usage.get("inputTokens"))
        written = _count(row.get("cache_write_tokens"), usage.get("cacheWriteTokens"),
                         usage.get("cacheCreationInputTokens"))
        cached = _count(row.get("cache_read_tokens"), usage.get("cacheReadTokens"))
        output = _count(row.get("output_tokens"), usage.get("outputTokens"))
        if uncached is not None:
            # Antigravity reports uncached input separately. Swarm's input includes cache.
            record["input"] = uncached + (cached or 0) + (written or 0)
        if cached is not None:
            record["cached"] = cached
        if output is not None:
            record["output"] = output
        if "input" in record and "output" in record:
            record["total"] = record["input"] + output
            record["context"] = record["total"]
        start = _object(chat.get("chatStartMetadata"))
        metadata = _object(start.get("contextWindowMetadata"))
        window = _count(row.get("max_context_tokens"), metadata.get("maxContextTokens"))
        if window:
            record["window"] = window
        quota = _quota(_object(row.get("quotaInfo") or chat.get("quotaInfo")), record.get("model"))
        if quota:
            record["limits"] = quota
        self.latest = record
        self.step = step
        self.calls[step] = record

    def snapshot(self):
        if not self.latest:
            return None
        event = dict(type="usage", scope=self.scope)
        for key in ("model", "context", "window", "limits"):
            if key in self.latest:
                event[key] = self.latest[key]
        if self.complete and self.calls:
            for key in ("input", "output", "cached", "total"):
                if all(key in row for row in self.calls.values()):
                    event[key] = sum(row[key] for row in self.calls.values())
        if "window" not in event:
            try:
                signature = (self.step, self.path.stat().st_mtime_ns)
                wal = Path(str(self.path) + "-wal")
                if wal.is_file():
                    signature += (wal.stat().st_mtime_ns,)
                if signature != self._signature:
                    self._window = read_window(self.path, self.step)
                    self._signature = signature
                if self._window:
                    event["window"] = self._window
            except OSError:
                pass
        return event if len(event) > 2 else None
