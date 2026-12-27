// Offline WebKit. Intercept the public bridge before requesting a dispatch.
const check=(ok,why)=>{if(!ok)throw new Error(why)};
const q=sel=>document.querySelector(sel),all=sel=>[...document.querySelectorAll(sel)];
const click=sel=>{const el=q(sel);check(el&&!el.disabled&&el.getClientRects().length,'Missing '+sel);el.click()};
const fits=sel=>all(sel).forEach(n=>check(n.scrollWidth<=n.clientWidth+1,'Overflow '+sel+' '+n.className));
const doc=structuredClone(S),[boss,worker]=doc.bees;
const push=()=>window.receive(structuredClone(doc));
const bridge=window.webkit.messageHandlers.swarm,send=bridge.postMessage,out=[];
const goal='复核筛选结果，交付一份测试记录。';
const ok='#overlay [data-act=confirmed]',cancel='#overlay [data-act=dismiss]';
const begin=()=>{push();$('prompt').value=goal;sendState();click('#send')};
const setLimit=s=>{const input=$('callLimit');input.value=String(s);input.dispatchEvent(new Event('input',{bubbles:true}))};
const confirmSend=()=>{
 click(ok);
 const p=out.pop();
 check(p?.action==='send'&&!out.length,'Unexpected bridge delivery');
 receive({type:'submitted',token:p.token});
 return p.delegate;
};
doc.theme=innerWidth===780?'dark':'light';
doc.preferences.supervisorOnly=true;
for(const b of doc.bees)b.autoIssue='';
bridge.postMessage=p=>out.push(p);
try{
 begin();
 check(q('.routingSheet input[name=callLimit]')?.value==='0','Missing default call limit');
 check(['128','规划','执行','助手','核验','审批','汇总','API','超限'].every(s=>q('.routingSheet').textContent.includes(s)),'Missing accounting boundaries');
 check((confirmSend().callLimit??0)===0,'Unexpected nonzero default');
 begin();click('input[name=helperLimit][value="4"]');
 for(const invalid of ['','-1','1.5','129','1e2']){
  setLimit(invalid);
  check(q(ok).disabled&&$('callLimit').getAttribute('aria-invalid')==='true','Accepted invalid limit '+invalid);
 }
 setLimit(7);push();
 check(!q(ok).disabled&&$('callLimit').value==='7'&&q('input[name=helperLimit]:checked').value==='4','Overwrote a budget while editing');
 click('input[name=helperLimit][value="16"]');
 fits('#modalContent,.routingSheet,.dispatchLimit,.autoRoster');
 const d=confirmSend();
 check(d.helperLimit===16&&d.callLimit===7,'Coupled helper slots to call cap');
 begin();check($('callLimit').value==='0','Prior limit carried into next task');
 setLimit(128);check(confirmSend().callLimit===128,'Maximum limit rejected');
 begin();setLimit(1);check(confirmSend().callLimit===1,'Planner-only limit rejected');
 begin();setLimit(12);click(cancel);
 check(!out.length&&$('prompt').value===goal,'Lost the unsent draft');
 const inspect='#taskContext [data-act=run]',fold='#inbox .runFold>.foldTrigger';
 const detail=()=>$('modalContent').textContent;
 const job={id:'call-budget',mode:'auto',leader:boss.id,supervised:true,protected:true,stage:'plan',status:'running',
  text:goal,start:Date.now()-65000,total:1,done:0,participants:{[boss.id]:{...boss,status:'running'}},steps:[],
  budget:{limit:7,required:1,used:1,remaining:6},work:{elapsedMs:65000,activeMs:30000,memberMs:47000}};
 doc.swarming=doc.busy=true;doc.runs=[job];push();
 check(!q('#inbox .dispatchRecord'),'Budget took over main conversation');
 click(fold);
 const records=()=>q('#inbox .dispatchRecord')?.textContent||'';
 check(records().includes('1 / 7 轮')&&records().includes('剩余 6 轮')&&!records().includes('30 秒'),'Missing live budget or premature time report');
 click(inspect);
 check(detail().includes('1 / 7 轮')&&!detail().includes('成员累计'),'Missing live detail or premature totals');
 job.budget.required=9;push();
 check(detail().includes('计划需预留 9 轮')&&detail().includes('超限'),'Plan overrun hidden');
 Object.assign(job,{status:'error',end:Date.now(),done:1,summary:'调用超限，未派工。'});
 doc.swarming=doc.busy=false;push();
 check(['1 分 5 秒','30 秒','47 秒','重叠','主管','助手','审批'].every(s=>q('#modalContent .dispatchRecord')?.textContent.includes(s)),'Confusing wall time and person time');
 fits('#modalContent,.dispatchRecord,.dispatchRecord>div');
 dismiss();
 const archived=structuredClone(doc);
 delete archived.runs[0].budget;delete archived.runs[0].work;
 window.receive(archived);click(inspect);
 check(!q('.dispatchRecord'),'Invented legacy totals');dismiss();
 const a=job.approval={supervisor:boss.id,parents:{[worker.id]:boss.id},status:'reviewing',revision:'identical-prefix-v1',
  files:['ui/search.tsx'],edges:[{source:worker.id,target:boss.id,status:'reviewing'}]};
 doc.swarming=doc.busy=true;
 Object.assign(job,{status:'running',stage:'work',end:0});
 Object.assign(job.budget,{used:4,required:5,remaining:3});
 const back='#inbox [data-act=returnBatch]',fromDetail='#modalContent [data-act=returnBatch]';
 push();
 check(q(back)?.textContent.includes('退回本批')&&q(fold).getAttribute('aria-expanded')==='false','Return inaccessible during work');
 fits('#inbox,.approvalFold,.approvalFold>.foldTrigger');
 click(fold);
 check(records().includes('4 / 7 轮'),'Missing budget in approval');
 click(back);
 check(ui.dialog==='confirm'&&detail().includes(a.revision)&&!out.length,'No confirmation or revision');
 click(cancel);check(!out.length,'Cancellation returned the batch');
 click(inspect);check(q(fromDetail)&&detail().includes('剩余 3 轮'),'Missing detail action');
 click(fromDetail);
 a.revision='identical-prefix-v2';push();click(ok);
 check(!out.length,'Stale confirmation returned a newer revision');
 const changed=structuredClone(job);changed.id='newer';
 click(back);doc.runs.unshift(changed);push();click(ok);
 check(!out.length&&all(back).length===1&&q(back).dataset.id===changed.id,'Older job authorized return');
 doc.runs.shift();push();
 click(back);doc.stopping=true;push();click(ok);
 check(!out.length&&!q(back),'Returned while stopping');
 doc.stopping=false;doc.swarming=false;push();check(!q(back),'Inactive job actionable');
 doc.swarming=true;job.protected=false;push();check(!q(back),'Unprotected job actionable');
 job.protected=true;job.dispatchBlocked=true;push();check(!q(back),'Invalidated dispatch actionable');
 job.dispatchBlocked=false;a.revision='';push();check(!q(back),'Missing revision actionable');
 a.revision='identical-prefix-v3';
 for(const status of ['approved','rejected','blocked','published']){
  a.status=status;push();check(!q(back),'Returnable '+status);
 }
 a.status='pending';job.status='done';push();check(!q(back),'Closed run actionable');
 job.status='paused';push();click(back);click(ok);
 const request=out.pop();
 check(!out.length&&request?.action==='returnBatch'&&request.run===job.id&&request.revision===a.revision,'Wrong return payload');
 check($('prompt').value===goal,'Lost draft while returning the batch');
}finally{bridge.postMessage=send}
return {width:innerWidth,limit:true,timing:true,revision:true,returnBatch:true};
