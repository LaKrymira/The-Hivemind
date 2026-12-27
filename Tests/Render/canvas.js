// Run in a real, off-screen macOS WKWebView. All state is disposable.
window.setMotionEnvironment({active:true,lowPower:false});
const assert=(truth,why)=>{if(!truth)throw new Error(why)};
const q=sel=>document.querySelector(sel);
const click=sel=>{
 const el=q(sel);
 assert(el&&!el.disabled&&el.getClientRects().length,sel);
 el.click();
};
const tick=()=>new Promise(resolve=>requestAnimationFrame(resolve));
const [king,worker,review,liaison]=S.bees;
const started=structuredClone(S);
const view=$('view'),bounds=view.getBoundingClientRect();
const subject=()=>board.nodes.get(worker.id);
const pointer=(type,x,y,target=document)=>{
 const e=new PointerEvent('pointer'+type,{pointerId:32,bubbles:true,clientX:x,clientY:y,
         button:0,buttons:type==='up'?0:1,cancelable:true,pointerType:'mouse'});
 target.dispatchEvent(e);
};
const checkFit=()=>{
 const box=view.getBoundingClientRect();
 for(const n of document.querySelectorAll('#cast .station,#wires .step .route')){
  const r=n.getBoundingClientRect();
  assert(r.left>=box.left-1&&r.right<=box.right+1&&r.top>=box.top-1&&r.bottom<=box.bottom+1,'clipped '+n.getAttribute('class'));
 }
 for(const n of document.querySelectorAll('.bar,.boardHead,.canvasTools,.feedHead,#rightHead')){
  assert(n.scrollWidth<=n.clientWidth+1,'toolbar overflow '+n.outerHTML.slice(0,45));
 }
};
checkFit();
assert(q('.hub .folderPixel')&&q('.hub').textContent.includes('蜂群工作间'),'missing directory');
assert(document.querySelectorAll('#cast .station.sleep').length===4,'sleeping nodes');
const face=subject().el.querySelector('.face');
const r=face.getBoundingClientRect(),x=Math.round(r.x+60),y=Math.round(r.y+40);
assert(document.elementFromPoint(x,y).closest('[data-node]')===subject().el,'drag hit target');
const start=[subject().x,subject().y],factor=ui.factor;
const path=()=>board.links.get(worker.id+'/'+king.id+'/step').el.firstElementChild.getAttribute('d');
const slot=board.nodes.get(review.id).x,delta=Math.round((slot-start[0])*factor*.75);
const initialPath=path();
pointer('down',x,y,document.elementFromPoint(x,y));
pointer('move',x-1,y+1);
assert(!board.gesture?.moved,'accidental drag');
pointer('move',x+delta,y+26);
await tick();
const newRect=face.getBoundingClientRect();
assert(path()!==initialPath&&subject().el.classList.contains('moving'),'routes not tracking drag');
const rectX=z=>z.left+z.width/2;
assert(Math.abs(rectX(newRect)-rectX(r)-delta)<1&&newRect.top===r.top,'track x and lock approval level');
window.receive({...S,providers:structuredClone(S.providers)});
assert(subject().el.querySelector('.face')===face,'loss of drag target on state snapshot');
pointer('up',x+delta,y+26);
const moved=structuredClone(board.points);
assert(subject().x===slot&&subject().y===start[1]&&subject().parent===king.id&&moved[worker.id],'wrong sibling order or manager');
assert(!ui.selected&&!ui.dialog,'drag opened chat');
window.receive({...S,positions:{}});
assert(subject().x===slot,'stale frame reset optimistic move');
window.receive({...S,positions:moved});
assert(!board.pending,'missing position confirmation');
pointer('down',x,y,face);pointer('move',x+65,y+38);
document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
assert(!board.gesture&&subject().x===slot&&board.history.length===1,'escape must revert');
click('[data-act="undo"]');
window.receive({...S,positions:{}});
assert(subject().x===start[0]&&subject().y===start[1],'undo move');
face.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true}));
assert(subject().x===slot&&subject().y===start[1],'keyboard reorder');
click('[data-act="arrange"]');
window.receive({...S,positions:{}});
assert(!board.pending&&ui.fit&&subject().x===start[0]&&subject().y===start[1],'restore layout');
const screen=[bounds.left+bounds.width*.4,bounds.top+bounds.height*.35],a=worldPoint(...screen);
zoomAt({clientX:screen[0],clientY:screen[1]},1.3);
assert(worldPoint(...screen).every((n,i)=>Math.abs(n-a[i])<1.5),'zoom changed point under cursor');
click('[data-act="fit"]');
const target={clientX:Math.round(bounds.left+bounds.width/2),clientY:Math.round(bounds.top+18),bubbles:true};
view.dispatchEvent(new MouseEvent('dblclick',target));
assert(ui.anchor&&$('overlay').classList.contains('anchored')&&$('beeName').value==='Bee2','anchor at point');
const form=q('.modal').getBoundingClientRect();
assert(form.left>0&&form.right<=innerWidth&&form.top>0&&form.bottom<=innerHeight,'inline editor cut off');
assert(board.ghost&&ui.anchor.point.every((n,i)=>n===worldPoint(target.clientX,target.clientY)[i]),'add placement');
click('#overlay [data-act="dismiss"]');
assert(!board.ghost&&!q('.ghost')&&!ui.anchor,'ghost leaked');
click('[data-card="'+worker.id+'"] [data-act="sub"]');
assert($('parent').value===worker.id&&$('beeName').value==='Bee2','inline subagent');
click('#overlay [data-act="dismiss"]');
const now=Date.now();
const providers=structuredClone(S.providers);
providers.gravity={...providers.gravity,quotaSource:'Test adapter',quotaAt:now,limitAt:now,limitUntil:now+5000,
 limits:[{name:'Gemini · 每周',percent:4.5},{name:'Gemini · 5 小时',percent:0},{name:'Claude / GPT · 每周',percent:67.25},
 {name:'Claude / GPT · 5 小时',percent:100},{name:'过期',percent:10,reset:(now-3000)/1000}]};
