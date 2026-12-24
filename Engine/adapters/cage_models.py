"""Model choices for Claude Code inside Cage, independent of account entitlement."""

import json
import re


# Anthropic's model overview and 5.6 migration guides, 2026-12-23. Keep
# versioned choices available even when a guest CLI only lists rolling aliases.
OFFICIAL = (
    "claude-opus-5-6", "claude-opus-5-5",
    "claude-sonnet-5-6", "claude-sonnet-5-5",
    "claude-haiku-5-5", "claude-fable-5-2",
)
ALIASES = ("opus", "sonnet", "haiku", "fable")
_RELEASE = re.compile(r"claude-(opus|sonnet|haiku|fable)-(\d{1,2})(?:-(\d{1,2}))?(?:-(\d{8}))?(\[1m\])?", re.ASCII)

# Only the SDK initialize control frame. Never send a user turn, resume a
# session, invoke project hooks, or let the probe auto-share the host's cwd.
PROBE = ["run", "--workdir", "/tmp", "claude", "-p", "--safe-mode", "--restricted",
         "--strict-mcp-config", "--no-session-persistence", "--permission-mode", "dontAsk",
         "--permission-prompts", "none", "--tools", "", "--verbose",
         "--input-format", "stream-json", "--output-format", "stream-json"]
_REQUEST_ID = "hivemind-models"
REQUEST = (json.dumps({"type": "control_request", "request_id": _REQUEST_ID,
                       "request": {"subtype": "initialize"}}) + "\n").encode()


def _rows(output):
    if not output or len(output) > 2_000_000:
        return []
    for line in output.splitlines():
        try:
            packet = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(packet, dict) or packet.get("type") != "control_response":
            continue
        reply = packet.get("response")
        if not isinstance(reply, dict) or reply.get("request_id") != _REQUEST_ID or reply.get("subtype") != "success":
            continue
        body = reply.get("response")
        rows = body.get("models") if isinstance(body, dict) else None
        return rows[:64] if isinstance(rows, list) else []
    return []


def _label(model):
    family, major, minor, date, context = _RELEASE.fullmatch(model).groups()
    version = major + ("." + minor if minor else "")
    return f"Claude {family.title()} {version}" + (f" · {date}" if date else "") + (" · 1M" if context else "")


def catalog(output=b""):
    # The SDK response can also contain account metadata, tool descriptions
    # and arbitrary display strings. Only surface validated, public model IDs.
    reported = {}
    resolved = {}
    for row in _rows(output):
        if not isinstance(row, dict):
            continue
        value = row.get("value")
        model = row.get("resolvedModel") or value
        if not isinstance(model, str) or not _RELEASE.fullmatch(model):
            continue
        reported[model] = None
        if value == "default":
            resolved[""] = model
        elif value in ALIASES and model.startswith("claude-" + value + "-"):
            resolved[value] = model
    options = [{"id": "", "label": "Claude · 账号默认", "source": "default"}]
    for model in dict.fromkeys((*OFFICIAL, *reported)):
        options.append({"id": model, "label": _label(model),
                        "source": "cage" if model in reported else "official"})
    for name in ALIASES:
        options.append({"id": name, "label": f"Claude {name.title()} · 自动", "source": "alias"})
    for option in options:
        if option["id"] in resolved:
            option["resolved"] = resolved[option["id"]]
    note = ("固定版本来自 Cage 与官方目录。" if reported else "未读取到 Cage 版本列表，显示官方目录。")
    return {"models": options, "modelNote": note + "实际可用性取决于 Cage 账号。"}


def mismatch(requested, observed):
    """Check explicit release pins only, allowing an API date on an undated ID."""
    selected = _RELEASE.fullmatch(requested)
    actual = _RELEASE.fullmatch(observed)
    if not selected or not actual:
        return False
    return selected.group(1, 2, 3) != actual.group(1, 2, 3) or bool(
        selected[4] and actual[4] and selected[4] != actual[4])
