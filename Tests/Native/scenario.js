// Runs only inside the test bundle with synthetic adapters. Wait for pushed UI events.
// The harness owns an invisible window. Drive the foreground motion path explicitly.
window.setMotionEnvironment({active:true,lowPower:false});
const requireThat = (condition, detail) => { if (!condition) throw new Error(detail); };
const query = sel => document.querySelector(sel);
const click = sel => {
    const el = query(sel);
    requireThat(el && !el.disabled && el.getClientRects().length, 'unavailable: ' + sel);
    el.click();
};
const fill = (id, value) => {
    $(id).value = value;
    $(id).dispatchEvent(new Event('input', {bubbles:true}));
    $(id).dispatchEvent(new Event('change', {bubbles:true}));
    requireThat($(id).value === value, 'cannot set ' + id);
};
const saw = new Set();
const signal = new EventTarget();
let problem = null;
function wait(check, label) {
    return new Promise((resolve, reject) => {
        const done = err => {
            clearTimeout(timer);
            signal.removeEventListener('packet', test);
            err ? reject(err) : resolve();
        };
        const timer = setTimeout(() => done(new Error('Timeout: ' + label)), 6500);
        function test() {
            try {
                if (problem) done(problem);
                else if (check()) done();
            } catch (e) { done(e); }
        }
        signal.addEventListener('packet', test);
        test();
    });
}
const original = window.receive;
window.receive = packet => {
    try {
        if (packet.type === 'fatal' || (packet.type === 'notice' && packet.error)) {
            throw new Error(packet.text||'Missing engine error text: '+packet.type+' · '+(S.runs[0]?.stage||'no run'));
        }
        original(packet);
        if (packet.type==='appearance' && packet.metricsMode) saw.add(packet.metricsMode+'-'+packet.metricsContent);
        if (packet.type==='state' && document.querySelector('#cast .station.running .flying')) saw.add('working');
        if (packet.type==='state' && document.querySelector('#traffic .parcel')) saw.add('flying');
        if (packet.type === 'state' && $('inbox').textContent.includes('STREAM-')) saw.add('state');
        if (packet.type === 'stream' && $('chatStreams').textContent.includes('-SECOND-CHUNK')) {
            saw.add('stream');
        }
    } catch (e) { problem = e; }
    signal.dispatchEvent(new Event('packet'));
};
const ready = path => S.root === path && S.fs && S.relay &&
    ['codex', 'gravity', 'cage'].every(p => S.providers[p]?.available &&
                                          S.providers[p].detail === 'Offline integration');
