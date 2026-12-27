// The real dispatch sheet and historic task details with a local bridge only.
const check=(ok,why)=>{if(!ok)throw new Error(why)};
const q=sel=>document.querySelector(sel),all=sel=>[...document.querySelectorAll(sel)];
const tap=sel=>{const n=q(sel);check(n&&!n.disabled&&n.getClientRects().length,'missing '+sel);n.click()};
const doc=structuredClone(S),[boss,worker,review,liaison]=doc.bees;
const router={...worker,id:'planner',name:'Router1',role:'router',write:false,provider:'codex'};
const push=()=>receive(structuredClone(doc)),goal='核对键盘操作并分工验证。';
const who=b=>'input[data-person="'+b.id+'"]',limit=n=>'input[name=helperLimit][value="'+n+'"]';
const current=()=>Number(q('input[name=helperLimit]:checked')?.value);
const confirm='#overlay [data-act=confirmed]';
const begin=()=>{push();$('prompt').value=goal;sendState();tap('#send')};
const shown=()=>$('modalContent').textContent;
const fit=()=>{
 for(const node of all('#modalContent,.dispatchOption,.intentChoice,.routingSheet,.autoRoster,.routingRecord,.helperMember')){
  check(node.scrollWidth<=node.clientWidth+2,'overflow '+(node.id||node.className));
 }
};
const sent=[],bridge=window.webkit.messageHandlers.swarm,original=bridge.postMessage;
const submit=()=>{
 tap(confirm);
 const p=sent.pop();
 check(p?.action==='send'&&!sent.length,'unexpected delivery');
 receive({type:'submitted',token:p.token});
 return p;
};
doc.preferences.supervisorOnly=true;
doc.theme=innerWidth===1100?'dark':'light';
if(innerWidth===1100)window.__HIVEMIND_WINDOWS__=true;
if(onWindows())review.provider='codex';
for(const b of [...doc.bees,router])Object.assign(b,{autoIssue:'',attached:false,write:false});
bridge.postMessage=m=>sent.push(m);
try{
 push();
 // Create through the real canvas sheet, including changing an initially
 // writable draft to a planner with no parent, edit permission or bound chat.
 openBee();
 const role=$('role');
 check(q('#role option[value="router"]'),'missing Router choice');
 $('write').checked=true;
 role.value='router';role.dispatchEvent(new Event('change',{bubbles:true}));
 check($('beeName').value==='Router1'&&$('write').disabled&&!$('write').checked,'Router identity or scope');
 check($('parent').disabled&&!$('parent').value&&(!$('session')||$('session').disabled),'Router can bind or report to a child');
 const save=q('#overlay [data-act="save"]');save.click();
 const saved=sent.pop();
 check(saved?.action==='edit'&&saved.bee.role==='router'&&!saved.bee.write&&!saved.bee.parent&&!saved.bee.session,'invalid Router payload');
 receive({type:'saved',id:router.id});
 check(ui.target==='flow','saved Router was given a private chat');
 doc.bees.push(router);push();
 await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
 const anchor=q('[data-act="beeMenu"][data-id="planner"].nodeMenu');
 check(anchor,'Router node menu missing');
 anchor.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true}));
 check(q('#popover [data-act=edit]')&&!q('#popover [data-act=sub]')&&!q('#popover [data-act=select]'),'Router may create child or open direct chat');
 closePop(false);editor();
 check(!q('#role option[value="router"]')&&!q('#parent option[value="planner"]'),'duplicate planner or invalid parent choice');
 dismiss();doc.bees.pop();push();
 openBee({},worker.id);
 check(!q('#role option[value="router"]'),'child offered Router role');dismiss();
 begin();
 check(current()===0&&shown().includes('Supervisor 兼任 Router'),'legacy default');
 check(all('input[name=helperLimit]').map(el=>el.value).join()==='0,1,2,4,8,16','limit choices');
 tap(limit(4));fit();
 check(submit().delegate.helperLimit===4,'Supervisor cannot route');
 begin();check(current()===0,'helper choice persisted between tasks');dismiss();

 doc.bees.push(router);begin();
 check(q(who(router)).checked&&current()===2&&shown().includes('Router1 决定人员分工'),'independent Router default');
 for(const phrase of ['额外','模型','只读','核验','释放','并发','临时会话','仅主管']){
  check(shown().includes(phrase),'missing boundary '+phrase);
 }
 check(q(who(boss)).closest('label').textContent.includes('临时执行'),'protected owner');
 fit();
 tap(limit(16));tap(who(liaison));
 check(current()===16,'unrelated edit reset helper choice');
 const delegate=submit().delegate;
 check(delegate.helperLimit===16&&delegate.leader===boss.id&&delegate.members.includes(router.id)&&
  !delegate.members.includes(liaison.id)&&!delegate.temporary.includes(boss.id),'wrong delegate scope');
 begin();tap(who(router));
 check(current()===0&&shown().includes('Supervisor 兼任 Router'),'unchecked router still in use');
 check(!submit().delegate.members.includes(router.id),'router still submitted');
 begin();tap(who(worker));
 check(current()===0&&q(limit(1)).disabled&&q(who(router)).checked&&!q(confirm).disabled,'reviewer-only routing');
 tap(who(review));check(q(confirm).disabled,'Router counted as executor');dismiss();
 begin();tap(limit(0));check(submit().delegate.helperLimit===0,'explicit zero ignored');
 worker.parent=review.id;begin();tap(who(review));
 check(q(confirm).disabled&&shown().includes(review.name),'managed work bypassed parent');
 dismiss();worker.parent='';
 router.write=true;begin();
 check(q(who(router)).disabled&&!q(who(router)).checked,'invalid writable router');
 dismiss();router.write=false;

 router.autoIssue='待连接';begin();
 check(q(who(router)).disabled&&!q(who(router)).checked&&current()===0,'unavailable router');
 dismiss();router.autoIssue='';
 for(const fields of [{attached:true},{provider:'peer',listening:true}]){
  const previous={...liaison};Object.assign(liaison,fields);begin();
  if(onWindows()){
   check(q(who(liaison)).disabled&&!q(who(liaison)).checked&&current()===2,'incompatible restored desktop member');
  }else{
   check(!q(who(router)).checked&&current()===0&&q(limit(2)).disabled,'original session allowed');
   tap(who(liaison));tap(who(router));
   check(current()===2,'explicitly restoring a compatible group');
   tap(who(liaison));
   check(current()===0&&!q(who(router)).checked&&q(limit(4)).disabled,'changed external selection');
  }
  dismiss();Object.assign(liaison,previous);
 }
 begin();worker.attached=true;push();tap(confirm);
 check(!sent.length&&$('prompt').value===goal,'submitted stale managed group');
 worker.attached=false;
 const oldModel=router.model;
 begin();router.model='changed-model';push();tap(confirm);
 check(!sent.length&&$('prompt').value===goal,'changed router model without reconfirmation');
 router.model=oldModel;
 doc.preferences.supervisorOnly=false;push();
 tap('#recipient [data-act=targets]');
 check(!q('#popover [data-act=select][data-id="planner"]'),'direct message to Router');
 closePop();setDispatchMode('auto',worker.id);begin();
 check(q(who(router)).disabled&&!q(who(router)).checked&&q(limit(2)).disabled,'Worker leading protected group');
 dismiss();setDispatchMode('auto',boss.id);begin();
 check(shown().includes('仅主管')&&q(who(router)).checked,'missing per-turn supervision');dismiss();

 setDispatchMode('full');router.provider='local';begin();
 check(q('.pipelineRoster')&&!q('.pipelineRoster').textContent.includes('Router1')&&shown().includes('仅在自动派工'),'fixed roster');
 const flow=submit().flow;
 check(!flow.members.includes(router.id)&&!('helperLimit' in flow),'router in fixed payload');
 setDispatchMode('auto');router.provider='codex';doc.preferences.supervisorOnly=true;
 const now=Date.now(),participant=(b,name)=>({name,role:b.role,status:'done',provider:b.provider});
 const hidden='内部草稿不可见';
 const run={id:'routing-history',mode:'auto',leader:boss.id,supervised:true,router:router.id,helperLimit:4,
  stage:'work',status:'running',text:goal,start:now-4000,total:5,done:2,steps:[],changes:[],
  participants:{[boss.id]:participant(boss,'当时的主管'),[worker.id]:participant(worker,'原执行者')},
  eligible:{[router.id]:participant(router,'原 Router')},
  assistants:['approved','pending','blocked','rejected'].map((review,i)=>({
   id:'helper-'+i,name:'Subagent'+(i+1),owner:worker.id,step:'step',status:i===1?'running':'done',review,
   requestedBy:i===0?'router':'worker',managed:true,text:hidden,note:hidden,usage:{total:24}
  }))};
 doc.runs=[run];push();tap('#taskContext [data-act=run]');
 check(shown().includes('原 Router')&&shown().includes('原执行者')&&shown().includes('发起')&&
  ['通过','待核验','受阻','驳回'].every(t=>shown().includes(t))&&!shown().includes(hidden),'unsafe or missing history');
 fit();
 run.approval={supervisor:boss.id,status:'pending',textOnly:true,edges:[],candidate:hidden};
 run.compacted=true;push();
 check(shown().includes('Subagent1')&&!shown().includes(hidden)&&!q('.runSteps'),'protected record');
 dismiss();Object.assign(run,{status:'done',end:Date.now()});push();
 followGoal(run.id);begin();
 check(!$('shareFollow').checked&&$('followScopeHint').textContent.includes('只把'),'automatic sharing');
 tap('#shareFollow');
 check($('followScopeHint').textContent.includes('独立 Router'),'router not named in sharing disclosure');
 const follow=submit().delegate;
 check(follow.shareFollow===true&&follow.follow===run.id&&follow.members.includes(router.id),'shared scope');
 setDispatchMode('auto',boss.id);doc.runs=[];begin();fit();
 check(!sent.length,'unrequested action');
 $('toast').hidden=true;
 await Promise.all([$('overlay'),q('#overlay .modal')].flatMap(el=>el.getAnimations().map(a=>a.finished)));
}finally{bridge.postMessage=original}
return {width:innerWidth,router:true,helpers:true};
