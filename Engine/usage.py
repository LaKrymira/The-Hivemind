"""Usage is a projection of provider reports, never an estimate from message length."""
import time
from common import clean, stamp

COUNTERS = ("input", "output", "cached", "total")


def combined(saved, transient, *, current=None):
    """Never feed a temporary turn's usage back into a session's running total."""
    if current is None:
        current = max((saved, transient), key=lambda u: u.get("at", 0))
    result = {k: current[k] for k in ("at", "model", "context", "window", "contextAt") if k in current}
    for k in COUNTERS:
        if k in saved or k in transient:
            result[k] = saved.get(k, 0) + transient.get(k, 0)
    result["scope"] = "turn"
    return result


def limits(rows):
    out = []
    for row in (rows or [])[:16]:
        if not isinstance(row,dict):
            continue
        n, reset = row.get("percent"), row.get("reset")
        if type(n) not in (float, int) or not 0 <= n <= 100:
            continue
        if reset is not None and (type(reset) not in (int, float) or not 0 <= reset < 8e12):
            continue
        if reset and reset <= time.time():
            continue
        out.append(dict(name=clean(row.get("name"), 64), percent=n, reset=reset or 0))
    return out


def merge(bee, event, serial, *, sampled=None, temporary=False):
    """Return whether the persisted reading changed, including its freshness."""
    fields = {k: event[k] for k in (*COUNTERS, "context", "window")
              if type(event.get(k)) is int and event[k] >= (1 if k == "window" else 0)}
    model = clean(event.get("model"), 120)
    if not fields and not model:
        return False
    u = bee.setdefault("shortUsage" if temporary else "usage", {})
    at = stamp() if sampled is None else sampled
    # Same-time reports can still add a window or change the turn. Only these
    # need comparison. The nested turn baseline is replaced, never mutated.
    previous = u.copy() if u.get("at") == at else None
    turn = temporary or event.get("scope") == "turn"
    other_model = model and u.get("model") and model != u["model"]
    new_turn = turn and (u.get("_serial") != serial and u.get("_contextTurn") != serial)
    new_total = not turn and "total" in fields and fields["total"] != u.get("total")
    if other_model or new_turn or (new_total and "context" not in fields):
        for field in ("context", "contextAt", "_contextTurn", "window"):
            u.pop(field, None)
    if new_total:
        for field in ("input", "output", "cached"):
            if field not in fields:
                u.pop(field, None)
    if "context" in fields:
        # A new sample needs its own denominator. A model alias can resolve to
        # another context size, including between turns using the same label.
        u.pop("window", None)
        u["contextAt"] = at
        u["_contextTurn"] = serial
    elif u.get("context") is not None and "contextAt" not in u:
        u["contextAt"] = u.get("at", 0)
    if model:
        u["model"] = model
    if any(k in fields for k in COUNTERS):
        if turn:
            # Several events from one turn replace the last partial sample.
            if u.get("_serial") != serial:
                u["_base"] = {k: u[k] for k in COUNTERS if k in u}
                u["_serial"] = serial
            fields.update({k: u["_base"].get(k, 0) + fields[k] for k in COUNTERS if k in fields})
            u["scope"] = "turn"
        else:
            u.pop("_serial", None)
            u.pop("_base", None)
            u["scope"] = "session"
    u.update(fields, at=at)
    if "input" in fields and "output" in fields and "total" not in fields:
        u["total"] = u["input"] + u["output"]
    return u != previous

