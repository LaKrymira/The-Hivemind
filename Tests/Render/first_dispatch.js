// A first-time team with a working Antigravity desktop and a separate CLI login check.
// Every action stays in this WebKit instance. No client, workspace or account is used.
const check=(ok,label)=>{if(!ok)throw new Error(label)};
const q=sel=>document.querySelector(sel),view=el=>!!el?.getClientRects().length;
const click=sel=>{const el=q(sel);check(view(el)&&!el.disabled,'Missing '+sel);el.click()};
const room=structuredClone(S),[lead,worker,review,gravity]=room.bees;
const bridge=window.webkit.messageHandlers.swarm,original=bridge.postMessage,out=[];
const goal='汇总反馈，列出待复核项。',push=()=>receive(structuredClone(room));
const helpers=()=>Number(q('input[name="helperLimit"]:checked')?.value);
const members=()=>Array.from(document.querySelectorAll('[data-person]:checked'),el=>el.dataset.person);
const notice=()=>$('dispatchIsolation'),message=()=>notice()?.textContent||'';
const shortcut='#dispatchDesktopOnce',confirm='.modalFoot [data-act="confirmed"]';
const skip='#dispatchSkipOnce',canSkip=()=>view(q(skip))&&!q(skip).disabled;
const begin=()=>{push();$('prompt').value=goal;$('prompt').dispatchEvent(new Event('input'));click('#send')};
const fresh=()=>({reason:'isolated_login',available:false,at:Date.now()});
const p={mode:'auto',intent:'',teamwork:'balanced',helperLimit:8,router:true,callLimit:13};
Object.assign(room.preferences,{supervisorOnly:true,privateMode:false,dispatchDefaults:p,dispatchScope:'local',projectDispatch:null});
for(const b of room.bees)Object.assign(b,{autoIssue:'',enabled:true,attached:false,sourceDisabled:false,parent:'',write:false});
room.theme=innerWidth===1100?'dark':'light';
room.providers.gravity.readonly=fresh();
bridge.postMessage=m=>out.push(m);
try{
 begin();
 check(ui.dialog==='confirm'&&view(notice())&&view(q(shortcut)),'No desktop choice on first dispatch');
 check(['Antigravity','4 位','8','隔离','登录','无需单独','项目权限','保留对话','只读'].every(v=>message().includes(v)),
  'Missing reason, assignment or session disclosure');
 const body=$('modalContent').getBoundingClientRect(),action=q(shortcut).getBoundingClientRect();
 check(action.top>=body.top&&action.bottom<=body.bottom&&notice().scrollWidth<=notice().clientWidth+1,
  'Desktop choice below fold or clipped');
 check(q(shortcut).textContent==='本次改用桌面端'&&helpers()===8&&!out.length,'Automatic fallback');
 const roster=members().join();
 check(canSkip()&&q(skip).textContent==='本次跳过 Antigravity'&&message().includes(gravity.name)&&
   message().includes('保留隔离')&&q(skip).getBoundingClientRect().top<action.top,
   'Missing protected option, affected member or priority');
 click(skip);
 check(!out.length&&ui.dialog==='confirm'&&helpers()===8&&members().join()===[lead,worker,review].map(b=>b.id).join()&&
   $('callLimit').value==='13'&&$('rememberDispatch').disabled&&!view(q('.projectPlanHint'))&&$('prompt').value===goal&&
   !view(q(shortcut))&&!q(confirm).disabled&&q(skip).textContent==='撤销跳过'&&message().includes('3 位')&&
   message().includes(gravity.name)&&message().includes('开始派工'),'Skip sent, saved, downgraded or hid the preview');
 push();check(!out.length&&helpers()===8&&$('rememberDispatch').disabled&&canSkip()&&!q(confirm).disabled,
   'Harmless state refresh dropped the temporary review');
 click(skip);
 check(!out.length&&helpers()===8&&members().join()===roster&&view(q(shortcut))&&view(q('.projectPlanHint'))&&
  !q('input[data-person="'+gravity.id+'"]').disabled,'Undo did not restore the exact team');
 click(shortcut);
 check(!out.length&&ui.dialog==='confirm'&&helpers()===0&&members().join()===roster&&$('callLimit').value==='13'&&
  $('rememberDispatch').disabled&&$('prompt').value===goal,'Shortcut dispatched, persisted or changed the roster');
 check(!view(q('.projectPlanHint'))&&message().includes('撤销')&&message().includes('保留对话')&&message().includes('项目权限')&&
  !q(confirm).disabled,'Cannot review or undo');
 click(shortcut);
 check(helpers()===8&&!out.length&&members().join()===roster&&view(q('.projectPlanHint')),'Undo did not restore the chosen limit');
 click(shortcut);click(confirm);
 const first=out.shift();
 check(first?.action==='send'&&!out.length&&!first.projectRevision&&first.text===goal&&
  first.delegate.helperLimit===0&&first.delegate.members.join()===roster&&first.delegate.callLimit===13&&
  !S.preferences.projectDispatch&&S.preferences.dispatchDefaults.helperLimit===8,'One-time action altered saved defaults or task');
 receive({type:'submitted',token:first.token});
 begin();check(helpers()===8,'Desktop choice leaked into a new task');
 const limit=n=>'input[name="helperLimit"][value="'+n+'"]';
 const member=b=>'input[data-person="'+b.id+'"]';
 const hasAction=()=>view(q(shortcut))&&!q(shortcut).disabled;
 const roles=['Codex','主管答复','执行','Claude Code','复核','Antigravity 起草'];
 check(roles.every(name=>message().includes(name)),'Missing actual team roles above the fold');
 click(limit(4));click(member(review));check(canSkip(),'Unrelated unchecked reviewer disabled safe option');
 click(skip);click(confirm);
 const second=out.shift();
 check(second?.action==='send'&&second.delegate.helperLimit===4&&second.delegate.callLimit===13&&!second.projectRevision&&
  second.delegate.members.join()===[lead.id,worker.id].join()&&!out.length&&!S.preferences.projectDispatch&&
  !second.delegate.temporary.includes(gravity.id),'Skip added recipients or changed the budget');
 receive({type:'submitted',token:second.token});begin();
 check(helpers()===8&&members().join()===roster,'One-time skip changed the next dispatch');
 click(limit(4));click(shortcut);click(shortcut);
 check(helpers()===4,'Undo used preset rather than per-send slots');
 click(shortcut);click('input[name="intent"][value="deliver"]');
 check(helpers()===0&&q(shortcut).textContent.includes('撤销')&&$('rememberDispatch').disabled,
  'A read-only delivery choice discarded the switch or made it permanent');
 click('input[name="intent"][value="edit"]');
 check(!hasAction()&&helpers()===4&&q(confirm).disabled,'Changing to edit kept the desktop switch');
 click('input[name="intent"][value=""]');
 click(limit(0));
 check(!canSkip(),'Ordinary desktop work offered a skip');
 check(!hasAction()&&view(notice())&&message().includes('保留对话历史')&&message().includes('提示词')&&
  message().includes('项目权限')&&notice().getBoundingClientRect().bottom<=body.bottom,'Manual desktop route hid the scope');
 click(member(gravity));check(!view(notice()),'Deselected desktop member still shown');
 click(member(gravity));click(limit(8));check(hasAction(),'Re-selecting the agent lost the choice');
 click('input[name="intent"][value="edit"]');
 check(!hasAction()&&!canSkip()&&q(confirm).disabled&&message().includes('改选'),'Explicit edit can fall back');
 dismiss();
 // A saved or manually selected safety requirement cannot be downgraded.
 const restricted=(why)=>{
  begin();check(view(notice())&&!hasAction()&&message().includes('改选')&&helpers()===8,why);dismiss();
 };
 worker.write=true;restricted('Writer bypassed isolation');
 room.preferences.dispatchDefaults.intent='deliver';restricted('Readonly intent hid a writable team member');
 room.preferences.dispatchDefaults.intent='';worker.write=false;
 gravity.parent=worker.id;restricted('Intermediate parent bypassed isolation');gravity.parent='';
 gravity.parent=lead.id;restricted('Explicit parent bypassed isolation');gravity.parent='';
 const router={...worker,id:'test-planner',name:'Router1',role:'router'};
 room.bees.push(router);restricted('Independent Router bypassed isolation');room.bees.pop();
 gravity.model='model-not-on-desktop';restricted('Unknown desktop model accepted');gravity.model='';
 // Only optional, unrelated leaves can be removed. Never remove only part of
 // an affected source or recruit an unchecked replacement to rescue the task.
 const rejectSkip=why=>{begin();check(!canSkip()&&!out.length,why);dismiss()};
 for(const values of [{role:'review'},{role:'router'},{write:true},{write:null},{parent:lead.id},{parent:worker.id},
   {attached:true},{model:'no-such-model'}]){
  const before={...gravity};Object.assign(gravity,values);rejectSkip('Dropped required member '+JSON.stringify(values));
  Object.assign(gravity,before);
 }
 lead.provider='gravity';rejectSkip('Dropped the task owner');lead.provider='codex';
 worker.parent=gravity.id;rejectSkip('Dropped a selected parent');worker.parent='';
 review.parent=gravity.id;review.enabled=false;rejectSkip('Removed a parent with an inactive child');
 review.parent='';review.enabled=true;
 review.provider='gravity';rejectSkip('Removed part of a mixed-role source');review.provider='cage';
 worker.parent=review.id;review.enabled=false;rejectSkip('Missing approver');review.enabled=true;
 review.parent=worker.id;rejectSkip('Cyclic approval chain');worker.parent=review.parent='';
 worker.provider='gravity';rejectSkip('No other Worker available');worker.provider='codex';
 gravity.role='worker';begin();click(member(worker));
 check(!canSkip()&&helpers()===8&&!out.length,'Recruited an unchecked Worker');
 click(member(worker));check(canSkip(),'A second read-only Worker could not be skipped');dismiss();
 gravity.role='liaison';
 worker.provider='cage';room.providers.cage.codeStatus='conflict';
 rejectSkip('Unverified replacement account');delete room.providers.cage.codeStatus;
 begin();check(canSkip(),'Available Cage Worker not considered');dismiss();worker.provider='codex';
 room.providers.codex.loading=true;rejectSkip('Pending worker connection');room.providers.codex.loading=false;
 worker.model='unknown';rejectSkip('Unverified Worker model');worker.model='';
 room.providers.gravity.refreshing=true;rejectSkip('Stale diagnostic reused while checking');room.providers.gravity.refreshing=false;
 room.preferences.dispatchDefaults.teamwork='shared';gravity.role='worker';review.enabled=false;
 rejectSkip('Skip left only one shared contributor');
 review.enabled=true;gravity.role='liaison';room.preferences.dispatchDefaults.teamwork='balanced';
 // A protected edit, complete approval chain and independent planner survive
 // intact, including when assistants were already turned off for this turn.
 worker.write=true;worker.parent=review.id;room.bees.push(router);
 begin();click('input[name="intent"][value="edit"]');click('input[name="teamwork"][value="shared"]');
 click(limit(0));check(canSkip()&&!hasAction(),'Could not keep the isolated writing workflow');
 const expected=members().filter(id=>id!==gravity.id).sort().join();
 click(skip);check(!q(confirm).disabled&&$('callLimit').disabled&&q(member(review)).disabled&&q(limit(8)).disabled&&
   $('rememberDispatch').disabled&&q(member(router)).checked&&!out.length,'Unlocked a protected review');
 click(confirm);const routed=out.shift();
 check(routed?.action==='send'&&!routed.projectRevision&&routed.delegate.members.sort().join()===expected&&
   routed.delegate.teamwork==='shared'&&routed.delegate.intent==='edit'&&routed.delegate.helperLimit===0&&
   routed.delegate.callLimit===13&&routed.delegate.leader===lead.id,'Lost router, writer, review chain or dispatch choices');
 receive({type:'submitted',token:routed.token});room.bees.pop();worker.write=false;worker.parent='';
 begin();click(skip);room.providers.gravity.readonly={available:true,at:Date.now()};push();
 check(q(confirm).disabled&&$('rememberDispatch').disabled&&!out.length&&canSkip(),'Renewed check left an old choice active');
 click(skip);check(!view(notice())&&members().join()===roster&&!out.length,'Cannot undo after isolation recovers');dismiss();
 room.providers.gravity.readonly=fresh();begin();click(skip);gravity.role='review';push();
 check(q(confirm).disabled&&!canSkip()&&$('rememberDispatch').disabled&&!out.length,'Changed review role allowed stale undo');
 dismiss();gravity.role='liaison';
 begin();click(skip);S.providers.gravity.readonly.at-=61000;q(confirm).click();
 check(!out.length&&$('prompt').value===goal,'Expired evidence sent a stale preview');dismiss();
 begin();click(skip);S.bees.find(b=>b.id===worker.id).parent=gravity.id;q(confirm).click();
 check(!out.length&&$('prompt').value===goal,'An approval dependency appeared before send');dismiss();
 begin();click(skip);$('callLimit').value='20';q(confirm).click();
 check(!out.length&&$('prompt').value===goal,'Budget replacement raced the preview');dismiss();
 begin();click(skip);dismiss();check(!out.length,'Cancel sent or persisted the choice');
 $('prompt').value='';$('prompt').dispatchEvent(new Event('input'));send(true);
 check(!canSkip()&&q(confirm).hidden&&!out.length,'An empty settings sheet offered a one-time action');dismiss();
 room.preferences.privateMode=true;begin();
 check(!view(notice())&&!q(member(gravity)).checked&&!hasAction()&&!canSkip(),'Private mode admitted an external desktop');
 dismiss();room.preferences.privateMode=false;
 const prior={id:'old',mode:'auto',leader:lead.id,status:'done',protected:true,text:'隔离任务',start:1,end:2,
  participants:{[lead.id]:{...lead}},steps:[],changes:[],done:0,total:0,summary:''};
 room.runs=[prior];push();followGoal(prior.id);restricted('Protected follow-up was downgraded');
 room.runs=[];push();
 // Do not use a stale connection failure as a gate. A user can still request the normal preflight.
 for(const diagnostic of [null,{...fresh(),at:Date.now()-61000},{...fresh(),at:Date.now()+60000},
    {available:false,reason:'isolated_login'},{...fresh(),reason:'unknown_login'}]){
  room.providers.gravity.readonly=diagnostic;begin();
  check(!hasAction()&&!canSkip()&&!q(confirm).disabled&&!message().includes('无法沿用')&&message().includes('检查'),
    'Unknown or stale status reported as a definite login failure');
  dismiss();
 }
 room.providers.gravity.readonly={available:true,at:Date.now()};begin();
 check(!view(notice())&&!q(confirm).disabled,'Successful check obscured the normal workflow');dismiss();
 room.providers.gravity.readonly=fresh();window.__HIVEMIND_WINDOWS__=true;
 begin();check(!view(notice())&&!hasAction()&&!canSkip(),'Desktop switch on Windows');dismiss();window.__HIVEMIND_WINDOWS__=false;
 // A previous failure may open this review before its latest state reaches the browser.
 room.providers.gravity.readonly=null;push();send(true);
 check(!hasAction()&&helpers()===8,'Manual review offered a downgrade without evidence');
 room.providers.gravity.readonly=fresh();push();
 check(hasAction()&&helpers()===8,'Latest isolated login check was ignored');
 check(canSkip(),'Fresh preflight failure did not offer the protected route');
 S.providers.gravity.readonly.at-=61000;click(skip);
 check(!canSkip()&&members().join()===roster&&!out.length,'Expired shortcut removed a member');
 push();check(canSkip(),'New failure was ignored');
 S.providers.gravity.readonly.at-=61000;click(shortcut);
 check(!hasAction()&&helpers()===8&&!out.length,'Expired diagnostic triggered a switch');
 push();check(hasAction(),'Latest state did not re-enable the review');
 q(shortcut).focus({preventScroll:true});push();
 check(document.activeElement===q(shortcut),'Unrelated state update lost keyboard focus');
 click(shortcut);worker.write=true;push();q(confirm).click();
 check(!out.length&&$('prompt').value===goal,'Permission change raced desktop consent');
 dismiss();worker.write=false;
 room.preferences.projectDispatch={valid:true,revision:'offline',leader:lead.id,members:room.bees.map(b=>b.id),defaults:p};
 begin();const direct=out.shift();check(!ui.dialog&&direct?.projectRevision==='offline'&&direct.delegate.helperLimit===8,
  'A known project preset must still dispatch exactly as reviewed');
 receive({type:'notice',request:'send',token:direct.token,error:true,text:'模拟未送达'});
 send(true);check(hasAction()&&!out.length&&$('prompt').value===goal,'Retry did not open a one-time review');
 click(skip);check(!out.length&&$('rememberDispatch').disabled&&!view(q(shortcut)),'Retry changed saved recipients');
 click(confirm);const scoped=out.shift();
 check(scoped?.action==='send'&&!scoped.projectRevision&&scoped.delegate.helperLimit===8&&
  !scoped.delegate.members.includes(gravity.id)&&room.preferences.projectDispatch.members.includes(gravity.id)&&!out.length,
  'A one-time retry modified the direct-send revision');
 receive({type:'notice',request:'send',token:scoped.token,error:true,text:'模拟未送达'});
 send(true);check(canSkip()&&members().join()===roster,'One-time adjustment persisted on retry');
 $('toast').hidden=true;
 await Promise.all(q('.modal').getAnimations().map(a=>a.finished));
}finally{bridge.postMessage=original}
return {firstDispatch:true,width:innerWidth};
