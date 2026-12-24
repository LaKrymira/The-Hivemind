"""Synthetic snapshots for the Mac WebKit layout tests. No installed clients."""
import json
import sys
import tempfile
from common import Store, preset
from studio import Studio
from adapters import cage_models

with tempfile.TemporaryDirectory() as data:
    app=Studio(lambda _: None,Store(data))
    app.preferences["supervisorOnly"] = False  # exercise opt-in direct member conversations
    app.state.update(path="/dev/null/蜂群工作间",bees=preset(True))
    app.fs_ok=True
    for name in ("codex","cage","gravity"):
        sessions=[] if name=="cage" else [dict(id="inert",label="测试会话",mode="双向",status="空闲")]
        app.providers[name]=dict(available=True,detail="离线窗口测试",
                  models=[dict(id="test",label="Test model")],sessions=sessions,actions=[],
                  limits=[dict(name="7 天",percent=25,reset=0)])
    control=dict(type="control_response",response=dict(request_id="hivemind-models",subtype="success",
        response=dict(models=[dict(value=id,resolvedModel="claude-opus-5-5") for id in ("default","opus")])))
    app.providers["cage"].update(cage_models.catalog(json.dumps(control).encode()))
    docs = {}
    for b in [*app.bees, None]:
        item = app.books.read(app.root, app.bees, b)
        for key in ("path","template"):
            item.pop(key)
        docs[b["id"] if b else "models"] = item
    json.dump(app.snapshot()|dict(theme="light",pinned=False,recent=[],relay=True,sampleDocs=docs),
              sys.stdout,ensure_ascii=False)
