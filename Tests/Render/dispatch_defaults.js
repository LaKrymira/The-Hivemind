// Real WebKit controls, offline team and intercepted requests only.
const check=(ok,why)=>{if(!ok)throw new Error(why)};
const q=sel=>document.querySelector(sel),tap=sel=>{
 const el=q(sel);check(el&&!el.disabled&&el.getClientRects().length,'Unavailable '+sel);el.click();
};
const field=(id,value)=>{
 const el=$(id);check(el,'Missing '+id);el.value=String(value);
 for(const type of ['input','change'])el.dispatchEvent(new Event(type,{bubbles:true}));
};
const fits=sel=>document.querySelectorAll(sel).forEach(el=>
 check(el.scrollWidth<=el.clientWidth+2,'Overflow '+(el.id||el.className)));
const doc=structuredClone(S),bridge=window.webkit.messageHandlers.swarm,original=bridge.postMessage,out=[];
const push=()=>receive(structuredClone(doc)),save='[data-pref-act="save"]';
const next=action=>{
 const msg=out.shift();check(msg?.action===action&&!out.length,'Expected only '+action);return msg;
};
const saved=packet=>{
 doc.preferences={...doc.preferences,...packet.preferences};
 receive({type:'preferencesResult',operation:'save',ok:true,preferences:structuredClone(doc.preferences)});
};
doc.preferences.supervisorOnly=true;
doc.theme=innerWidth===1100?'dark':'light';
if(innerWidth===1100){
 window.__HIVEMIND_WINDOWS__=true;
 doc.preferences.sources=['codex','gravity'];
 for(const b of doc.bees)if(b.provider==='cage')b.provider='codex';
}
delete doc.preferences.dispatchDefaults; // Existing installations lack this field.
// Exercise the pre-project bridge once and the current scoped bridge on both platforms.
if(innerWidth===780)delete doc.preferences.dispatchScope;
const scoped=!!doc.preferences.dispatchScope;
bridge.postMessage=m=>out.push(m);
try{
 push();tap('#preferences');
 check($('prefDispatchMode')?.value==='auto','Missing automatic default in existing settings');
 field('prefDispatchMode','full');field('prefTeamwork','shared');field('prefIntent','deliver');
 field('prefRouter','false');field('prefHelperLimit',4);field('prefCallLimit',129);tap(save);
 check(!out.length&&$('prefCallLimit').getAttribute('aria-invalid')==='true','Invalid cap saved');
 field('prefCallLimit',7);tap('#prefTab-local');push();tap('#prefTab-general');
 check($('prefHelperLimit').value==='4'&&$('prefCallLimit').value==='7','Preference edits lost on refresh');
 fits('#prefDispatchDefaults,.prefDispatchGrid,#modalContent,.modalFoot');
 tap(save);
 const request=next('savePreferences'),preset=request.preferences.dispatchDefaults;
 check(preset.mode==='full'&&preset.teamwork==='shared'&&preset.intent==='deliver'&&preset.router===false&&
  preset.helperLimit===4&&preset.callLimit===7,'Incomplete dispatch preferences');
 saved(request);
 check(!isAuto()&&$('recipient').textContent.includes('整条流水线'),'Default mode not applied after save');
 tap('#preferences');tap('[data-pref-act="reset-dispatch"]');
 check($('prefDispatchMode').value==='auto'&&$('prefHelperLimit').value===''&&$('prefCallLimit').value==='0'&&
  $('prefRouter').value==='true'&&$('prefTeamwork').value==='balanced'&&!$('prefIntent').value,'Reset incomplete');
 dismiss();check(!out.length&&!isAuto(),'Cancel persisted the reset');
 // One-time choices and capability changes leave the stored preset intact.
 const [boss,worker,review]=doc.bees;
 const router={...worker,id:'router-test',role:'router',name:'独立分工',write:false,provider:'codex'};
 doc.bees.push(router);
 for (const b of doc.bees)Object.assign(b,{write:false,autoIssue:'',attached:false});
 const type=()=>field('prompt','保留这份草稿'),confirm='.modalFoot [data-act="confirmed"]';
 const choose=mode=>{tap('#recipient [data-act="targets"]');tap('#popover [data-act="dispatchMode"][data-id="'+mode+'"]')};
 const chosen=name=>q('input[name="'+name+'"]:checked')?.value;
 push();type();choose('auto');push();tap('#send');
 check(chosen('intent')==='deliver'&&chosen('teamwork')==='shared'&&chosen('helperLimit')==='4'&&
  $('callLimit').value==='7'&&!$('dispatchRouter').checked,'Automatic settings reset at confirm');
 tap('#dispatchRouter');check(chosen('helperLimit')==='4','Router changed explicit helper cap');
 tap('input[name="helperLimit"][value="0"]');field('callLimit',5);push();
 check(chosen('helperLimit')==='0'&&$('callLimit').value==='5'&&$('dispatchRouter').checked,'Refresh replaced one-time choices');
 tap(confirm);const sent=next('send');
 check(sent.delegate.callLimit===5&&sent.delegate.helperLimit===0&&sent.delegate.members.includes(router.id),'Sent defaults instead of one-time overrides');
 receive({type:'notice',request:'send',token:sent.token,error:true,text:'模拟拒绝'});
 check(isAuto()&&$('prompt').value==='保留这份草稿','Failed send reset one-time mode');
 tap('#send');
 check(chosen('helperLimit')==='4'&&$('callLimit').value==='7'&&!$('dispatchRouter').checked,'Unsaved overrides leaked');
 tap('[data-person="'+review.id+'"]');
 check(q(confirm).disabled,'Insufficient team size enabled confirmation');
 taskActions.confirmed();check(!out.length&&$('prompt').value==='保留这份草稿','Shared mode sent a one-person task');
 review.enabled=false;push();tap('#send');
 check(chosen('teamwork')==='balanced'&&$('modalContent').textContent.includes('本轮按需分工'),'Silent incompatible teamwork');
 dismiss();review.enabled=true;
 doc.preferences.dispatchDefaults={...preset,intent:'edit'};
 push();tap('#send');
 check(chosen('intent')==='edit'&&q(confirm).disabled&&$('dispatchHint').textContent.includes('允许修改'),'Default edit bypassed permissions');
 dismiss();doc.preferences.dispatchDefaults=preset;push();
 // Saving from the confirmation must neither send nor grant future consent.
 const remember='#rememberDispatch',who=b=>'[data-person="'+b.id+'"]';
 const reply=(req,ok=true)=>{
  if(ok&&scoped){
   check(req.projectDefault&&req.dispatchScope===doc.preferences.dispatchScope&&req.members?.length&&
     !req.shareFollow&&!req.follow&&!req.text,'Invalid project preset payload');
   doc.preferences.projectDispatch={valid:true,leader:req.leader,members:req.members,defaults:req.dispatchDefaults,
    revision:'offline-'+req.token};
  }else if(ok)doc.preferences.dispatchDefaults=req.dispatchDefaults;
  receive({type:'preferencesResult',operation:'dispatch',ok,token:req.token,
   preferences:ok?structuredClone(doc.preferences):undefined,detail:ok?'已记为默认':'模拟写入失败'});
 };
 doc.runs=[{id:'old',mode:'auto',leader:boss.id,status:'done',text:'旧任务',start:1,end:2,
  participants:{},steps:[],changes:[],done:0,total:0,summary:''}];
 push();followGoal('old');tap('#send');tap('#shareFollow');tap('#dispatchRouter');tap(who(review));
 tap('input[name="teamwork"][value="balanced"]');tap('input[name="helperLimit"][value="8"]');
 field('callLimit',-1);check(q(remember)?.disabled&&q(confirm).disabled,'Invalid limit can be saved');
 field('callLimit',9);tap(remember);
 const failed=next('savePreferences');
 check(Object.keys(failed.dispatchDefaults).length===6&&!failed.preferences&&!failed.dispatchDefaults.shareFollow&&
  !failed.dispatchDefaults.members&&failed.dispatchDefaults.mode==='auto'&&failed.dispatchDefaults.router===true&&
  failed.dispatchDefaults.helperLimit===8&&failed.dispatchDefaults.callLimit===9,'Remembered private or incomplete options');
 reply(failed,false);
 check(ui.dialog==='confirm'&&$('shareFollow').checked&&$('callLimit').value==='9'&&!q(remember).disabled,'Save failure lost the draft');
 tap(remember);const retry=next('savePreferences');reply(retry);
 check(q(remember).disabled&&ui.dialog==='confirm'&&!q(who(review)).checked&&$('shareFollow').checked&&
  $('prompt').value==='保留这份草稿'&&!out.length,'Remember sent a message or reset selection');
 dismiss();push();tap('#send');
 check(!$('shareFollow').checked&&q(who(review)).checked===!scoped&&chosen('helperLimit')==='8'&&
  $('callLimit').value==='9'&&$('dispatchRouter').checked,'Remembered per-send disclosure or lost saved choices');
 dismiss();choose('full');tap('#send');tap(remember);
 check($('modalContent').textContent.includes('9 轮')&&$('modalContent').textContent.includes('仅用于自动派工'),
  'Pipeline silently ignored saved automatic call limit');
 const pipeline=next('savePreferences');reply(pipeline);
 check(pipeline.dispatchDefaults.mode==='full'&&pipeline.dispatchDefaults.callLimit===9&&
  pipeline.dispatchDefaults.helperLimit===8,'Saving pipeline erased automatic choices');
 fits('#modalContent,.modalFoot');tap(confirm);
 const fixed=next('send');check(fixed.flow&&!fixed.flow.members.includes(router.id)&&
  !('helperLimit' in fixed.flow)&&!('callLimit' in fixed.flow),'Automatic budget or Router entered pipeline');
 receive({type:'submitted',token:fixed.token});
 // Image consent follows the actual planner, including a per-send Router change.
 const addPicture=async()=>{
  const canvas=document.createElement('canvas');canvas.width=4;canvas.height=4;
  const data=new DataTransfer(),png=await new Promise(resolve=>canvas.toBlob(resolve));
  data.items.add(new File([png],'offline.png',{type:'image/png'}));
  $('imageFiles').files=data.files;$('imageFiles').dispatchEvent(new Event('change',{bubbles:true}));
  for(let i=0;i<200&&imageInput.busy();i++)await new Promise(resolve=>setTimeout(resolve,10));
  check(imageInput.has()&&!imageInput.busy(),'Offline example image unavailable');
 };
 // Changing the Router's provider must invalidate the confirmed project scope.
 if(scoped)doc.preferences.projectDispatch.valid=false;
 doc.runs=[];router.provider='gravity';push();choose('auto');await addPicture();tap('#send');
 const imageScope=()=>$('dispatchImageScope')?.textContent||'';
 check(q('.confirmGoal')?.textContent==='请分析所附图片并说明主要内容。','Image-only goal not disclosed');
 check($('dispatchRouter').checked&&q(confirm).disabled&&imageScope().includes(router.name),'Unsupported image planner silently bypassed');
 tap('#dispatchRouter');
 check(!q(confirm).disabled&&imageScope().includes(boss.name)&&imageScope().includes('文字说明'),'Image recipient after Router change');
 tap('#dispatchRouter');taskActions.confirmed();
 check(!out.length&&imageInput.has(),'Unsupported image planner submitted');
 imageInput.clear();choose('full');await addPicture();tap('#send');
 check(!q(confirm).disabled&&imageScope().includes(boss.name)&&!imageScope().includes(router.name)&&
  q('.confirmGoal')?.textContent==='请分析所附图片并说明主要内容。','Pipeline named wrong image recipient or goal');
 dismiss();imageInput.clear();boss.provider='gravity';push();type();await addPicture();tap('#send');
 check(q(confirm)?.disabled&&imageScope().includes(boss.name),'Pipeline accepted an incompatible image planner');
 taskActions.confirmed();check(!out.length&&imageInput.has(),'Pipeline forwarded image silently');
 // Successful delivery resets the mode only after the corresponding draft clears.
 imageInput.clear();boss.provider='codex';push();
 choose('auto');type();tap('#send');tap(confirm);
 const once=next('send');receive({type:'submitted',token:once.token});
 check(!$('prompt').value&&!isAuto(),'Accepted one-time mode became permanent');
 choose('auto');type();tap('#send');tap(confirm);
 const editing=next('send');field('prompt','回执前写入的新草稿');receive({type:'submitted',token:editing.token});
 check(isAuto()&&$('prompt').value==='回执前写入的新草稿','Late receipt reset the current draft');
 const first=doc.root;
 const roomPreset=doc.preferences.projectDispatch;
 doc.root='/offline/second';doc.preferences.projectDispatch=null;push();
 check(!isAuto()&&!$('prompt').value,'New room ignored stored default');
 doc.root=first;doc.preferences.projectDispatch=roomPreset;push();
 check(isAuto()&&$('prompt').value==='回执前写入的新草稿','Stored default replaced the restored draft mode');
 tap('#preferences');tap('[data-pref-act="reset-dispatch"]');tap(save);
 saved(next('savePreferences'));
 check($('prompt').value==='回执前写入的新草稿','Default reset erased draft');
 doc.root='/offline/third';doc.preferences.projectDispatch=null;push();
 check(isAuto()&&!$('prompt').value,'Reset default ignored on new room');
 selectMember(boss.id);field('prompt','主管问答草稿');tap('#preferences');field('prefDispatchMode','full');
 tap(save);saved(next('savePreferences'));
 check(ui.target===boss.id&&$('prompt').value==='主管问答草稿','Saving default changed the direct recipient');
 selectMember();check(!isAuto()&&!$('prompt').value,'Main conversation ignored a default set during direct chat');
 selectMember(boss.id);check($('prompt').value==='主管问答草稿','Default changed a private draft');
 selectMember();field('prompt','已有流水线草稿');selectMember(boss.id);
 tap('#preferences');field('prefDispatchMode','auto');tap(save);saved(next('savePreferences'));selectMember();
 check(!isAuto()&&$('prompt').value==='已有流水线草稿','Default changed a parked main draft');
 tap('#preferences');$('toast').hidden=true;
 await Promise.all(q('.modal').getAnimations().map(a=>a.finished));
}finally{bridge.postMessage=original}
return {dispatchDefaults:true,width:innerWidth};
