"""One-shot upstream review worksheet. Only an exact --check contacts GitHub."""
from contextlib import closing
import http.client
import json
import re
import ssl
import sys
from time import monotonic
from typing import NamedTuple
from urllib.parse import urlencode


class Source(NamedTuple):
    repo: str
    path: str
    pin: str
    hypothesis: str
    counterexample: str


SOURCES = (
    Source("paperclipai/paperclip", "server/src/services/budget-reservations.ts",
           "739546914f83394b911dad1f98a6825c6520456c",
           "派发前预留额度并复核，能否减少并发重复占用？",
           "只剩一个名额时同时派发两次，等待期间又收到暂停。"),
    Source("langchain-ai/langgraph", "libs/langgraph/langgraph/pregel/_loop.py",
           "2d0dc8c66c5b11e74e58dbe7fa01a09b28158d26",
           "恢复时复用有效的已完成分支，能否减少重复调用？",
           "上游输入已经变化，或调用已送达但结果未知。"),
    Source("steipete/CodexBar", "docs/refresh-loop.md",
           "4fe80b9893462a85ea3a472f76afdcba2d913a27",
           "合并重复刷新，能否降低空闲唤醒和请求次数？",
           "切换账号后旧请求才返回，或休眠恢复时需要立即更新。"),
)
MAX_REQUESTS = len(SOURCES) * 3
MAX_BYTES = 128 * 1024
USAGE = "python3 -I -B Tools/research_review.py [--check]"
HEADERS = {"User-Agent": "The-Hivemind-Research-Review",
           "Accept": "application/vnd.github+json", "Connection": "close"}


def tls_context():
    # Do not enable TLS key logging from the environment.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    if sys.platform == "darwin" and not context.cert_store_stats()["x509_ca"]:
        context.load_verify_locations("/etc/ssl/cert.pem")
    return context


class StopCheck(Exception):
    """Only local, fixed explanations may be printed."""


class Metadata:
    def __init__(self):
        self.calls = 0
        self.deadline = monotonic() + 45
        self.limited = False

    def request(self, method, path):
        if self.limited:
            raise StopCheck("GitHub 限频")
        remaining = self.deadline - monotonic()
        if remaining <= 0 or self.calls >= MAX_REQUESTS:
            raise StopCheck("已达时间或请求上限")
        self.calls += 1
        with closing(http.client.HTTPSConnection(
                "api.github.com", timeout=min(8, remaining), context=tls_context())) as client:
            client.request(method, path, headers=HEADERS)
            with client.getresponse() as reply:
                if reply.status in (403, 429) or reply.getheader("Retry-After"):
                    raise StopCheck("GitHub 限频或拒绝访问")
                self.limited = reply.getheader("X-RateLimit-Remaining") == "0"
                if method == "HEAD" and reply.status == 404:
                    return False
                if reply.status != 200:
                    raise ValueError
                if method == "HEAD":
                    return True
                content_type = reply.getheader("Content-Type", "").partition(";")[0].strip().lower()
                size = reply.getheader("Content-Length")
                if content_type not in ("application/json", "application/vnd.github+json"):
                    raise ValueError
                if size is not None and not 0 < int(size) <= MAX_BYTES:
                    raise ValueError
                raw = reply.read(MAX_BYTES + 1)
                if len(raw) > MAX_BYTES or (size is not None and len(raw) != int(size)):
                    raise ValueError
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict):
            raise ValueError
        sha = data[0].get("sha")
        if not isinstance(sha, str) or not re.fullmatch("[0-9a-f]{40}", sha):
            raise ValueError
        return sha

    def compare(self, source):
        base = f"/repos/{source.repo}"
        history = base + "/commits?" + urlencode({"path": source.path, "per_page": 1})
        # A repository pin can be much newer than its last edit of this path.
        prior = self.request("GET", history + "&sha=" + source.pin)
        latest = self.request("GET", history)
        if prior == latest:
            return f"无变化 · 路径提交 {latest}"
        exists = self.request("HEAD", f"{base}/contents/{source.path}?ref={latest}")
        status = "变动待审" if exists else "路径缺失（可能删除或改名）"
        return f"{status} · 路径提交 {prior} → {latest}"


def main(args):
    if args and args != ["--check"]:
        print(USAGE)
        return 0 if args in (["--help"], ["-h"]) else 2
    check = Metadata() if args else None
    print("上游复核 · " + ("仅查询 GitHub 路径提交元数据" if check else "离线模板，未联网"))
    print("提交变化只提示复核。优势需独立验证，三方意见均待填写。")
    failed = False
    stopped = ""
    for source in SOURCES:
        print(f"\nhttps://github.com/{source.repo}/blob/{source.pin}/{source.path}")
        if stopped:
            print("未检查 · " + stopped)
        elif check:
            try:
                print(check.compare(source))
            except StopCheck as exc:
                stopped = str(exc)
                print("检查失败 · 停止后续请求 · " + stopped)
            except (OSError, http.client.HTTPException, ValueError, RecursionError):
                failed = True
                print("检查失败 · 无法连接或元数据无效")
        print("待验证优势 ·", source.hypothesis)
        print("反例 ·", source.counterexample)
        print("策略审阅人 ___ 适用条件及替代方案 ___ 决定 ___")
        print("证据审阅人 ___ 对照结果及反例 ___ 决定 ___")
        print("能耗审阅人 ___ 调用次数、唤醒及能耗实测 ___ 决定 ___")
    if check:
        print(f"\n本次请求 {check.calls} / {MAX_REQUESTS}")
    else:
        print("\n手动检查请执行 " + USAGE.replace("[--check]", "--check"))
    return int(failed or bool(stopped))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
