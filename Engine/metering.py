"""Project provider counters onto activities. Store a single receipt per dispatch.

A price is a reference amount in one currency, never a deduction from a balance.
Rate cards and their assumptions are documented in Docs/Metering.md.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from common import safe_model_id

DATE = "2026-12-27"
# Standard reference rates per million tokens, in order: uncached, read, output.
_CODEX = {
    "gpt-6.3-astra": ("8", ".4", "40"), "gpt-6.2-astra": ("8", ".4", "40"),
    "gpt-6-astra": ("10", "1", "50"), "gpt-6.2-sol": ("2", ".1", "10"),
    "gpt-6.1-sol": ("2", ".1", "10"), "gpt-6-sol": ("2", ".2", "10"),
    "gpt-6.1-terra": ("1", ".05", "5"), "gpt-6-luna": (".1", ".01", ".5"),
    "gpt-5.6-sol": ("5", ".5", "30"), "gpt-5.6-terra": ("2", ".2", "12"),
    "gpt-5.6-luna": (".2", ".02", "1.2"), "gpt-5.3-codex": ("1.75", ".175", "14"),
    "gpt-5.2": ("1.75", ".175", "14"),
}
_OPENAI = {
    "gpt-5.6": ("5", ".5", "30"), "gpt-5.5": ("5", ".5", "30"),
    "gpt-5.4": ("2.5", ".25", "15"), "gpt-5.4-mini": (".75", ".075", "4.5"),
    "gpt-5.4-nano": (".2", ".02", "1.25"), "gpt-5.1": ("1.25", ".125", "10"),
}
_FLASH = ("1", ".02", "4")
_DSH = {"deepseek-flash": _FLASH, "deepseek-v4-flash": _FLASH,
        "deepseek-v4-flash-vision-exp": _FLASH, "deepseek-v4-pro": ("4.5", ".15", "13.5")}
_ANTHROPIC = {"claude-opus-5-6": ("4", ".2", "20"), "claude-opus-5-5": ("4", ".2", "20"),
              "claude-sonnet-5-6": ("2", ".1", "10"), "claude-sonnet-5-5": ("2", ".1", "10")}
_GEMINI = {"gemini-4-carbon": ("4", ".2", "20"), "gemini-4-neon": ("3", ".15", "15"),
           "gemini-helium": ("1.5", ".075", "7.5"), "gemini-4-hydrogen": ("1.5", ".075", "7.5")}
_BEIJING = timezone(timedelta(hours=8))
_FIELDS = ("input", "cached", "output", "total", "cacheWrite")


def _number(value):
    return type(value) is int and 0 <= value < 10**14


def _public_model(value):
    return value if safe_model_id(value) else ""


def _amount(value):
    """Use decimal strings, including for sub-cent amounts. Never use scientific notation."""
    return format(value.normalize(), "f") if value else "0"


def _peak_possible(start, end):
    """No online holiday lookups. A weekday peak window has two possible rates."""
    if (not _number(start) or not _number(end) or start == 0 or end < start
            or end - start >= 86_400_000):
        return True
    begin = datetime.fromtimestamp(start / 1000, _BEIJING)
    stop = datetime.fromtimestamp(end / 1000, _BEIJING)
    for day in (begin, stop):
        if day.weekday() < 5:
            for left, right in ((9, 12), (14, 18)):
                boundary = day.replace(hour=left, minute=0, second=0, microsecond=0)
                if stop >= boundary and begin < boundary.replace(hour=right):
                    return True
    return False


def _quote(provider, model, data, rates, start, end):
    price = {row["model"]: row for row in rates if row["provider"] == provider}
    custom = price.get(model) or price.get("")
    premium = 1
    notice = []
    currency = "USD"
    if custom:
        unit = (custom["input"], custom["cached"] or custom["input"], custom["output"])
        currency = custom["currency"]
        notice.append("按本机设定的" + ("模型" if custom["model"] else "来源默认") + "单价估算。")
    elif provider == "codex" and model in _CODEX:
        unit = _CODEX[model]
        notice.append("按 Codex 企业美元标准价折算，未计速度及订阅差异。")
    elif provider == "codex" and model in _OPENAI:
        unit = _OPENAI[model]
        notice.append("按 OpenAI API 标准短上下文价折算，未计长上下文和缓存写入附加费。")
    elif provider == "dsh" and model in _DSH:
        unit, currency = _DSH[model], "CNY"
        if _peak_possible(start, end):
            premium = 2
            notice.append("可能跨时段或适用节假日价格，按 DeepSeek 人民币峰谷价给出范围。")
        else:
            notice.append("按 DeepSeek 人民币空闲时段价折算。")
    elif provider in ("cage", "gravity") and model in _ANTHROPIC:
        unit = _ANTHROPIC[model]
        notice.append("按 Claude API 标准价折算，未计快速模式等差异。")
    elif provider == "gravity" and model in _GEMINI:
        unit = _GEMINI[model]
        notice.append("按 Gemini API 标准文本价折算，未计 Antigravity 订阅和缓存存储。")
    else:
        return dict(note="没有匹配的参考价，可在个性化设置中指定单价。")
    inp, out = data.get("input"), data.get("output")
    if inp is None or out is None:
        return dict(note="缺少本轮输入或输出明细，无法按单价估算。")
    if data.get("total", inp + out) != inp + out:
        return dict(note="报告总量与输入、输出不一致，未估价。")
    plain, hit, generated = map(Decimal, unit)
    write_count = data.get("cacheWrite", 0)
    regular, cached = inp - write_count, data.get("cached")
    if regular < 0 or cached is not None and cached > regular:
        return dict(note="缓存分项与输入不符，未估价。")
    if cached is None:
        lo, hi = sorted([plain * regular, hit * regular])
        if lo != hi:
            notice.append("未返回缓存明细，区间涵盖全命中与全未命中。")
    else:
        lo = hi = (regular - cached) * plain + cached * hit
    lo += out * generated
    hi += out * generated
    if not custom and provider in ("cage", "gravity") and model in _ANTHROPIC and write_count:
        lo += write_count * plain * Decimal("1.25")
        hi += write_count * plain * 2
        notice.append("缓存写入时长未知，按两档单价计算范围。")
    else:
        lo += write_count * plain
        hi += write_count * plain
    hi *= premium
    result = dict(cost=_amount(lo / 1_000_000), currency=currency, note="".join(notice),
                  basis="custom" if custom else "estimate")
    if hi != lo:
        result["costMax"] = _amount(hi / 1_000_000)
    if not custom:
        result["rateDate"] = DATE
    return result


class TurnMeter:
    """Combine samples by replacement against the baseline at dispatch, never by summing frames."""
    def __init__(self, member, turn, started, rates):
        self.turn, self.start, self.rates = turn, started, rates
        self.provider = member["provider"]
        self.model = _public_model(member.get("model"))
        self.session = member.get("session") or ""
        self.attached = bool(member.get("attached"))
        self.base = member.get("usage", {}).copy()
        self.counts = {}
        self.mixed = self.partial = False
        self.why = ""
        self.cost = self.last_cost = None
        self.last_model = ""
        self.temporary = False

    def sample(self, event, *, temporary, session, prior_cost):
        # Context metadata and quota windows are neither a bill nor a token sample.
        counts = {k: event[k] for k in _FIELDS if _number(event.get(k))}
        cost = event.get("costUSD")
        self.partial |= event.get("incomplete") is True
        if not counts and cost is None:
            return
        self.temporary = temporary
        model = _public_model(event.get("model"))
        if model:
            if self.last_model and model != self.last_model:
                self.mixed = True
            self.model = self.last_model = model
        self.mixed |= event.get("mixedModels") is True
        continuing = not temporary and bool(self.session)
        matched = not self.attached and session == self.session
        if counts:
            self.why = ""
            if continuing and event.get("scope") != "turn":
                if not matched or self.base.get("scope") != "session":
                    counts = {}
                else:
                    # Never count restored history, silently clamped resets, or
                    # newly visible buckets whose initial values were unknown.
                    counts = {k: v - self.base[k] for k, v in counts.items() if _number(self.base.get(k))}
                if not counts or min(counts.values()) < 0:
                    counts = {}
                    self.why = "会话累计量缺少可靠基线或已重置，不能计入本轮。"
            if "input" in counts and "output" in counts:
                counts.setdefault("total", counts["input"] + counts["output"])
            self.counts = counts
        if (self.provider == "cage" and type(cost) in (float, int) and 0 <= cost < 1_000_000
                and event.get("costScope") in ("session", "turn")):
            value = Decimal(str(cost))
            if event.get("costScope") == "session":
                self.last_cost = value
                if continuing:
                    if not matched or not prior_cost or prior_cost[0] != session or value < prior_cost[1]:
                        self.cost = None
                        return
                    value -= prior_cost[1]
            self.cost = value

    def receipt(self, status, end):
        result = dict(status=status, provider=self.provider, **self.counts)
        if self.model:
            result["model"] = self.model
        # An interrupted CLI can report zero after paid work. A nominal zero
        # is not useful evidence of a free call when positive tokens are known.
        if self.cost is not None and (self.cost > 0 or (status == "done" and self.counts.get("total") == 0)):
            result.update(cost=_amount(self.cost), currency="USD", basis="reported",
                          note="Claude Cage 客户端参考费用，可能含子代理。")
        elif self.partial:
            result.update(partial=True, note="有步骤未返回完整用量，仅统计已报告部分，未估价。")
        elif self.why:
            result["note"] = self.why
        elif self.mixed:
            result["note"] = "涉及多个模型，无法按单一模型估价。"
        elif self.counts:
            try:
                result.update(_quote(self.provider, self.model, self.counts, self.rates, self.start, end))
            except (InvalidOperation, ValueError, OverflowError, OSError):
                result["note"] = "未取得可靠费率，未估价。"
        return result


def project(events, active, now):
    """One persisted receipt. Join only events from the same participant and dispatch."""
    if not active and not any("meter" in e for e in events):
        return events
    settled = {(e["bee"], e["turn"]): e for e in events if e.get("turn") and e.get("meter")}
    live = {(ident, m.turn): m.receipt("running", now) for ident, m in active.items()}
    rows = []
    for event in events:
        if not event.get("turn"):
            rows.append(event)
            continue
        key = event["bee"], event["turn"]
        owner = settled.get(key)
        summary = owner["meter"] if owner else live.get(key)
        if summary:
            meter = dict(summary, turn=event["turn"])
            if event is owner:
                meter["owner"] = True
            rows.append(dict(event, meter=meter))
        else:
            rows.append(event)
    return rows
