"""Bounded, numeric projections from an already validated session's metering records."""
from datetime import datetime
import json
import os
from pathlib import Path
import re
import stat
import time

from .gravity_usage import Meter, metadata_file

_LIMIT = 512 * 1024
_CODEX = re.compile(rb'^\{"timestamp":"[^"]{1,45}",(?:"ordinal":\d+,)?"type":"event_msg","payload":\{"type":"token_count",')
_END_HEADER = re.compile(rb',\s*"(?:content|thinking|tool_calls|tool_results|chatModel|truncated_fields)"\s*:')
_FIELDS = ("total", "input", "output", "cached", "context", "window")


def _when(value):
    if isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value)
            if dt.tzinfo:
                return int(dt.timestamp() * 1000)
        except (ValueError, OverflowError, OSError):
            pass
    return 0


_OPEN = (os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
         | getattr(os, "O_BINARY", 0))
_NAME_SURROGATE = 0x20000000  # Windows symlink/junction reparse tags; cloud placeholders lack it
_WINDOWS = os.name == "nt"


def _owned(info):
    # Windows reports st_uid 0 and has no getuid(); the profile ACL is the boundary there.
    return _WINDOWS or info.st_uid == os.getuid()


def _read_at(fd, size, offset):
    pread = getattr(os, "pread", None)
    if pread is not None:
        return pread(fd, size, offset)
    os.lseek(fd, offset, os.SEEK_SET)
    chunks = []
    while size > 0:
        chunk = os.read(fd, min(size, 65536))
        if not chunk:
            break
        chunks.append(chunk)
        size -= len(chunk)
    return b"".join(chunks)


def _tail(path):
    # Only the selected session can supply counters. Do not follow redirections,
    # read FIFOs, keep raw records, or infer totals from a partial file.
    if path.resolve() != path:
        raise ValueError
    if (getattr(os.lstat(path), "st_reparse_tag", 0) or 0) & _NAME_SURROGATE:
        raise ValueError  # Windows has no O_NOFOLLOW
    fd = os.open(path, _OPEN)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not _owned(info) or info.st_nlink != 1:
            raise ValueError
        start = max(0, info.st_size - _LIMIT)
        data = _read_at(fd, info.st_size - start, start)
        if start:
            data = data.partition(b"\n")[2]
        return data[:data.rfind(b"\n")+1].splitlines(), bool(start)
    finally:
        os.close(fd)


def _numbers(values, when):
    counters = {key:values[key] for key in _FIELDS
                if type(values.get(key)) is int and 0 <= values[key] < 10**14}
    if counters and type(when) is int and 0 < when <= int(time.time() * 1000)+5000:
        return dict(type="counters", sampleAt=when, **counters)


def codex_sample(home, session, row):
    total = row["tokens_used"]
    if type(total) is not int or not 0 < total < 10**14:
        return
    fallback = _numbers({"total":total}, row.get("updated_at_ms") or 0)
    try:
        path = Path(row.get("rollout_path") or "")
        if (not path.is_relative_to(home / "sessions") or not path.name.startswith("rollout-")
                or not path.name.endswith("-" + session + ".jsonl")):
            return fallback
        for line in reversed(_tail(path)[0]):
            if len(line) > 32768 or not _CODEX.match(line):
                continue
            record = json.loads(line)
            payload = record["payload"]
            if record.get("type") != "event_msg" or payload.get("type") != "token_count":
                continue
            info = payload.get("info") or {}
            totals = info.get("total_token_usage") or {}
            # Never combine a previous request's window with a newer total.
            if totals.get("total_tokens") != total:
                break
            values = dict(input=totals.get("input_tokens"), output=totals.get("output_tokens"),
                          cached=totals.get("cached_input_tokens"), total=total,
                          context=(info.get("last_token_usage") or {}).get("total_tokens"),
                          window=info.get("model_context_window"))
            return _numbers(values, _when(record.get("timestamp"))) or fallback
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError):
        pass
    return fallback


def gravity_sample(paths, session, path, modified):
    """Only decode the flat metering header preceding an Antigravity response."""
    try:
        lines, partial = _tail(path)
        meter = Meter(metadata_file(paths, session))
        when = 0
        for line in lines:
            if b'"PLANNER_RESPONSE"' not in line[:160]:
                continue
            head = _END_HEADER.split(line[:2048], maxsplit=1)
            data = json.loads(head[0] + (b"}" if len(head)>1 else b""))
            if data.get("type") != "PLANNER_RESPONSE" or type(data.get("step_index")) is not int:
                partial = True
                continue
            if data.get("status") == "DONE":
                meter.record(data)
                when = _when(data.get("created_at"))
        report = meter.snapshot()
        if report:
            if partial:
                report = {k:report.get(k) for k in ("context", "window")}
            return _numbers(report, when or _when(modified))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError):
        pass


class LastSample:
    """Unrelated commits to a provider's shared database require no log reads."""
    def __init__(self):
        self.key, self.value = None, None
        self.version = 0

    def invalidate(self):
        self.version += 1

    def read(self, key, project, *args):
        key = (key, self.version)
        if self.key != key:
            self.value = project(*args)
            self.key = key
        return self.value
