"""Single, application-owned briefing, separate from editable project handbooks."""
from pathlib import Path

SKILL_NAME = "hivemind-supervisor"
_FILE = Path(__file__).parent / "Handbook" / SKILL_NAME / "SKILL.md"
_BODY = _FILE.read_text(encoding="utf-8").split("## 分工\n", 1)[1].split("## 从桌面接入", 1)[0]
_PLAN, _REVIEW = (part.strip() for part in _BODY.split("## 验收\n", 1))
BRIEFING = f"## 分工\n\n{_PLAN}\n\n## 验收\n\n{_REVIEW}"


def instruction(member, phase, direct):
    """Send only the current stage, never the outer desktop-controller instructions."""
    if member["role"] == "router" and phase == "plan" and not direct:
        return (f"Skill: {SKILL_NAME}\n你是 Router，专职分配人力。主管负责终审和用户交付。\n"
                + _PLAN + "\n")
    if member["role"] != "king" or phase == "work":
        return ""
    if direct:
        body = "主管问答。需要团队执行时引导用户在主对话选择自动派工。不要代为启动新任务。"
    elif phase == "wrap":
        body = _REVIEW
    elif phase == "plan":
        body = _PLAN
    else:
        # A fixed pipeline uses assignment lines. Do not teach the JSON schema here.
        body = _PLAN.split("- 自动派工按本轮", 1)[0].rstrip()
    return f"Skill: {SKILL_NAME}\n{body}\n"


def report(run):
    """Give the lead tool evidence without treating time or claims as a proof of work."""
    pending = [s["id"] for s in run.get("steps", ()) if s.get("write") and not s.get("edits")]
    if pending and run.get("intent") == "edit":
        run["verification"] = "unverified"
    facts = []
    for member in run["participants"].values():
        work = member.get("work")
        if work:
            facts.append(f'{member["name"]} 已回复 {work["returned"]}/{work["assigned"]} 步，'
                         f'文件操作回执 {work["edits"]} 个路径')
    extra = ("\n未收到以下写入步骤的成功文件回执，请明确标为待核实，不能据此断言已修改或未修改。"
             + "、".join(pending)) if pending else ""
    return "\n工作台记录（回执不代表验收通过）\n" + "\n".join(facts) + extra if facts else ""
