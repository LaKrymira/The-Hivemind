"""Call the staged MCP server with an ephemeral client. Refuse a non-test directory."""
import itertools
import json
import os
from pathlib import Path
import subprocess
import sys


stage = Path(os.environ['SWARM_NATIVE_DIR']).resolve()
assert stage.name.startswith('native-test-') and Path(__file__).resolve().is_relative_to(stage)
assert Path(os.environ['SWARM_STUDIO_HOME']).resolve() == stage / 'h'
assert (stage / '示例 工作间').is_dir()
ids = itertools.count()


def rpc(method, **kwargs):
    number = next(ids)
    req = dict(jsonrpc='2.0', id=number, method=method, params=kwargs)
    proc.stdin.write(json.dumps(req) + '\n')
    proc.stdin.flush()
    reply = json.loads(proc.stdout.readline())
    assert reply['id'] == number and 'error' not in reply
    return reply['result']


def request(op, **fields):
    data = rpc('tools/call', name='swarm_' + op, arguments=dict(project='示例 工作间', **fields))
    assert not data.get('isError'), data['content'][0]['text']
    result = json.loads(data['content'][0]['text'])
    assert result['ok'] and 'key' not in result
    return result


server = Path(__file__).with_name('server.py')
cmd = [sys.executable, '-I', '-B', server, '--client', 'cli', '--project-dir', stage]
with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
    assert rpc('initialize')['serverInfo']['name'] == 'swarm-bridge'
    assert len(rpc('tools/list')['tools']) == 5
    me = request('join', name='离线联调端')
    roster = request('roster')
    assert roster['id'] == me['id']
    review = next(m for m in roster['members'] if m['role'] == 'review')
    request('send', to='user', text='FROM_PEER')
    [m] = request('receive', timeout=7)['messages']
    assert m['text'] == 'FROM_MAC' and m['from'] == 'user'
    request('send', to='user', text='PEER_REPLY', replyTo=m['id'])
    sent = request('send', to=review['id'], text='NATIVE_TEST from peer')
    [answer] = request('receive', timeout=7)['messages']
    assert answer['text'] == 'RESULT-' + review['name'] and answer['replyTo'] == sent['id']
    request('leave')
assert proc.returncode == 0
