// The status bar, member sheet and graph share a packet. No client or model runs.
const check=(v,msg)=>{if(!v)throw new Error(msg)};
const first=sel=>document.querySelector(sel);
const tap=sel=>{const n=first(sel);check(n&&!n.disabled,'missing '+sel);n.click()};
const doc=structuredClone(S),[k,b,r]=doc.bees;
doc.bees=[k,b,r];doc.root='/offline/Studio';doc.theme=innerWidth>1000?'dark':'light';
const now=Date.now();
Object.assign(k,{session:'one',tracking:true,remoteStatus:'idle',usage:{context:6800,window:10000,total:18214,contextAt:now-80000}});
Object.assign(b,{provider:'gravity',session:'two',tracking:true,remoteStatus:'running',contextLive:true,
 usage:{context:5000,window:10000,total:15000,contextAt:now}});
Object.assign(r,{provider:'cage',session:'three',status:'done',usage:{total:3109,context:2800,contextAt:now-120000}});
doc.providers.cage.bridge='unloaded';doc.cageDesktop='asleep';
const push=()=>window.receive(structuredClone(doc));
const tile=id=>first('.presenceMember[data-id="'+id+'"]');
push();
const rechecks=[],activity=()=>recheckExpiredReport(action=>rechecks.push(action));
S.providers.codex={...S.providers.codex,limits:[{percent:35}],limitUntil:now+60000};
activity();check(!rechecks.length,'fresh quota was queried');
S.providers.codex.limitUntil=now-100;
activity();activity();
check(rechecks.join(',')==='activated','one refresh per expired report on interaction');
push();
check(first('.presenceDesktop').textContent.includes('未唤醒')&&first('.presenceDesktop').title.includes('插件未加载'),'Cage Desktop asleep distinct from Code');
check(first('.ctxInstrument').textContent.includes('本轮')&&first('.ctxInstrument').textContent.includes('50%'),'live context takes precedence');
check(tile(k.id).textContent.includes('休眠')&&tile(b.id).textContent.includes('已唤醒'),'member presence');
check(tile(r.id).title.includes('2,800 Token')&&tile(r.id).title.includes('上限未知'),'partial counters');
tap('.presenceDesktop');check($('modalContent').textContent.includes('插件未加载'),'bridge state');
doc.cageDesktop='unknown';push();
check(first('.desktopInfo').textContent.includes('状态未知'),'unknown transition in-place');
doc.cageDesktop='awake';push();check(first('.desktopInfo').textContent.includes('已唤醒'),'asleep to awake');
dismiss();
details(find(b.id));
b.usage.context=6700;push();
check($('detailUsage').textContent.includes('67%')&&tile(b.id).textContent.includes('67%'),'usage in open member sheet');
b.remoteStatus='idle';b.contextLive=false;push();
check($('detailUsage').textContent.includes('上次上下文')&&tile(b.id).textContent.includes('休眠'),'sleep and prior context');
check(first('.ctxInstrument').textContent.includes('上次')&&first('.ctxInstrument').textContent.includes('68%'),'peak history');
dismiss();tap('.barFold');check(!first('.presenceStrip'),'collapse supplementary row');
doc.metricsMode='compact';b.remoteStatus='waiting';push();tap('.barFold');doc.metricsMode='open';
check(tile(b.id).textContent.includes('等待输入'),'not falsely asleep after collapse');
doc.fsAt=Date.now();doc.fileAlert='部分文件事件缺失';doc.files=[{path:'README.md',kind:'修改',at:now}];push();
tap('.presenceFiles');check(ui.feed==='files'&&first('.fileWarning')?.textContent===doc.fileAlert,'show even with existing records');
for(const kind of ['新增','修改','删除']){
 doc.files[0].kind=kind;push();
 check(first('.entry[data-act="preview"]')?.getAttribute('aria-label')?.includes(kind+' · README.md'),'file event accessible name '+kind);
}
doc.files[0].kind='修改';
doc.fileAlert='';b.remoteStatus='idle';push();
check(!first('.fileWarning')&&first('.presenceFiles').textContent.includes('监听中'),'clear warning');
$('prompt').value='生成可验收的产物';
let request;
confirmDispatch(d=>{request=d});
tap('input[name=intent][value=edit]');
check(first('[data-act=confirmed]').disabled&&$('dispatchHint').textContent.includes('允许修改'),'no writer, no call');
tap('input[name=intent][value=deliver]');
const worker='input[data-person="'+b.id+'"]';
tap(worker);check(first('[data-act=confirmed]').disabled,'no Worker, no call');
tap(worker);tap('[data-act="confirmed"]');check(request.intent==='deliver','intent delivered');
b.write=true;push();
confirmDispatch(d=>{request=d});
tap('input[name=intent][value=edit]');tap('[data-act=confirmed]');check(request.intent==='edit','writer selected');
const step={id:'t1',member:b.id,deliverable:'完成并验证 README.md',task:'整理项目文档',status:'done',after:[],write:true};
const run={id:'live-proof',leader:k.id,mode:'auto',intent:'edit',stage:'wrap',steps:[step],participants:{[k.id]:k,[b.id]:b},
 start:now-14000,end:now,status:'done',text:'更新工作间说明',summary:'已整理项目文档。',total:3,done:3,changes:['README.md']};
doc.runs=[run];doc.transfers=[{id:'disk',kind:'disk',run:run.id,path:'README.md',phase:'done'},
  {id:'unconfirmed',kind:'edit',run:run.id,actor:b.id,path:'README.md',phase:'request'},
  {id:'other',kind:'write',run:'other',actor:k.id,path:'secret',phase:'done'}];push();
check(first('.taskEvidence').textContent.includes('文件改动待核实')&&!first('.taskEvidence').textContent.includes('工具报告'),'disk cannot prove authorship');
Object.assign(doc.transfers[1],{phase:'done',step:step.id});push();
check(first('.taskEvidence').textContent.includes(b.name)&&first('.taskEvidence').textContent.includes('工具报告改动 1 个文件'),'attributed write');
tap('#taskContext [data-act="run"]');
check($('modalContent').textContent.includes(step.deliverable)&&$('modalContent').textContent.includes('单凭磁盘记录无法判断作者'),'inspect evidence');
dismiss();run.blocker='缺少必要资料';run.intent='blocked';run.steps=[];push();
check($('taskContext').textContent.includes('受阻')&&first('.taskProblem').textContent.includes(run.blocker),'blocked never labeled delivered');
check($('prompt').value==='生成可验收的产物','draft lost on refresh');
for(const n of document.querySelectorAll('.presenceStrip,.presenceStrip button,#instruments,.bar')){
 check(n.scrollWidth<=n.clientWidth+1,'layout overflow '+n.className);
}
doc.runs=[];doc.transfers=[];
b.remoteStatus='running';b.contextLive=true;
r.usage.window=1000000;
doc.cageDesktop='asleep';ui.feed='files';ui.right='usage';ui.allUsage=true;push();
await new Promise(resolve=>setTimeout(resolve,250));
return {width:innerWidth,desktop:true,liveContext:true,files:true,permissions:true,writer:true,proof:true};