const member = name => S.bees.find(b => b.name === name);
window.nativeCheck = {
    async boot() {
        await wait(()=>ui.dialog==='sources' && S.preferences.needsSetup, 'onboarding');
        requireThat(!S.root && !S.relay && !Object.keys(S.providers).length, 'discovery before setup');
        requireThat(!S.bees.length&&!document.querySelector('#graph [data-card]'), 'team visible before selection');
        requireThat(S.preferences.supervisorOnly && $('sourceSave').disabled, 'defaults');
        requireThat(S.appUpdate?.current && S.appUpdate.status==='idle' && !S.appUpdate.checkedAt,
                    'release check ran before initial setup');
        requireThat(document.querySelectorAll('#srcList [data-source]').length===5,'five providers');
        for (const p of ['codex','gravity','cage'])click('[data-src-row="'+p+'"]');
        click('#sourceSave');
        await wait(() => S.root===first&&S.fsPending&&$('shareHint').textContent.includes('等待文件访问'),
                   'responsive while connecting file observer');
        requireThat(document.querySelectorAll('#graph [data-card]').length===4,'canvas blocked on file observer');
        $('prompt').value='文件权限确认期间的草稿';
        await wait(() => ready(first), 'first workspace ready');
        requireThat(!S.fsPending&&$('prompt').value==='文件权限确认期间的草稿','access erased pending draft');
        $('prompt').value='';
        requireThat($('folder').textContent.includes('示例 工作间') && S.bees.length === 4,
                    'startup UI missing project or roles');
        requireThat(document.querySelectorAll('#graph [data-card]').length === 4, 'initial cards');
        requireThat(S.preferences.sources.join(',')==='codex,gravity,cage','sources not retained');
        requireThat(S.preferences.supervisorOnly && S.preferences.trimInternal, 'safe retention defaults');
        team();click('[data-act="showSkill"]');
        await wait(()=>ui.dialog==='supervisorSkill' && $('modalContent').textContent.includes('验收'),
                   'supervisor skill in signed host');
        click('#overlay [data-act="team"]');click('[data-act="historyPreview"]');
        await wait(()=>$('toast').textContent.includes('没有可精简'), 'read-only history preview');
        dismiss();
        click('#preferences');click('#prefSupervisorOnly');click('#prefTrimInternal');click('[data-pref-act="save"]');
        await wait(()=>!ui.dialog && !S.preferences.supervisorOnly,'enable direct member chat for legacy scenarios');
    },
    async updates(current) {
        await wait(()=>S.appUpdate?.available && !$('updateBadge').hidden, 'release badge');
        requireThat(S.appUpdate.current === current && S.appUpdate.latest === '9.8.7', 'trusted version');
        click('#updateBadge');
        await wait(()=>$('prefPanel-updates') && !$('prefOpenRelease').hidden, 'release details');
        requireThat(S.appUpdate.download?.status==='ready' && !$('prefAutoDownload').checked, 'unexpected first download');
        click('#prefDownloadAction');
        await wait(()=>S.appUpdate.download?.status==='verified' && $('prefDownloadAction').textContent.includes('显示文件'),
                   'verified manual download on private bridge');
        click('#prefAutoUpdate');
        await wait(()=>!S.appUpdate.automatic, 'native automatic check switch');
        click('#prefCheckUpdate');
        await wait(()=>S.appUpdate.latest === '9.8.8' && $('prefLatestVersion').textContent==='9.8.8',
                   'native manual release check');
        requireThat(!S.appUpdate.automatic && S.appUpdate.checkedAt>0, 'manual check changed preference');
        click('#prefAutoUpdate');
        await wait(()=>S.appUpdate.automatic, 'automatic checks restored');
        requireThat(S.appUpdate.download.status==='ready' && !S.appUpdate.download.automatic, 'download started without opting in');
        click('#prefAutoDownload');
        await wait(()=>S.appUpdate.download?.automatic && S.appUpdate.download.status==='verified',
                   'automatic download after opt-in');
        click('#prefAutoDownload');
        await wait(()=>!S.appUpdate.download.automatic, 'automatic download disabled');
        dismiss();
    },
    async instruments() {
        requireThat($('instruments').getClientRects().length && S.metricsMode === 'open','missing usage bar');
        click('#instruments .barFold');
        await wait(()=>saw.has('compact-all'),'compact appearance');
        click('#instruments .barClose');
        await wait(()=>saw.has('hidden-all') && $('instruments').hidden,'hidden appearance');
        click('#metricsSwitch');
        click('#popover [data-act="metricsContent"][data-id="quota"]');
        await wait(()=>saw.has('open-quota') && !query('.tokenInstrument'),'quota only');
        click('#metricsSwitch');
        click('#popover [data-act="metricsContent"][data-id="all"]');
        await wait(()=>saw.has('open-all') && query('.tokenInstrument'),'both metrics');
    },
    async edit() {
        const rect=$('view').getBoundingClientRect();
        const X=rect.left+rect.width/2, Y=rect.top+46, point=worldPoint(X,Y);
        $('view').dispatchEvent(new MouseEvent('dblclick',{clientX:X,clientY:Y,bubbles:true}));
        requireThat($('beeName')?.value==='Bee2'&&ui.anchor?.point,'inline create');
        const at=ui.anchor.point;
        click('#overlay [data-act="save"]');
        await wait(()=>member('Bee2')&&S.positions[member('Bee2').id],'created on canvas');
        const fresh=member('Bee2').id, coords=S.positions[fresh];
        requireThat(coords.every((value,i)=>Math.abs(value-at[i])<.01&&Math.abs(value-point[i])<2),'save point');
        const face=query('[data-node="'+fresh+'"] .face');
        const press=(node,type,x,y)=>node.dispatchEvent(new PointerEvent(type,{pointerId:8,pointerType:'mouse',
             button:0,buttons:type==='pointerup'?0:1,clientX:x,clientY:y,bubbles:true,cancelable:true}));
        const node=board.nodes.get(fresh),parent=node.parent,level=node.y;
        const peers=board.nodes.get(parent).children.filter(n=>n.y===level);
        const target=peers.at(-1)===node?peers[0]:peers.at(-1);
        requireThat(target&&target!==node,'missing peer at same level');
        const nextX=200+(target.x-node.x)*ui.factor,slot=target.x;
        press(face,'pointerdown',200,200);press(document,'pointermove',nextX,231);press(document,'pointerup',nextX,231);
        await wait(()=>S.positions[target.key] && board.nodes.get(fresh).x===slot,'sibling order committed via Swift');
        requireThat(board.nodes.get(fresh).parent===parent&&board.nodes.get(fresh).y===level,'drag changed approval chain');
        click('#arrange [data-act="undo"]');
        await wait(()=>S.positions[fresh][0]===coords[0],'drag reverted via Swift');
        const old = S.bees[0].id;
        click('[data-act="team"]');
        click('[data-act="preset"][data-id="mixed"]');
        click('[data-act="confirmed"]');
        await wait(() => S.bees[0].id !== old && S.bees.some(b => b.provider === 'cage') &&
                         S.bees.some(b => b.provider === 'gravity'), 'mixed template');
        const reviewer = S.bees.find(b => b.provider === 'cage');
        click('#graph [data-act="select"][data-id="' + reviewer.id + '"]');
        click('#selected [data-act="edit"]');
        click('#opusVersions [data-id="claude-opus-5-5"]');
        requireThat($('model').value === 'claude-opus-5-5', 'pin 5.5');
        click('#opusVersions [data-id="claude-opus-5-6"]');
        click('#overlay [data-act="save"]');
        await wait(()=>!ui.dialog && find(reviewer.id)?.model==='claude-opus-5-6','save 5.6');
        requireThat($('selected').textContent.includes('Opus 5.6'),'selected Cage version');
        const worker = S.bees.find(b => b.role === 'worker');
        click('#graph [data-act="select"][data-id="' + worker.id + '"]');
        click('#selected [data-act="edit"]');
        fill('beeName', '执行甲');
        fill('duty', '只读验证');
        fill('model', 'synthetic');
        click('[data-act="save"]');
        await wait(() => !ui.dialog && member('执行甲')?.model === 'synthetic', 'edit reflected');
        requireThat(member('执行甲').duty === '只读验证' && !member('执行甲').write, 'member duty');
        click('#selected [data-act="sub"]');
        fill('beeName', '分支乙');
        fill('provider', 'gravity');
        click('[data-act="save"]');
        await wait(() => !ui.dialog && member('分支乙')?.parent === worker.id, 'nested member');
        requireThat(member('分支乙').provider === 'gravity' &&
                    $('graph').textContent.includes('分支乙'), 'child rendered');
        requireThat(S.positions[member('分支乙').id] && !S.positions[fresh], 'reset or child position');
    },
    async flow() {
        click('#selected [data-act="unselect"]');
        click('#recipient [data-act="targets"]');
        click('#popover [data-act="dispatchMode"][data-id="full"]');
        fill('prompt', 'NATIVE_TEST');
        click('#send');
        requireThat(ui.dialog === 'confirm', 'pipeline requires confirmation');
        requireThat(document.querySelectorAll('.pipelineRoster .autoChoice').length===5 &&
                    $('modalContent').textContent.includes('主会话') &&
                    $('modalContent').textContent.includes('临时执行'), 'session disclosure');
        click('[data-act="confirmed"]');
        await wait(() => !S.busy && S.runs[0]?.status === 'done', 'pipeline completion');
        const run = S.runs[0], liaison = S.bees.find(b => b.role === 'liaison');
        requireThat(run.temporary.length===2 && S.bees.filter(b=>b.provider==='codex'&&b.session).length===1 &&
                    S.bees.every(b=>!run.temporary.includes(b.id)||!b.session),'persistent helper session');
        requireThat(saw.has('state') && saw.has('stream') && run.done === 5 && run.total === 5, 'stream or progress');
        requireThat(S.messages.some(m => m.to === 'user' && m.from === liaison.id &&
                         m.text === 'RESULT-' + liaison.name), 'liaison response');
        requireThat($('graph').textContent.includes('Subagent1') && S.children.some(c=>c.sourceName==='运行端子代理'), 'runtime child');
        requireThat(saw.has('working') && saw.has('flying'), 'live status or flight missing');
        requireThat(!query('#cast .station.running')&&query('#cast .station.sleep .zzz'), 'did not return to sleep');
        const worker=member('执行甲').id;
        const written=S.transfers.filter(e=>e.path==='交付结果.md');
        requireThat(written.length===1&&written[0].phase==='done'&&written[0].source===worker&&written[0].target==='folder','write receipt');
        requireThat(S.transfers.some(e=>e.kind==='read'&&e.source==='folder'&&e.target===worker),'read receipt');
        click('#feedTabs [data-id="flow"]');
        click('#rows [data-act="transfer"][data-id="'+written[0].id+'"]');
        requireThat($('modalContent').textContent.includes('交付结果.md'),'inspect flight');
        click('#overlay [data-act="replay"]');
        const replay=flights.active.get(written[0].id);
        requireThat(replay?.replay&&replay.event.path==='交付结果.md'&&!$('traffic').textContent.trim()&&
                    !$('wires').textContent.trim()&&!S.busy,'icon-only replay');
        click('[data-act="right"][data-id="usage"]');
        const usage = $('meters').textContent;
        requireThat(usage.includes('1,160') && usage.includes('20%'), 'token or context missing');
        click('[data-act="right"][data-id="quota"]');
        requireThat($('meters').textContent.includes('77%'), 'remaining quota missing');
        click('[data-act="right"][data-id="chat"]');
    },
    async relay() {
        await wait(() => S.approvals.some(a => a.type === 'join' && a.client === 'cli' && a.name === '离线联调端'), 'join');
        requireThat(S.approvals.length === 1, 'unexpected pairing request');
        click('#approvals [data-act="allow"]');
        await wait(() => member('离线联调端')?.listening && $('inbox').textContent.includes('FROM_PEER'),
                   'authenticated peer');
        click('#graph [data-act="select"][data-id="' + member('离线联调端').id + '"]');
        fill('prompt', 'FROM_MAC');
        click('#send');
        await wait(() => S.approvals.some(a => a.type === 'forward' &&
                         a.name === '离线联调端' && a.text === 'NATIVE_TEST from peer'), 'model approval');
        requireThat(S.approvals.length === 1, 'unexpected forward');
        click('#approvals [data-act="allow"]');
        await wait(() => !member('离线联调端') && $('inbox').textContent.includes('PEER_REPLY'), 'peer reply');
        const sent = S.messages.find(m => m.text === 'FROM_MAC');
        requireThat(sent && S.messages.some(m => m.replyTo === sent.id && m.text === 'PEER_REPLY'),
                    'reply was not correlated');
    },
    async file() {
        await wait(() => S.files.some(f => f.path === '预览 甲.txt'), 'file event');
        requireThat(!S.files.some(f => f.path === '.env'), 'sensitive path listed');
        click('[data-act="feed"][data-id="files"]');
        requireThat($('rows').textContent.includes('预览 甲.txt'), 'file name');
        click('#rows [data-act="preview"]');
        await wait(() => ui.dialog === 'preview', 'file preview');
        requireThat(query('#modalContent pre').textContent.includes('<script>bad()</script>') &&
                    !query('#modalContent script'), 'file content must remain inert text');
        click('#overlay [data-act="dismiss"]');
    },
    async switched() {
        await wait(() => ready(second), 'second workspace');
        requireThat(!S.messages.length && !S.runs.length && !member('执行甲') && !S.files.length &&
                    !S.transfers.length && !Object.keys(S.positions).length && !flights.active.size,
                    'project state leakage');
    },
    async handbook() {
        for(const [who,marker] of [[member('Bee1').id,'NATIVE_WORKER_NOTE'],['models','NATIVE_GUIDE']]){
            click('#team');
            click('#modalContent [data-act="openBook"][data-id="'+who+'"]');
            await wait(()=>ui.dialog==='book' && query('.bookPage') && currentBook.id===who,'read Markdown');
            requireThat(currentBook.filename.endsWith('.md') && !currentBook.body.includes(marker),'unexpected Markdown file');
            click('#overlay [data-act="editBook"]');
            fill('bookText',$('bookText').value+'\n\n'+marker);
            click('#overlay [data-act="saveBook"]');
            await wait(()=>query('.bookPage')?.textContent.includes(marker),'saved Markdown');
            click('#overlay [data-act="dismiss"]');
        }
        requireThat(S.messages.length===0&&S.runs.length===0,'reading Markdown started a task');
    },
    async connectionTest() {
        const before=JSON.stringify([S.messages,S.runs]);
        fill('prompt','NATIVE_TEST unsent draft');
        click('#testLinks');
        await wait(()=>ui.dialog==='connectionTest'&&
                   query('#overlay [data-act="testLinks"]')?.disabled===false,'manual connection results');
        requireThat(document.querySelectorAll('#testSources [data-level="ok"]').length===3&&
                    !S.busy&&JSON.stringify([S.messages,S.runs])===before,'check started a task or failed');
        click('#overlay .modalHead [data-act="dismiss"]');
        requireThat($('prompt').value==='NATIVE_TEST unsent draft','check discarded draft');
        fill('prompt','');
    },
    async automatic() {
        requireThat(isAuto()&&$('rightHead').textContent.includes('主对话'), 'default group mode');
        fill('prompt','NATIVE_TEST AUTO 只读核对入口');
        click('#send');
        const liaison=member('Liaison1');
        click('input[name="intent"][value="deliver"]');
        click('#modalContent [data-person="'+liaison.id+'"]');
        fill('callLimit','24');
        click('#rememberDispatch');
        await wait(()=>roomDefaults().intent==='deliver'&&roomDefaults().callLimit===24&&projectPlan()&&
                   $('rememberDispatch')?.textContent==='已是默认','persist dispatch from confirmation');
        requireThat(!S.busy&&!S.runs.length&&$('prompt').value.includes('NATIVE_TEST AUTO')&&
                    !query('#modalContent [data-person="'+liaison.id+'"]').checked,'saving submitted or lost selection');
        click('#overlay .modalHead [data-act="dismiss"]');
        click('#send');
        requireThat(!ui.dialog,'saved room unexpectedly asked again');
        await wait(()=>query('.stepFold .streaming')?.textContent.includes('分工进行中'),'public step stream');
        requireThat(!$('inbox').textContent.includes('INTERNAL-PLAN-JSON'),'raw planner stream leaked');
        await wait(()=>!S.busy&&S.runs[0]?.status==='done','automatic dispatch');
        const r=S.runs[0];
        requireThat(r.requestedIntent==='deliver'&&r.intent==='deliver'&&
                    r.steps[0].deliverable==='给出入口文件名并核实路径'&&
                    $('inbox').textContent.includes('负责产物 · Bee1'),'worker deliverable');
        requireThat(r.total===4&&r.done===4&&r.steps.length===2&&r.steps[1].after[0]==='find'&&
                    r.summary==='已核实入口'&&!r.participants[liaison.id], 'plan and synthesis');
        requireThat(S.bees.length===4&&S.bees.filter(b=>b.session).length===1&&S.root===second&&
                    S.messages.length===4&&S.messages.every(m=>m.run===r.id),
                    'turn opened another conversation or project');
        requireThat(S.transfers.some(e=>e.kind==='assign')&&
                    S.transfers.some(e=>e.kind==='handoff'&&e.path==='main.py'),'step and file handoff');
        requireThat(!query('.stepFold')&&$('inbox').textContent.includes(r.summary),'compact final');
        click('.runFold>.foldTrigger');
        click('.stepFold>.foldTrigger');
        requireThat($('inbox').textContent.includes('入口文件 main.py'),'read assignment result');
    },
    async follow() {
        const firstId=S.runs[0].id;
        click('.exchange [data-act="follow"]');
        requireThat(!$('followUp').hidden&&conversation.follow===firstId,'followup anchor');
        fill('prompt','NATIVE_TEST AUTO 再次确认');
        click('#recipient .targetBtn');click('#popover [data-act="reviewDispatch"]');
        requireThat(query('input[name="intent"][value="deliver"]').checked,'follow-up did not remember default');
        click('input[name="intent"][value=""]'); // Allow the supervisor to answer this question alone.
        click('#overlay [data-act="confirmed"]');
        await wait(()=>!S.busy&&S.runs.length===2&&S.runs[0].status==='done','followup reply');
        requireThat(S.runs[0].thread===firstId&&S.runs[0].total===1&&S.runs[0].summary==='同一任务的追问答复'
                    &&document.querySelectorAll('.topic').length===1&&!query('.runFold')&&$('followUp').hidden,
                    'followup did not share the same conversation');
        click('.pastFold>.foldTrigger');
        requireThat($('inbox').textContent.includes('已核实入口'),'earlier answer lost');
    },
    async editGoal() {
        const b=member('Bee1').id,oldSession=member('Supervisor1').session;
        click('#graph [data-act="select"][data-id="'+b+'"]');
        click('#selected [data-act="edit"]');
        requireThat(!$('write').checked,'fixture is not read-only');
        click('#write');click('#overlay [data-act="save"]');
        await wait(()=>!ui.dialog&&find(b)?.write,'save synthetic worker permission');
        click('#selected [data-act="unselect"]');
        fill('prompt','NATIVE_TEST EDIT 创建文件并读回核对');
        click('#send');
        requireThat(query('input[name="intent"][value="deliver"]').checked&&$('callLimit').value==='24',
                    'saved defaults missing on next task');
        click('input[name="intent"][value="edit"]');
        click('#overlay [data-act="confirmed"]');
        const tile=()=>query('.presenceMember[data-id="'+b+'"]')?.textContent||'';
        await wait(()=>S.busy&&find(b).contextLive&&tile().includes('已唤醒')&&tile().includes('9%'),'live worker context');
        await wait(()=>!S.busy&&S.runs[0]?.status==='done'&&S.files.some(f=>f.path==='worker-proof.txt')&&
                       !find(b).contextLive&&tile().includes('休眠')&&tile().includes('上次'),'completed worker context');
        const run=S.runs[0];
        requireThat(run.intent==='edit'&&run.steps[0].write&&run.steps[0].member===b&&
                    run.approval?.status==='published'&&run.approval.checks===2&&run.budget.used===4&&
                    run.summary.startsWith('已核对 Bee1 的文件提案')&&oldSession===member('Supervisor1').session&&
                    !find(b).session,'edit roles, summary and session');
        requireThat(recordedEdits(run,b,'write1').join(',')==='worker-proof.txt'&&
                    !recordedEdits(run,run.leader).length&&
                    S.projectProgress.files===1&&S.projectProgress.approved===2&&
                    $('inbox').textContent.includes('已应用到项目'),'confirmed write attribution');
    },
    async binding() {
        const supervisor = S.bees.find(b=>b.role==='king');
        const old=supervisor.session, count=S.messages.length;
        requireThat(!!old&&supervisor.codexInUse&&!supervisor.attached,'writer collision detected after restore');
        click('#approvals [data-act="bindCodex"]');
        requireThat($('joinCodex').checked&&$('model').disabled,'switch not explicit');
        click('#overlay [data-act="save"]');
        await wait(()=>!ui.dialog && find(supervisor.id)?.attached,'rebound same ID');
        requireThat(find(supervisor.id).session===old && !find(supervisor.id).codexInUse &&
                    !S.busy&&S.messages.length===count,'unexpected session change or submission');
        fill('prompt','NATIVE_TEST confirmation only');
        click('#send');
        requireThat(ui.dialog==='confirm'&&$('dialogTitle').textContent.includes('原会话'),'queue must be confirmed');
        click('#overlay [data-act="dismiss"]');
        fill('prompt','');
    },
    async images() {
        const cage = S.bees.find(b=>b.provider==='cage');
        selectMember(cage.id);
        const data=new DataTransfer(),canvas=document.createElement('canvas');
        canvas.width=690;canvas.height=520;
        const ctx=canvas.getContext('2d'),pixels=ctx.createImageData(canvas.width,canvas.height);
        let seed=7;
        for(let i=0;i<pixels.data.length;i++){
            seed=(Math.imul(seed,1664525)+1013904223)>>>0;
            pixels.data[i]=i%4===3?255:seed>>>24;
        }
        ctx.putImageData(pixels,0,0);
        const png=await new Promise(resolve=>canvas.toBlob(resolve));
        for(let i=0;i<4;i++)data.items.add(new File([png],'offline-'+i+'.png',{type:'image/png'}));
        const picker=$('imageFiles'),tray=$('imageTray');
        picker.files=data.files;picker.dispatchEvent(new Event('change',{bubbles:true}));
        await new Promise((resolve,reject)=>{
            const timer=setTimeout(()=>{observer.disconnect();reject(Error('image encoding timeout'))},10000);
            const observer=new MutationObserver(()=>{
                if(!imageInput.busy()){observer.disconnect();clearTimeout(timer);resolve()}
            });
            observer.observe(tray,{attributes:true,subtree:true});
        });
        const batch=imageInput.payload(),serialized=JSON.stringify(batch);
        requireThat(batch.length===4&&serialized.length>800000&&serialized.length<1610000,'packed images');
        fill('prompt','NATIVE_TEST IMAGE');click('#send');
        await wait(()=>!S.busy&&S.messages.at(-1)?.text==='NATIVE_IMAGE_OK','native image delivery');
        requireThat(tray.hidden&&!imageInput.has()&&!$('prompt').value&&S.messages.at(-2).imageCount===4&&
            !JSON.stringify(S).includes(batch[0].data.slice(-200)),'raw image remained in app state');
        selectMember();
    },
    async restore() {
        await wait(() => S.files.some(f => f.path === 'current.txt'), 'second watcher');
        requireThat(!S.files.some(f => f.path === 'old.txt'), 'first watcher still active');
        click('#folder');
        click('#popover [data-act="recent"][data-id="' + CSS.escape(first) + '"]');
        await wait(() => ready(first), 'restore first workspace');
        const cage = S.bees.find(b=>b.provider==='cage');
        requireThat(cage?.model==='claude-opus-5-6' && cage.usage?.model===cage.model,'restored Opus selection and report');
        requireThat(member('执行甲')?.model === 'synthetic' && member('分支乙')?.usage?.total === 232 &&
                    S.positions[member('分支乙').id] && S.transfers.some(e=>e.path==='交付结果.md') && !flights.active.size &&
                    S.runs[0]?.status === 'done' && !S.busy && !member('离线联调端'),
                    'persisted state');
    }
};
