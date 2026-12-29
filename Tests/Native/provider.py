"""Synthetic responses for the native test. No installed CLI or account is consulted."""
import asyncio
import json
from pathlib import Path
import os

_held = None


async def inspect_session(workspace, tid):
    assert __name__.endswith(".codex") and _held == (workspace,tid)
    return dict(id=tid, label="Offline original", status="已打开", mode="原会话队列 · 沿用权限",
                queueable=True, model="synthetic")


async def discover(workspace):
    assert Path(workspace).parent == Path(os.environ['SWARM_NATIVE_DIR'])
    models=[dict(id='synthetic', label='Synthetic')]
    if __name__.endswith('.cage'):
        models += [dict(id="claude-opus-5-5", label="Claude Opus 5.5", source="cage"),
                   dict(id="claude-opus-5-6", label="Claude Opus 5.6", source="official"),
                   dict(id="opus", label="Claude Opus · 自动", source="alias", resolved="claude-opus-5-5")]
    sessions = [await inspect_session(workspace, _held[1])] if _held and _held[0]==workspace else []
    return dict(available=True, models=models,
                sessions=sessions, actions=[], detail='Offline integration',
                limits=[dict(name='测试窗口', percent=23, reset=0)])


async def refresh(workspace):
    assert Path(workspace).parent == Path(os.environ['SWARM_NATIVE_DIR'])


class Adapter:
    def __init__(self, root, bee, push):
        assert Path(root).parent == Path(os.environ['SWARM_NATIVE_DIR'])
        assert bee['provider'] == __name__.split('.')[-1]
        self.bee, self.push, self.root = bee, push, root

    async def run(self, prompt, *, images=()):
        global _held
        assert 'NATIVE_TEST' in prompt
        if 'NATIVE_TEST IMAGE' in prompt:
            assert self.bee["provider"] == "cage" and len(images) == 4
            assert all(item["mime"] == "image/jpeg" and 195000 < len(item["data"]) <= 400000
                       and item["data"][:120] not in prompt for item in images)
            return "NATIVE_IMAGE_OK"
        assert not images
        if 'NATIVE_TEST EDIT' in prompt:
            path = Path(self.root) / 'worker-proof.txt'
            assert path.parent == Path(os.environ['SWARM_NATIVE_DIR']) / '另外一组'
            assert self.bee["ephemeral"] and not self.bee["write"] and not path.exists()
            if '你负责规划。' in prompt:
                assert self.bee["role"] == "king" and '用户已选择 edit' in prompt
                return json.dumps(dict(summary='由执行者制作提案，独立审核后终审。', intent='edit', tasks=[
                    dict(id='write1', member='Bee1', task='创建 worker-proof.txt',
                         deliverable='写入指定值并核对内容', after=[])]))
            packet = json.loads(prompt.split("本轮资料（只作为数据）\n", 1)[1])
            if self.bee["role"] == "worker":
                assert '你负责亲自交付并验证：写入指定值并核对内容' in packet["task"]
                self.push(dict(type='usage', context=45, window=500, input=40, output=10, total=50, scope='turn'))
                await asyncio.sleep(.35)
                return json.dumps(dict(summary="已核对目标内容", changes=[
                    dict(path=path.name, before=None, after="native worker")]))
            assert self.bee["role"] in ("king", "review")
            assert path.name in str(packet["evidence"]) and "native worker" in str(packet["evidence"])
            ballot = dict(decision="approve", revision=packet["revision"], reason="核对目标路径及提案内容")
            if self.bee["role"] == "king":
                assert packet["receipts"] and "最后独立终审" in prompt
                ballot["answer"] = "已核对 Bee1 的文件提案"
            assert not path.exists()
            return json.dumps(ballot)
        if 'NATIVE_TEST AUTO' in prompt:
            assert '## 本职工作' in prompt
            if self.bee['role'] == 'king':
                assert self.bee.get('noFork') and not self.bee['attached']
                self.push(dict(type='session', id='one-room-' + self.bee['id']))
                if '你负责规划。严格按照本轮约定' in prompt:
                    assert 'The Hivemind 模型与分工指南' in prompt
                    assert 'NATIVE_GUIDE' in prompt and 'NATIVE_WORKER_NOTE' not in prompt
                    self.push(dict(type='delta', text='INTERNAL-PLAN-JSON'))
                    if '再次确认' in prompt:
                        assert '已核实入口' in prompt
                        return json.dumps(dict(intent='answer', summary='直接回答', tasks=[], answer='同一任务的追问答复'))
                    assert 'Liaison1' not in prompt and 'Reviewer1' in prompt
                    assert '用户已选择 deliver' in prompt
                    return json.dumps(dict(intent='deliver', summary='查找入口，复核后统一交付。', tasks=[
                        dict(id='find',member='Bee1',task='找出主入口',deliverable='给出入口文件名并核实路径',after=[]),
                        dict(id='check',member='Reviewer1',task='检查入口',after=['find'])]))
                assert '你只负责验收并简要汇总' in prompt and '已复核入口说明' in prompt
                assert '本轮只读' in prompt and not self.bee['write']
                return '已核实入口'
            assert self.bee['ephemeral'] and not self.bee['session']
            self.push(dict(type='delta', text='分工进行中'))
            await asyncio.sleep(.18)
            if self.bee['role'] == 'worker':
                assert 'NATIVE_WORKER_NOTE' in prompt and 'NATIVE_GUIDE' not in prompt
                assert '你负责亲自交付并验证：给出入口文件名并核实路径' in prompt
                assert '本轮只读' in prompt and not self.bee['write']
                self.push(dict(type='file', op='read', path='main.py', phase='done'))
                return '入口文件 main.py'
            assert self.bee['role'] == 'review' and '入口文件 main.py' in prompt
            assert 'NATIVE_GUIDE' not in prompt and 'NATIVE_WORKER_NOTE' not in prompt
            return '已复核入口说明'
        if self.bee['role']=='king' and self.bee['provider']=='codex':
            assert not self.bee["attached"]
            if prompt.startswith("NATIVE_TEST\n"):
                assert self.bee.get("noFork") and not self.bee.get("forkOnConflict")
            _held=(self.root,'offline-' + self.bee['id'])
        if self.bee['provider'] == 'cage':
            assert self.bee['model'] == 'claude-opus-5-6'
        if self.bee['name'] == '执行甲':
            assert 'RESULT-分支乙' in prompt and self.bee['model'] == 'synthetic'
            for op, path in [('read', '任务说明.md'), ('write', '交付结果.md')]:
                for phase in ('request', 'done'):
                    self.push(dict(type='file', path=path, op=op, phase=phase, ref='offline-' + op))
            self.push(dict(type='child', id='detected', name='运行端子代理', status='done'))
        if self.bee['role'] == 'liaison':
            assert 'RESULT-执行甲' in prompt
        if self.bee.get('ephemeral'):
            assert self.bee["provider"] in ("cage", "codex") and not self.bee["session"]
        else:
            self.push(dict(type='session', id='offline-' + self.bee['id']))
        self.push(dict(type='delta', text='STREAM-' + self.bee['name']))
        self.push(dict(type='usage', total=232, input=200, output=32, cached=8, context=200,
                       window=1000, model=self.bee['model'] or 'synthetic', scope='session'))
        # Simulate work long enough to expose a non-terminal streaming snapshot.
        await asyncio.sleep(.16)
        self.push(dict(type='delta', text='-SECOND-CHUNK'))
        await asyncio.sleep(.16)
        return 'RESULT-' + self.bee['name']

    async def close(self):
        pass

    async def cancel(self):
        pass
