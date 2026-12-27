// Exercise the real dispatch sheet and conversation with a local, synthetic team.
const check=(ok,why)=>{if(!ok)throw new Error(why)};
const q=sel=>document.querySelector(sel),all=sel=>[...document.querySelectorAll(sel)];
const click=sel=>{const n=q(sel);check(n?.getClientRects().length&&!n.disabled,'Cannot click '+sel);n.click()};
const fits=sel=>all(sel).forEach(n=>check(n.scrollWidth<=n.clientWidth+1,'Overflow '+sel+' '+n.className));
const doc=structuredClone(S),[boss,worker,review,liaison]=doc.bees;
const push=()=>window.receive(structuredClone(doc));
const goal='给搜索框加上键盘导航，改完请检查可访问性。';
const choose=b=>'input[data-person="'+b.id+'"]',edit='input[name=intent][value=edit]';
const ok='#overlay [data-act=confirmed]',cancel='#overlay [data-act=dismiss]';
const begin=()=>{push();$('prompt').value=goal;sendState();click('#send');click(edit)};
const bridge=window.webkit.messageHandlers.swarm,send=bridge.postMessage,out=[];
const lead={...worker,id:'group-lead',name:'搜索组长',parent:boss.id};
doc.bees.push(lead);
doc.theme=innerWidth<1000?'dark':'light';
doc.preferences.supervisorOnly=true;
worker.write=true;worker.parent=lead.id;
for(const b of doc.bees)b.autoIssue='';
bridge.postMessage=m=>out.push(m);
try{
 begin();
 const sheet=()=>$('modalContent').textContent;
 check(!q(ok).disabled&&['只读提案','逐级复核','Supervisor 终审','同一版本','按上级合批'].every(s=>sheet().includes(s)),'Missing write approval scope');
 check(sheet().includes('只读 CLI'),'Antigravity route undisclosed');
 check(q(choose(liaison)).closest('label').textContent.includes('只读 CLI'),'Desktop session still shown for protected edits');
 check(q(choose(boss)).closest('label').textContent.includes('临时执行'),'Protected lead shown in original session');
 check(q(choose(worker)).closest('label').textContent.includes('可提案'),'Permission promises a direct write');
 click(choose(review));
 check(!sheet().includes('同一版本'),'Reviewer outside selection');
 click(choose(lead));
 check(q(ok).disabled&&$('dispatchHint').textContent.includes(lead.name),'Bypassed the direct parent');
 click(choose(lead));
 check(!q(ok).disabled,'Restored path still blocked');
 fits('#modalContent,.dispatchOption,.intentChoice,.autoRoster');
 click(cancel);
 check($('prompt').value===goal&&!out.some(m=>m.action==='send'),'Cancellation submitted a request or lost the draft');
 for(const external of [{attached:true},{provider:'peer',listening:true}]){
  const restore={...liaison};Object.assign(liaison,external);begin();
  check(q(ok).disabled&&$('dispatchHint').textContent.includes(liaison.name),'External session accepted');
  click(choose(liaison));check(!q(ok).disabled,'Excluded external still blocking');
  click(choose(liaison));click('input[name=intent][value=deliver]');
  check(!q(ok).disabled&&q('.proposalBrief').hidden,'Read-only delivery unavailable');
  click(cancel);Object.assign(liaison,restore);
 }
 doc.preferences.supervisorOnly=false;push();
 click('#recipient [data-act="leaders"]');click('[data-act="lead"][data-id="'+worker.id+'"]');
 begin();
 check(q(ok).disabled&&$('dispatchHint').textContent.includes('Supervisor'),'Worker approved their own edit');
 click(cancel);
 click('#recipient [data-act="targets"]');click('#popover [data-id="full"]');
 review.attached=true;push();$('prompt').value=goal;sendState();click('#send');
 check(q(ok).disabled&&sheet().includes('外部会话'),'Writable pipeline accepted an attached session');
 click(cancel);
 review.attached=false;push();click('#send');
 check(!q(ok).disabled&&sheet().includes('只读提案')&&!sheet().includes('主会话'),'Clean pipeline still blocked or wrong session');
 click(cancel);
 click('#recipient [data-act="targets"]');click('#popover [data-id="auto"]');
 doc.preferences.supervisorOnly=true;
 begin();
 lead.attached=true;push();click(ok);
 check(!out.some(m=>m.action==='send')&&$('prompt').value===goal,'Submitted stale participants after a state refresh');
 lead.attached=false;
 const now=new Date().setHours(10,26,16,0),draft='不应显示的待审草稿',delivery='键盘导航已支持方向键、回车和 Esc。';
 const member=(b,name=b.name)=>({name,role:b.role,status:'done',provider:b.provider,assignment:draft,note:draft});
 const approval={supervisor:boss.id,parents:{[worker.id]:lead.id,[lead.id]:boss.id},status:'reviewing',revision:'fa12345678b',
  files:['src/Search.tsx','tests/键盘<导航>.ts'],checks:1,candidate:draft,
  edges:[{source:worker.id,target:lead.id,status:'approved',step:'a',reason:'键盘路径通过自测'},
   {source:lead.id,target:boss.id,status:'reviewing'},{source:boss.id,target:'folder',status:'pending'}]};
 const job={id:'approval-proof',mode:'auto',message:'goal',leader:boss.id,supervised:true,intent:'edit',
  stage:'approval',status:'running',text:goal,start:now-72000,total:6,done:4,plan:draft,summary:draft,
  participants:{[worker.id]:member(worker,'当时的执行者'),[boss.id]:member(boss)},eligible:{[lead.id]:member(lead,'当时的组长')},
  steps:[{member:worker.id,id:'a',status:'done',write:true,task:draft,note:draft}],approval};
 const msg=(id,b,to,text,stage)=>({id,from:b.id,name:b.name,to,text,stage,at:now-1000,run:job.id});
 doc.runs=[job];doc.messages=[msg('goal',{id:'user',name:'你'},'flow',goal,'goal'),
  {...msg('work',worker,'flow',draft,'work'),pending:true},msg('note',lead,boss.id,draft,'approval'),
  msg('early',worker,'user',draft,'final'),{...msg('internal',boss,'user',draft,'final'),internal:true},
  msg('final',boss,'user',delivery,'final')];
 const fold='.runFold>.foldTrigger',inspect='#taskContext [data-act=run]',chat=()=>$('inbox').textContent;
 const safe=()=>check(!$('inbox').innerHTML.includes(draft)&&!$('modalContent')?.innerHTML.includes(draft),'Disclosed a candidate');
 const trail=parent=>{
  const el=q(parent+' .approvalTrail');
  check(el&&all(parent+' .approvalEdge').length===3,'Missing real approval hops');
  check(['当时的执行者','当时的组长',boss.name,'项目','键盘路径通过自测','终审',...approval.files].every(s=>el.textContent.includes(s)),'Lost route labels or filenames');
  fits(parent+' .approvalTrail,'+parent+' .approvalEdge,'+parent+' .approvalFiles');
  safe();
 };
 Object.assign(boss,{flowId:job.id,status:'running',phase:'wrap',stream:draft,summary:draft});
 push();
 check(chat().includes(goal)&&q(fold).getAttribute('aria-expanded')==='false'&&q(fold).textContent.includes('终审中'),'Current approval stage must fit one disclosure');
 check(!chat().includes(delivery)&&!q('.approvalTrail')&&!q('.sideChat')&&!q('.taskEvidence'),'Provisional content in main chat');
 safe();click(fold);trail('#inbox');
 click(inspect);trail('#modalContent');
 check(!sheet().includes(delivery)&&!q('.runSteps')&&!q('.streaming'),'Live draft or assignment in approval details');
 dismiss();
 Object.assign(boss,{flowId:'',status:'done',phase:'',stream:'',summary:''});
 check(chat().includes('已核验 1 轮')&&chat().includes('fa12345678b'),'Missing approval revision and rounds');
 Object.assign(approval,{status:'approved',checks:2});
 Object.assign(approval.edges[1],{status:'approved',reason:'已复核同一版本'});
 Object.assign(job,{status:'done',end:now,done:6,compacted:true,retiredMessages:4});
 push();
 check(q(fold).textContent.includes('待应用')&&!chat().includes(delivery)&&!chat().includes('已应用到项目')&&!$('taskContext').textContent.includes('结果'),'Approval alone claimed publication');
 safe();
 for(const [status,label] of [['rejected','已驳回'],['blocked','受阻']]){
  const reason=status==='rejected'?'缺少边界测试':'文件已变化 <img src="not-loaded">';
  Object.assign(approval,{status,reason});
  Object.assign(approval.edges[1],{status,reason});
  push();
  check(q(fold).textContent.includes(label)&&chat().includes('未写入项目')&&chat().includes(reason)&&!chat().includes(delivery),'Misleading decision '+status);
  check(!q('.approvalTrail img')&&$('taskContext').textContent.includes(label),'Unsafe or stale decision '+status);
  check(!q('.approvalEdge:last-child').textContent.includes('待'),'A declined proposal still promises a pending write');
  click(inspect);trail('#modalContent');
  check(sheet().includes('未写入项目')&&!sheet().includes(delivery)&&!q('#modalContent img'),'Unsafe rejected details');
  dismiss();
  safe();
 }
 Object.assign(approval,{status:'published',reason:'终审通过'});
 Object.assign(approval.edges[1],{status:'approved',reason:'已复核同一版本'});
 approval.edges[2].status='published';push();
 check(q(fold).textContent.includes('已应用到项目')&&chat().includes('已应用的文件')&&chat().includes(delivery),'Missing published result');
 check(all('.exchange>.chatItem:not(.mine)').length===1&&!q('.compactNotice'),'Duplicated delivery or leaked internal archive');
 trail('#inbox');
 click(inspect);trail('#modalContent');
 check(sheet().includes('已应用到项目')&&sheet().includes(delivery)&&!q('.runSteps'),'No authorized delivery in details');
 dismiss();
 const published=structuredClone(doc);
 const pending=structuredClone(published);
 Object.assign(pending.runs[0].approval,{status:'pending',edges:[],files:[],reason:'',checks:0,revision:''});
 window.receive(pending);
 check(chat().includes('等待审批')&&!chat().includes(delivery)&&!q('.approvalEdge')&&!q('.approvalFiles'),'Inferred approvals from the org chart');
 safe();
 Object.assign(approval,{status:'approved',textOnly:true,files:[]});approval.edges.pop();
 Object.assign(job,{mode:'fixed',intent:'deliver'});push();
 check(chat().includes('终审通过')&&chat().includes(delivery)&&!chat().includes('项目')&&!q('.approvalFiles'),'Read-only approval treated as file publication');
 click(inspect);safe();
 check(sheet().includes(delivery)&&!q('#modalContent .approvalFiles')&&!q('.runSteps'),'Wrong fixed delivery');
 dismiss();
 approval.status='rejected';push();
 check(chat().includes('已驳回')&&!chat().includes(delivery)&&!chat().includes('写入'),'Rejected text shown or mislabeled as edit');
 safe();
 const batch=structuredClone(published),multi=batch.runs[0],a=multi.approval;
 const evidence='复核了焦点、键盘导航和边界条件。'.repeat(12);
 a.files.push('tests/'+'veryLongPath'.repeat(12)+'.test.tsx');
 const peers=[worker.id,...Array.from({length:15},(_,i)=>'another-'+i)];
 for(const id of peers.slice(1))multi.eligible[id]=member(worker,'LongName'.repeat(6)+id);
 a.edges=[...peers.map(source=>({source,target:review.id,step:'独立复核',reason:evidence,status:'approved'})),...a.edges];
 window.receive(batch);
 check(chat().includes('独立复核')&&chat().includes(review.name)&&all('#inbox .approvalEdge').length===19,'Independent reviewer presented as a parent, or batched edges lost');
 check(chat().split(evidence).length===2,'Repeated the same batch decision for every child');
 fits('#inbox,.approvalTrail,.approvalEdge,.approvalFiles,.approvalFiles bdi');
 click(inspect);safe();fits('#modalContent,.approvalTrail,.approvalEdge,.approvalFiles,.approvalFiles bdi');
 dismiss();
 window.receive(structuredClone(published));
}finally{bridge.postMessage=send}
return {width:innerWidth,approval:true,route:true,privacy:true,external:true,reviewers:true,publication:true};
