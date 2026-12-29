"""DeepSeek account balance. No model inference, workspace data or disk cache.

https://api-docs.deepseek.com/zh-cn/api/get-user-balance/
"""
from __future__ import annotations

import asyncio
from contextlib import closing
import http.client
import json
import re
import time

from common import stamp
from https_client import verified_context


HOST = "api.deepseek.com"
ROUTE = "/user/balance"
MAX_REPLY = 16_384
FRESH_MS = 15 * 60_000
FOREGROUND_INTERVAL = 180
SETTLE_SECONDS = 1.25
MISSING = "请先在个性化设置中配置 dsh 并录入 DeepSeek 密钥。"
INVALID = "DeepSeek 未返回有效的余额数据。"
OFFLINE = "暂时无法查询 DeepSeek 余额，请检查网络后重试。"
_AMOUNT = re.compile(r"(-?)([0-9]{1,12})(?:\.([0-9]{1,12}))?")


class BalanceError(Exception):
    """Messages are fixed locally. Never display HTTP headers, body or exceptions."""


def _amount(raw):
    # Keep exact decimal text, including tiny fractions and negative balances.
    match = _AMOUNT.fullmatch(raw) if isinstance(raw, str) else None
    if not match:
        raise BalanceError(INVALID)
    sign, whole, fraction = match.groups()
    whole = whole.lstrip("0") or "0"
    fraction = (fraction or "").rstrip("0").ljust(2, "0")
    return ("" if whole == "0" and fraction == "00" else sign) + whole + "." + fraction


def parse_balance(raw: bytes):
    """Project only the documented amount fields. Never infer a total or convert currency."""
    if not raw or len(raw) > MAX_REPLY:
        raise BalanceError(INVALID)
    try:
        data = json.loads(raw.decode("utf-8"))
        rows = data["balance_infos"]
        if (type(data["is_available"]) is not bool or not isinstance(rows, list)
                or not 1 <= len(rows) <= 2):
            raise BalanceError(INVALID)
        items = []
        for row in rows:
            currency = row["currency"]
            if currency not in ("CNY", "USD") or any(i["currency"] == currency for i in items):
                raise BalanceError(INVALID)
            items.append(dict(currency=currency, total=_amount(row["total_balance"]),
                              granted=_amount(row["granted_balance"]), toppedUp=_amount(row["topped_up_balance"])))
        return dict(available=data["is_available"], items=items)
    except (ValueError, KeyError, TypeError, RecursionError):
        raise BalanceError(INVALID) from None


def _download(key: str):
    if not isinstance(key, str) or not re.fullmatch(r"[!-~]{1,1024}", key):
        raise BalanceError("请重新录入 DeepSeek 密钥。")
    # A direct HTTPS connection to a fixed host. No inherited proxies, redirects,
    # cookies, client configuration, key logging or forwarding to a custom server.
    context = verified_context()
    with closing(http.client.HTTPSConnection(HOST, timeout=7, context=context)) as connection:
        connection.request("GET", ROUTE, headers={"Authorization": "Bearer " + key,
                                                  "Accept": "application/json", "Connection": "close"})
        with connection.getresponse() as response:
            if response.status in (401, 403):
                raise BalanceError("密钥无效或无余额查询权限，请检查 DeepSeek 密钥。")
            if response.status == 429:
                raise BalanceError("余额查询过于频繁，请稍后刷新。")
            if response.status != 200:
                raise BalanceError("DeepSeek 余额服务暂不可用，请稍后刷新。")
            if response.length is not None and response.length > MAX_REPLY:
                raise BalanceError(INVALID)
            return parse_balance(response.read(MAX_REPLY + 1))


async def read_official(key: str):
    try:
        return await asyncio.wait_for(asyncio.to_thread(_download, key), 10)
    except BalanceError:
        raise
    except Exception:
        raise BalanceError(OFFLINE) from None


def _empty(status="missing", detail=MISSING):
    return dict(status=status, detail=detail, items=[], available=None, sampledAt=0, expiresAt=0)


class AccountBalance:
    """One volatile account snapshot per credential, shared by all workspaces.

    Only the native host supplies the network reader. Tests and other embedders
    need to explicitly inject a reader. No periodic network or file checks.
    """
    def __init__(self, changed, reader=None):
        self._reader = reader
        self._changed = changed
        self._binding = None
        self._query = None
        self._settle = None
        self._dirty = False
        self._attempt = None
        self.public = _empty()

    def bind(self, binding):
        # Each native credential update creates a fresh (destination, key) tuple.
        # Never retain or flash the last account's money after removal or replacement.
        if binding is self._binding:
            return
        if self._settle:
            self._settle.cancel()
            self._settle = None
        if self._query:
            self._query.cancel()
            self._query = None
        self._binding = binding
        self._dirty = False
        self._attempt = None
        self.public = _empty("idle", "尚未查询。") if binding else _empty()
        if binding:
            self.request()

    def after_turn(self):
        if not self._binding or not self._reader:
            return
        # Coalesce simultaneous members. Allow one trailing sample if an earlier
        # request had already started before the last billable turn finished.
        self._dirty = True
        if not self._settle and not self._query:
            self._settle = asyncio.get_running_loop().call_later(SETTLE_SECONDS, self._after_settle)

    def _after_settle(self):
        self._settle = None
        if self._dirty:
            self.request(completed=True)

    def request(self, *, manual=False, completed=False):
        if not self._binding or not self._reader or self._query:
            return
        now = time.monotonic()
        if self._attempt is not None:
            elapsed = now - self._attempt
            if not manual and not completed and elapsed < FOREGROUND_INTERVAL:
                return
            if manual and elapsed < 1:
                return
            if self.public["status"] == "error" and not manual and elapsed < 30:
                self._dirty = False
                return
        if self._settle:
            self._settle.cancel()
            self._settle = None
        self._dirty = False
        self._attempt = now
        self.public = self.public | dict(status="loading", detail="正在查询 DeepSeek 余额。")
        self._query = asyncio.create_task(self._load(self._binding))
        self._changed()

    async def check_now(self):
        """Join the balance read; never start an inference or expose the key."""
        self.request(manual=True)
        if self._query:
            try:
                await asyncio.shield(self._query)
            except asyncio.CancelledError:
                if asyncio.current_task().cancelling():
                    raise
                return {}
        return self.public

    async def _load(self, binding):
        try:
            report = await self._reader(binding[1])
            when = stamp()
            update = dict(status="ready", detail="" if report["available"] else "账号余额不足。",
                          sampledAt=when, expiresAt=when + FRESH_MS,
                          available=report["available"], items=report["items"])
        except BalanceError as exc:
            update = dict(status="error", detail=str(exc))
        except Exception:
            update = dict(status="error", detail=OFFLINE)
        if self._binding is not binding or self._query is not asyncio.current_task():
            return
        self._query = None
        self.public = self.public | update
        self._changed()
        if self._dirty:
            self.after_turn()

    async def close(self):
        pending = self._query
        self.bind(None)
        if pending:
            await asyncio.gather(pending, return_exceptions=True)
