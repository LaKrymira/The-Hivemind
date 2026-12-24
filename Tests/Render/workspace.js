// Synthetic three-person workspace, in the legacy (pre-thread) record format.
const check=(ok,msg)=>{if(!ok)throw new Error(msg)};
const q=sel=>document.querySelector(sel),all=sel=>[...document.querySelectorAll(sel)];
const click=sel=>{
 const el=q(sel);check(el&&!el.disabled&&el.getClientRects().length,'cannot click '+sel);el.click();
};
const s=structuredClone(S),[k,w,r]=s.bees;
s.root='/offline/样例工作间/Atlas项目与四模型对照_20261223';s.theme='dark';
Object.assign(k,{name:'Codex 研究主管'});
Object.assign(w,{name:'Antigravity 选题建议',parent:k.id,provider:'gravity'});
Object.assign(r,{name:'Claude 方法复核',parent:k.id,provider:'cage'});
s.bees=[k,w,r];s.providers.gravity.bound=true;s.providers.gravity.available=false;
s.providers.gravity.limits=[{name:'Gemini · 每周',percent:4,reset:0},{name:'Claude / GPT · 5 小时',percent:13,reset:0}];
window.receive(s);
const step=(a,b)=>board.links.has([a.id,b.id,'step'].join('/'));
const offline=q('.quotaInstrument.gravity');
check(offline.title.includes('账号')&&offline.title.includes('等待启动'),'account vs project');
check(board.nodes.get(w.id).el.textContent.includes('等待启动')&&$('links').textContent.includes('2 / 3'),'wrong wait state');
check($('inbox').textContent.includes('尚未发起任务'),'new folder vs sent task');
click('.quotaInstrument.gravity');
check(q('.quotaOffline')?.textContent.includes('账号额度'),'quota explanation');
click('.quotaOffline [data-act="links"]');
check(ui.dialog==='links','cannot inspect connection');
s.providers.gravity.available=true;window.receive(structuredClone(s));
check($('links').textContent.includes('3 / 3')&&!q('.quotaOffline')&&!q('.linkRow .waiting'),'stale connection');
click('#overlay [data-act="dismiss"]');click('[data-act="right"][data-id="chat"]');
check(step(k,w)&&step(k,r)&&!step(w,r),'must show reports, not a chain');
const checkGeometry=()=>{
 for(const el of all('#cast .identity b,#cast .hubName,#cast .job,.taskEntry,#taskContext,#inbox,#recipient,.quotaInstrument')){
  check(el.scrollWidth<=el.clientWidth+2,'width overflow '+el.className+' '+el.scrollWidth+' / '+el.clientWidth);
  if(el.matches('.identity b,.hubName'))check(el.scrollHeight<=el.clientHeight+1,'name clipped');
 }
 const view=$('view').getBoundingClientRect();
 const hub=q('#cast .hubName').getBoundingClientRect();
 for(const el of all('#cast .plate,#cast .hubName,#wires .step .route,.perch')){
  const rect=el.getBoundingClientRect();
  check(rect.left>=view.left-2&&rect.right<=view.right+2&&rect.top>=view.top-3&&rect.bottom<=view.bottom+2,'outside canvas '+el.getAttribute('class'));
  if(el.matches('.plate'))check(rect.right<hub.left||rect.left>hub.right||rect.bottom<hub.top||rect.top>hub.bottom,'label collision');
 }
};
checkGeometry();
const now=new Date().setHours(10,26,0,0);
const title='四模型第二轮交叉复核';
const goal='【Codex 研究主管转交｜'+title+'】\n\n'+'请核查当前对照的输入输出，明确每项验证步骤。\n'.repeat(19);
const answer='**复核意见**　已完成对照。\n\n'+'**检查项**　对照组、输入条件与版本均已核对。\n\n'.repeat(19);
const run={id:'legacy',text:goal,start:now-85000,end:now,status:'done',stage:'review',message:'m0',
 total:3,done:3,summary:answer,participants:Object.fromEntries(s.bees.map(b=>[b.id,{...b,status:'done'}])),changes:[]};