window.receive({...S,providers});
click('#sidebar');
assert($('layout').classList.contains('noPanel'),'hide sidebar');
window.receive({type:'showQuota'});
const quota=q('.quota[data-engine=gravity]');
assert(!$('layout').classList.contains('noPanel')&&quota.querySelectorAll('.quotaLine').length===4,'show detached detail');
assert(quota.textContent.includes('95.5%')&&quota.textContent.includes('100%')&&!quota.textContent.includes('过期'),'remaining vs expired');
window.receive({type:'state',...started,providers:{...providers,gravity:{...providers.gravity,limitUntil:now-1}}});
assert(!q('.quota[data-engine=gravity] .quotaLine'),'expired limits visible');
window.receive({type:'appearance',theme:'dark',quotaVisible:true});
assert($('quotaFloat').classList.contains('on'),'floating state');
click('[data-act="right"][data-id="chat"]');
const unsafe='src/<i id="xss">.txt';
function checkIconOnly(){
 assert(q('#traffic .parcel svg')&&q('#wires .pulseWire'),'Missing transfer icon or path');
 assert(!$('traffic').textContent.trim()&&!$('wires').textContent.trim()&&
        !q('#wires text,#traffic text,#wires foreignObject,#traffic foreignObject'),'Text on transfer path');
 for(const el of document.querySelectorAll('#wires,#wires *,#traffic,#traffic *')){
  for(const side of ['::before','::after']){
   assert(['none','normal','""',''].includes(getComputedStyle(el,side).content),'Generated label on transfer path');
  }
 }
}
const e={kind:'read',id:'f01',at:now,path:unsafe,actor:worker.id,source:'folder',target:worker.id,
         sender:'共享文件夹',receiver:worker.name,phase:'request'};
const live={...started,theme:'dark',busy:true,swarming:true,runs:[{stage:'worker',id:'t',done:1,total:4}],
  bees:[{...king,status:'done'},{...worker,status:'running'},{...review,status:'waiting'},{...liaison,status:'waiting'}],transfers:[e]};
