"""首次启动 / 修改接入来源后生成全新蜂群初始阵容。纯函数，不读写任何状态。"""
from itertools import cycle, islice, permutations

try:
    from . import common
except ImportError:  # 以 Engine 目录为模块路径运行时
    import common


SOURCES = ("codex", "gravity", "cage", "dsh", "local")
# 能直接操作项目文件的来源，优先担任 Worker。
FILE_CAPABLE = ("codex", "cage", "gravity")
# 原版默认阵容中的角色倾向：cage 审查、gravity 起草（联络）。
AFFINITY = {"review": "cage", "liaison": "gravity"}

# (成员名, 角色, 原版样式)
_SLOTS = (("Supervisor1", "king", 2), ("Bee1", "worker", 1),
          ("Reviewer1", "review", 3), ("Liaison1", "liaison", 4))
_EXTRA = ("Bee2", "worker", 1)


def normalize_sources(raw):
    """校验用户选择的来源，返回按用户顺序的列表副本（不排序）。"""
    if type(raw) is not list:
        raise ValueError("接入来源必须是列表。")
    if not raw:
        raise ValueError("请至少选择一个接入来源。")
    seen = set()
    for item in raw:
        if type(item) is not str:
            raise ValueError("接入来源只能是文字标识。")
        if item not in SOURCES:
            raise ValueError(f"未知的接入来源：{item[:40]}")
        if item in seen:
            raise ValueError(f"接入来源重复：{item}")
        seen.add(item)
    return list(raw)


def _effective(sources, private):
    if not private:
        return sources
    kept = [s for s in sources if s != "gravity"]
    # 只选了 gravity 时保留队形仅供展示，真实调度另有限制不可启动。
    return kept or sources


def _plan(sources):
    """返回与 _SLOTS(+_EXTRA) 对应的 provider 列表。"""
    n = len(sources)
    if n == 1:
        return sources * 4
    size = 5 if n == 5 else 4
    # 每个来源至少一次，不足的按已选列表循环补齐。
    pool = sources + list(islice(cycle(sources), size - n))
    king, rest = pool[0], pool[1:]
    roles = [role for _, role, _ in _SLOTS[1:]] + (["worker"] if size == 5 else [])
    capable = [s for s in sources if s in FILE_CAPABLE]
    candidates = capable or sources
    other = any(s != king and s in candidates for s in rest)
    order = {s: i for i, s in enumerate(sources)}

    def score(option):
        bee1 = option[0]
        affinity = sum(AFFINITY.get(r) == p for r, p in zip(roles, option))
        return (
            bool(capable) and bee1 not in FILE_CAPABLE,                   # Bee1 能操作文件
            affinity < len(AFFINITY),                                      # 完整保留原版分工
            other and bee1 == king,                                        # 尽量与主管不同
            -affinity,
            size == 5 and bool(capable) and option[-1] not in FILE_CAPABLE,
            tuple(order[p] for p in option),                              # 其余按用户顺序
        )

    return [king, *min(set(permutations(rest)), key=score)]


def starter(sources, *, private=False):
    """为全新蜂群生成初始 roster（新列表），只使用被选中的可用来源。"""
    chosen = _effective(normalize_sources(sources), bool(private))
    providers = _plan(chosen)
    slots = _SLOTS + ((_EXTRA,) if len(providers) == 5 else ())
    roster, ids = [], set()
    for (name, role, style), provider in zip(slots, providers):
        member = common.bee(name, role, style, provider, autoName=True)
        while member["id"] in ids:
            member["id"] = common.uid()
        ids.add(member["id"])
        roster.append(member)
    return roster