const team=[{id:'user',name:'你'},k,w,r,{id:'flow',name:'流水线'}];
s.messages=team.map((b,i)=>({id:'m'+i,from:b.id,to:i===4?'user':'flow',name:b.name,at:now-10000+i*1000,
 text:[goal,'这轮请分别核对两项。','各组的输入已对齐。',answer,answer][i],...(i?{run:run.id}:{})}));
s.runs=[run];
s.bees.forEach(b=>b.status='done');
window.receive(structuredClone(s));
check(q('#taskContext .taskName').textContent===title,'missing task title');
check(all('.topic').length===1&&all('.chatItem').length===2,'duplicate legacy messages');
check(q('.exchange>.chatItem:not(.mine) .chatHead').textContent.includes(r.name),'lost author');
check(q('.exchange>.chatItem:not(.mine) .messageMarkdown strong')?.textContent==='复核意见','markdown lost');
click('.exchange>.threadNav [data-act="follow"]');
check(!isAuto()&&conversation.follow===run.id&&!$('followUp').hidden,'follow lost original pipeline');
$('prompt').value='继续核对';sendState();click('#send');
check(q('.pipelineRoster')&&$('modalContent').textContent.includes('上次目标'),'pipeline must show follow-up and session modes');
click('#overlay [data-act="dismiss"]');
$('prompt').value='';click('#followUp [data-act="endFollow"]');setDispatchMode('auto');locateExchange(run.id,true);
const box=$('inbox');
const inView=el=>el.getBoundingClientRect().top>=box.getBoundingClientRect().top-2&&el.getBoundingClientRect().top<box.getBoundingClientRect().bottom;
check(inView(q('.exchange>.chatItem:not(.mine)')),'opening shows only tail');
click('#taskContext .taskName');check(inView(q('.exchange .mine')),'jump goal');
click('.runFold .foldTrigger');
check(all('[data-message="m3"],[data-message="m4"]').length===1&&all('.bubble').length===4,'duplicated expanded delivery');
click('#taskContext [data-act="jumpResult"]');check(inView(q('.exchange>.chatItem:not(.mine)')),'jump result');
click('[data-card="'+w.id+'"] [data-act="select"]');check(ui.selected===w.id,'select employee');
$('prompt').value='未发出的个人草稿';
click('#taskContext [data-act="jumpThread"]');check(!ui.selected&&inView(q('.exchange .mine')),'return to team');
check(drafts.get(w.id)==='未发出的个人草稿'&&!$('prompt').value,'mixed drafts');
const historical={path:'任务.md',kind:'历史变更',at:now,historical:true};
window.receive({...s,files:[historical]});
click('[data-act="feed"][data-id="files"]');
check($('rows').textContent.includes('历史变更')&&$('rows').textContent.includes('任务.md'),'historical changes missing');
click('#attach');
window.receive({...s,files:[{path:'新文件.md',at:now+1,kind:'新增'},historical]});
click('#popover [data-act="filePath"]');
check($('prompt').value==='“任务.md” ','wrong path after file event');$('prompt').value='';
click('[data-act="feed"][data-id="runs"]');check(q('.runTitle')?.textContent===title,'history used entire goal');
checkGeometry();
const auto=structuredClone(s);
auto.swarming=true;auto.busy=true;auto.runs=[{...run,mode:'auto',leader:k.id,status:'running',stage:'work',
 steps:[{id:'a',member:w.id,after:[],task:'核对输入',status:'done'},{id:'b',member:r.id,after:['a'],task:'验收',status:'running'}]}];
window.receive(auto);
check(step(k,w)&&!step(k,r)&&step(w,r),'execution dependency missing');
window.receive(structuredClone(s));
check(step(k,r)&&!step(w,r),'stale execution arrows');
click('#taskContext [data-act="jumpResult"]');
checkGeometry();
await new Promise(r=>setTimeout(r,225));
return {width:innerWidth,legacy:true,navigation:true,connection:true,labels:true,reporting:true,dependencies:true};