window.receive(live);
assert(ui.feed==='flow'&&q('[data-card="'+worker.id+'"] .flying')&&q('.finished'),'running and sleeping');
assert(q('#traffic .request')&&$('rows').textContent.includes('请求读取')&&!$('xss'),'request escaping');
checkIconOnly();
assert(q('#rows [data-act="transfer"]').getAttribute('aria-label').includes(unsafe),'Missing accessible transfer path');
checkFit();
const result={...e,phase:'done'};
window.receive({...live,transfers:[result]});
assert(flights.active.size===1&&q('#traffic .read')&&$('rows').textContent.includes('已完成'),'update same operation');
const active=q('.parcel');
window.receive({...live,transfers:[result]});
assert(q('.parcel')===active,'repeated flight on same event');
click('#rows [data-act="transfer"]');
assert($('modalContent').textContent.includes(unsafe)&&!$('xss'),'detail escaping');
click('#overlay [data-act="replay"]');
assert(flights.active.get(result.id)?.replay,'single replay');
checkIconOnly();
const edit={...result,source:worker.id,target:'folder',sender:worker.name,receiver:'共享文件夹',kind:'edit',id:'f02',run:'t'};
const reviewStep={...result,source:worker.id,target:review.id,sender:worker.name,receiver:review.name,
   kind:'handoff',id:'f03',run:'t',phase:'sent',at:now+3};
const quiet={...started,transfers:[{...result,run:'t'},edit,reviewStep]};
window.receive(quiet);
click('#rows [data-act="transfer"][data-id="f01"]');
click('#overlay [data-act="trace"]');
assert(ui.dialog==='trace'&&document.querySelectorAll('.traceItem').length===3&&!$('xss'),'path trace');
click('#overlay [data-act="playFile"]');
assert(flights.replay.items.length===3&&q('#playback .chip').textContent.includes('1 / 3'),'sequence playback');
checkFit();
click('[data-act="nextPlay"]');
assert(flights.replay.index===1&&q('#traffic .write'),'next step');
click('[data-act="prevPlay"]');
assert(flights.replay.index===0&&q('#traffic .read'),'previous step');
click('[data-act="stopPlay"]');
assert(!flights.replay&&!flights.active.size&&!S.busy,'sequence end');
click('#feedInfo [data-act="playRun"]');
assert(flights.replay.items.length===3,'run playback');
const blast=S.bees.flatMap((b,i)=>S.bees.map((c,j)=>({...e,id:'op'+i+j,source:b.id,target:c.id})));
window.receive({...live,transfers:blast});
assert(!flights.replay&&$('playback').hidden,'live task has priority');
assert(flights.active.size<=5&&$('rows').querySelectorAll('.transferLine').length===16,'bounded simultaneous effects');
window.receive({...started,root:'/demo/second',transfers:[result],positions:{folder:[8,7]}});
assert(!flights.active.size&&!board.history.length&&board.points.folder[0]===8&&board.nodes.get('folder').y===board.nodes.get(king.id).y,'no replay or displaced root on workspace switch');
window.receive({...started,bees:[king,{...worker,remoteStatus:'running',observing:true},review,liaison]});
assert(subject().el.classList.contains('running'),'subscribed active task');
window.receive({...started,bees:[king,{...worker,remoteStatus:'idle',observing:true},review,liaison]});
assert(subject().el.classList.contains('sleep'),'remote sleep');
window.receive({...started,bees:[king,{...worker,observing:true},review,liaison]});
assert(subject().el.textContent.includes('状态未知'),'no invented remote state');
// One member can finish locally while the attached client starts another task.
// The portrait, count and status must follow each event in every live surface.
click('[data-card="'+worker.id+'"] .face');
const update=(patch,extras={})=>window.receive({...started,bees:[king,{...worker,...patch},review,liaison],...extras});
const portrait=(el,kind)=>{
 const icon=el.querySelector('.bee');
 assert(icon&&icon.classList.contains('flying')===(kind==='running'),'portrait flight '+kind);
 assert(icon.querySelector('.down use').getAttribute('href').endsWith('-sleep')===(kind==='sleep'),'portrait sleep '+kind);
};
const synced=(kind,label)=>{
 const card=subject().el;
 assert(card.classList.contains(kind)&&card.querySelector('.condition').textContent===label,'canvas '+label);
 assert(!!card.querySelector('.zzz')===(kind==='sleep'),'sleep marks '+label);
 assert(board.links.get(worker.id+'/'+king.id+'/step').el.classList.contains('active')===(kind==='running'),'wire '+label);
 assert(q('#selected .state.'+kind)?.textContent.startsWith(label),'selected '+label);
 if(ui.dialog==='detail')assert(q('#modalContent .state.'+kind)?.textContent.startsWith(label),'details '+label);
 portrait(card,kind);portrait($('selected'),kind);
 for(const key of ['sleep','running','waiting','unknown','off','error']){
  const total=document.querySelectorAll('#cast .station.'+key).length;
  assert(Number(q('#headline .count.'+key+' b')?.textContent||0)===total,'wrong '+key+' count');
 }
 checkFit();
};
update({status:'done'});synced('sleep','休眠');
assert(subject().el.querySelector('.finished'),'missing completion marker');
click('#selected [data-act="details"]');
update({status:'done',queued:2});synced('waiting','排队中');
update({attached:true});synced('unknown','状态未知');
update({tracking:true,remoteStatus:'running'});synced('running','工作中');
update({tracking:true,status:'running',remoteStatus:'waiting'});synced('waiting','等待中');
update({tracking:true,status:'done',remoteStatus:'idle'});synced('sleep','休眠');
update({tracking:true,status:'done',remoteStatus:'unknown'});synced('unknown','状态未知');
update({status:'done',remoteStatus:'unknown'});synced('unknown','状态未知');
update({tracking:true,remoteStatus:'error'});synced('error','异常');
update({enabled:false});synced('off','未参与');
update({status:'stopped'});synced('sleep','休眠');
update({status:'error'});synced('error','异常');
update({}, {providers:{...started.providers,codex:{available:false}}});synced('waiting','待连接');
const participants=Object.fromEntries([king,worker].map(b=>[b.id,{...b,status:'done'}]));
const pending={mode:'auto',id:'pending',text:'任务',stage:'work',leader:king.id,status:'paused',done:2,total:4,
   participants,steps:[{id:'item',member:worker.id,after:[],task:'验证',status:'waiting'}]};
