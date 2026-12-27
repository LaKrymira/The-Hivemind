"""Build a deterministic, bottom-up approval order without dispatching anything."""
from common import PROVIDER, ROLE, check


def _member(rows, ident):
    check(isinstance(ident, str) and ident.strip(), "审批成员编号无效。")
    member = rows.get(ident)
    check(isinstance(member, dict) and member.get("id") == ident and member.get("enabled") is True,
          "提交人或上级未入选、已停用或编号不一致，请重新确认参与成员。")
    provider = member.get("provider")
    check(isinstance(provider, str) and provider in PROVIDER and provider != "peer"
          and member.get("attached") is False,
          "外部成员和接入的原会话不能参与受控审批。")
    check(isinstance(member.get("role"), str) and member["role"] in ROLE, "审批成员角色无效。")
    check(member["role"] != "router", "Router 只负责分工，不能提交或批准成果。")
    check(isinstance(member.get("parent"), str), "上级编号无效，无法审批。")
    return member


def _path(rows, supervisor, author):
    path = [author]
    while path[-1] != supervisor:
        parent = _member(rows, path[-1])["parent"]
        # Studio counts configured links. The implicit final handoff from a
        # top-level member to the supervisor isn't another configured link.
        check(not parent or len(path) <= 4, "上级关系最多嵌套四层。")
        parent = parent or supervisor
        check(parent not in path, "上级关系存在循环，无法审批。")
        path.append(parent)
    return path


def route(rows, supervisor, authors, reviewer="", *, text_only=False) -> list[tuple[str, list[str], list[str]]]:
    """Return (approver, direct reports, original contributors) for each batch.

    An empty report list is reserved for the optional independent file precheck.
    Only the named authors and their direct or indirect superiors report work.
    Text participants may also review descendants, never their own submission.
    Batches are deepest first with ties and member lists ordered by member ID.
    """
    check(isinstance(rows, dict) and all(isinstance(m, dict) for m in rows.values()), "审批名单无效。")
    check(isinstance(text_only, bool) and isinstance(reviewer, str), "审批方式或复核人编号无效。")
    root = _member(rows, supervisor)
    check(root["role"] == "king" and root["parent"] == ""
          and sum(m.get("role") == "king" for m in rows.values()) == 1,
          "请指定本轮唯一且没有上级的主管。")
    check(isinstance(authors, (list, tuple, set, frozenset)) and authors
          and all(isinstance(i, str) and i.strip() for i in authors), "缺少提交人或编号无效，无法生成审批顺序。")
    authors = set(authors)
    reports, contents, depth = {}, {}, {}
    for author in sorted(authors):
        role = _member(rows, author)["role"]
        if text_only:
            check(role != "king", "主管只能终审，不能提交自己的文字。")
        else:
            check(role == "worker", "仅 Worker 可以提交文件。")
        path = _path(rows, supervisor, author)
        for index, (child, parent) in enumerate(zip(path, path[1:])):
            reports.setdefault(parent, set()).add(child)
            contents.setdefault(parent, set()).add(author)
            depth[parent] = len(path) - index - 2
    if not text_only:
        check(reports.keys().isdisjoint(authors), "文件作者不能同时审批本批成果。")
        check(all(rows[i]["role"] != "liaison" for i in reports),
              "文件审批上级须为主管、Reviewer 或未提交本批文件的 Worker。")
    order = sorted(reports, key=lambda ident: (-depth[ident], ident))
    result = [(i, sorted(reports[i]), sorted(contents[i])) for i in order]
    if reviewer:
        check(_member(rows, reviewer)["role"] == "review" and reviewer not in authors,
              "请指定未参与本批提交的独立 Reviewer。")
        if reviewer in contents:
            check(contents[reviewer] == authors,
                  "指定的复核人仅是部分提交人的上级，请选择共同上级或独立 Reviewer。")
        else:
            check(not text_only, "文字仅沿提交人的上级链上报，不能另设预检人。")
            _path(rows, supervisor, reviewer)
            result.insert(0, (reviewer, [], sorted(authors)))
    return result