update({status:'done'},{busy:true,swarming:true,paused:true,runs:[pending]});synced('waiting','已暂停');
assert(board.nodes.get(king.id).el.classList.contains('waiting'),'pending wrap classified as sleep');
update({status:'running'},{busy:true,swarming:true,paused:true,runs:[pending]});synced('running','工作中');
click('#overlay [data-act="dismiss"]');
click('#switch [data-act="mode"][data-id="members"]');
const row=()=>q('#members .memberMain[data-id="'+worker.id+'"]');
update({tracking:true,remoteStatus:'running'});
assert(row().querySelector('.state.running')?.textContent==='工作中','member list remote work');
portrait(row(),'running');
update({status:'done'});
assert(row().querySelector('.state.sleep')?.textContent.startsWith('休眠'),'member list sleep');
portrait(row(),'sleep');
assert(status(participants[worker.id]).includes('已完成')&&!status(participants[worker.id]).includes('休眠'),'history lost its result');
click('#switch [data-act="mode"][data-id="graph"]');
const mixed={...started,bees:[king,{...worker,tracking:true,remoteStatus:'unknown'},
   {...review,queued:1},{...liaison,enabled:false}],children:[
   {id:'job',owner:worker.id,name:'Subagent1',status:'running'},
   {id:'prior',owner:review.id,name:'Subagent2',status:'error'}]};
window.receive(mixed);
synced('unknown','状态未知');
for(const kind of ['running','sleep','waiting','error','unknown','off']){
 const n=q('#headline .count.'+kind+' b');
 assert(n?.getClientRects().length&&n.textContent==='1','hidden or missing '+kind);
}
assert(q('#headline .count.running').title.includes(worker.name+' / Subagent1'),'missing child in count detail');
click('#cast [data-act="child"][data-id="0"]');
assert(q('#modalContent .state.running'),'child work missing');
window.receive({...mixed,children:[{...mixed.children[0],status:'done'},mixed.children[1]]});
assert(q('#modalContent .state.sleep')?.textContent.includes('上一轮已完成'),'child detail failed to sleep');
click('#overlay [data-act="dismiss"]');
click('#selected [data-act="unselect"]');
window.receive(started);
await new Promise(resolve=>setTimeout(resolve,180));
checkFit();
return {width:innerWidth,drag:true,add:true,anchors:true,flight:true,expiry:true,restore:true,activitySync:true};

