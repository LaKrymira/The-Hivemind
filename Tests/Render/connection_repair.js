// Synthetic state, image and native receipts. No client is contacted.
const check=(ok,msg)=>{if(!ok)throw Error(msg)};
const q=s=>document.querySelector(s);
const click=s=>{
 const b=q(s);check(b&&!b.disabled&&b.getClientRects().length,'inaccessible '+s);
 b.click();
};
const bridge=window.webkit.messageHandlers.swarm,original=bridge.postMessage,out=[];
const room=structuredClone(S),box=$('prompt'),draft='只保留在本机的草稿';
const repair='#overlay [data-act="repairLinks"]',retry='.modalFoot [data-act="testLinks"]';
const adjust='[data-test-review]';
const tab=p=>'[data-source-test="'+p+'"]',panel=()=>$('testResult').textContent;
const blocked=()=>q(retry).disabled&&q(repair).disabled;
const request=(fix=true)=>{
 const m=out.shift();
 check(m?.action==='testConnections'&&m.token&&m.root===S.root&&!out.length&&
  Object.keys(m).sort().join()===(fix?'action,repair,root,token':'action,root,token')&&
  (fix?m.repair===true:!m.repair),'wrong probe, duplicate action or private data sent');
 return m;
};
const finish=(m,reports,done=true)=>receive({...m,type:'connectionResult',at:Date.now(),reports,done});
const cage={provider:'cage',status:'fail',selected:true,detail:'项目挂载待核实。',
 repair:{status:'manual',detail:'需确认项目目录访问权限。'},
 checks:[{label:'Claude Code',status:'ok',detail:'Debian 中已登录。'},
  {label:'项目挂载',status:'unknown',detail:'目录访问待确认。'}],
 steps:['核对系统提示，只允许与此项目一致的目录。']};
const gravity={provider:'gravity',status:'ok',selected:true,detail:'受控派工可用。',
 repair:{status:'fixed',detail:'已恢复受控派工连接。'},
 checks:[{label:'只读 CLI',status:'ok',detail:'账号已登录。'}]};
const codex={provider:'codex',status:'ok',selected:true,repair:{status:'ok',detail:'连接正常。'}};
const all=[codex,gravity,cage];
const addImage=async()=>{
 const c=document.createElement('canvas');c.width=12;c.height=12;c.getContext('2d').fillRect(1,1,5,5);
 const transfer=new DataTransfer();
 transfer.items.add(new File([await new Promise(r=>c.toBlob(r))],'private.png',{type:'image/png'}));
 $('imageFiles').files=transfer.files;$('imageFiles').dispatchEvent(new Event('change'));
 for(let i=0;i<200&&imageInput.busy();i++)await new Promise(r=>setTimeout(r,10));
 check(imageInput.has()&&!imageInput.busy(),'synthetic image unavailable');
 return imageInput.payload()[0].data;
};
bridge.postMessage=m=>out.push(m);
try{
 room.theme=innerWidth>1200?'dark':'light';
 room.preferences.dispatchDefaults.helperLimit=2;
 Object.assign(room.providers.cage,{desktopAccount:'ready',codeLogin:'signed_in',available:false,
  shared:true,mounted:false,mountPending:true,desktopProject:{state:'ready',project:'离线测试'},
  bridge:'loaded',desktopLink:'off'});
 room.cageDesktop='awake';
 receive(structuredClone(room));
 box.value=draft;box.dispatchEvent(new Event('input'));
 let image=await addImage();
 const intact=()=>box.value===draft&&imageInput.payload()[0]?.data===image&&!out.length;

 // The first check, and every "retest", must remain read-only.
 click('#testLinks');const first=request(false);finish(first,[cage,gravity,codex]);
 check(!q('.testRepair')&&!q(adjust)&&intact(),'ordinary test displayed replay or repair results');
 click(repair);const r=request();
 check(blocked()&&r.token!==first.token&&$('dialogTitle').textContent.includes('修复')&&
  q('.testOverview').textContent.includes('不发送任务'),'repair mode or safety notice missing');
 q(repair).click();q(retry).click();testLinksUI.repair();testLinksUI.open();
 finish(first,all);finish({...r,repair:false},all);finish({...r,root:'/stale'},all);
 check(blocked()&&!q('.testRepair')&&intact(),'duplicate check or unrelated receipt accepted');
 finish(r,[codex,gravity],false);
 check(blocked()&&panel().includes('已恢复受控派工连接')&&panel().includes('文件写入'),
  'fixed channel was buried or read-only status not explained');
 finish(r,all);
 check(!q(repair).disabled&&!q(retry).disabled&&panel().includes('需确认项目目录访问权限')&&
  panel().includes('核对系统提示')&&!panel().includes('cage login')&&
  $('testSummary').textContent.includes('已修复 1 项')&&$('testSummary').textContent.includes('1 项需手动处理'),
  'manual follow-up hidden or account state confused with file access');
 check(q('.desktopCode')?.textContent.includes('Claude Code 已登录 · 目录待确认')&&
  q('.desktopInfo')?.textContent.includes('Claude Desktop 已登录'),'mount problem hid signed-in accounts');
 finish(r,[codex]);
 check(q('.testRepair.manual')&&intact(),'duplicate final receipt overwrote the result');
 receive({...structuredClone(room),configuring:true});check(blocked(),'concurrent configuration allowed');
 receive(structuredClone(room));
 check(!q(repair).disabled&&q('.testRepair.manual'),'temporary busy state invalidated a current receipt');
 for(const change of [{codeLogin:'unknown'},{codeStatus:'conflict'},{authIssue:'默认账号待核对'},
   {mountPending:false},{mounted:true}]){
  const changed=structuredClone(room);Object.assign(changed.providers.cage,change);
  receive(changed);
  check(!q('.testRepair')&&panel().includes('状态已变化'),'stale receipt for '+Object.keys(change)[0]);
  if(change.codeStatus)check(q('.desktopCode')?.textContent.includes('账号待核对'),'stale login overrode conflict');
  receive(structuredClone(room));
 }
 click(retry);const next=request(false);
 finish(next,all);
 check(!q('.testRepair')&&intact(),'retest silently repaired, sent or cleared a draft');
 dismiss();

 // The account shortcut opens the requested source even if a different
 // provider fails first. Light refreshes omit successful deep checks.
 const verified=structuredClone(room);
 Object.assign(verified.providers.cage,{available:true,codeStatus:'ready',mounted:true,mountPending:false});
 receive(verified);receive({type:'showQuota'});
 click('#meters [data-engine="cage"] [data-act="repairLinks"][data-id="cage"]');
 const quota=request(),focus=p=>q(tab(p))?.getAttribute('aria-selected')==='true';
 finish(quota,[{...codex,status:'fail'}],false);
 check(focus('cage')&&!q(adjust),'account shortcut lost Cage focus');
 finish(quota,[{...codex,status:'fail'},gravity,{...gravity,provider:'cage'}]);
 const shallow=structuredClone(verified);
 for(const k of ['codeLogin','mounted','mountPending'])delete shallow.providers.cage[k];
 receive(shallow);
 check(focus('cage')&&q('.testRepair.fixed')&&!panel().includes('状态已变化')&&intact(),
  'shallow account refresh erased a verified result');
 dismiss();
 receive({...verified,cageDesktop:'asleep'});
 testLinksUI.repair('cage');
 const asleep=request();
 finish(asleep,[codex,gravity,{...codex,provider:'cage',detail:'Claude Code 可直接派工。',
  repair:{status:'ok',detail:'连接正常，无需修复。'}}]);
 check(focus('cage')&&panel().includes('Claude Code 已登录')&&panel().includes('未唤醒')&&
   panel().includes('桌面对话未接入')&&!panel().includes('本组未接入')&&
   (panel().match(/无需修复/g)||[]).length===1&&!panel().includes('Claude Code 可直接派工。')&&intact(),
   'a sleeping desktop made the whole team look disconnected or repeated the result');
 dismiss();receive(structuredClone(room));selectMember();

 // Direct entry from Connections, error recovery, closing and late replies.
 connections();click(repair);const direct=request();
 receive({type:'notice',request:'testConnections',error:true,token:r.token,text:'过期'});
 check(blocked(),'stale notice');
 receive({type:'notice',request:'testConnections',error:true,token:direct.token,text:'修复超时'});
 check(panel().includes('修复超时')&&!q(repair).disabled&&!q(retry).disabled,'cannot recover from notice');
 click(repair);const closed=request();dismiss();finish(closed,all);
 check(!ui.dialog&&intact(),'late reply reopened dialog or disturbed a draft');
 // A first-time user has no saved project revision. Reopening the editable
 // sheet must never forward a second send, even after a preset becomes valid.
 const failure={provider:'gravity',status:'fail',detail:'受控连接受阻。'};
 const [lead,worker,,agy]=room.bees,person='[data-person="'+agy.id+'"]';
 click('#send');click('.modalFoot [data-act="confirmed"]');
 const attempt=out.shift();
 check(attempt?.action==='send'&&attempt.delegate?.members.includes(agy.id)&&attempt.images?.length===1&&
   !attempt.projectRevision&&!out.length,'initial protected flow not exercised');
 receive({type:'notice',request:'send',error:true,token:attempt.token,root:S.root,connection:failure});
 check($('testSummary').textContent.includes('未派工')&&intact()&&!q('[data-test-desktop]'),
  'preflight failure started repair or offered a project switch');
 const desktopOnly={...codex,provider:'gravity',detail:'普通派工可用。',
  isolation:{available:false,reason:'isolated_login'},
  checks:[{label:'桌面项目',status:'ok',detail:'已连接'},
    {label:'隔离环境（可选）',status:'warn',detail:'临时环境不能复用登录。'}]};
 const goodCage={...codex,provider:'cage'},retained=()=>q(adjust)&&!q(adjust).disabled&&intact()&&
  q(tab('gravity')).getAttribute('aria-selected')==='true'&&$('testSummary').textContent.includes('未派工');
 click(repair);const again=request();
 finish(again,[cage],false);
 check(q(tab('gravity')).getAttribute('aria-selected')==='true'&&q(adjust)?.disabled&&blocked()&&intact(),
  'repair lost the original protected assignment while waiting');
 finish(again,[codex,goodCage,desktopOnly]);
 check(retained()&&panel().includes('普通派工可用')&&panel().includes('隔离执行仍不可用')&&
   !panel().includes('无需修复')&&!panel().includes('（可选）')&&!$('testSummary').textContent.includes('正常'),
  'ordinary connection falsely resolved an isolation failure');
 click(retry);const probe=request(false);
 finish(again,[codex,goodCage,gravity]);
 finish(probe,[codex,goodCage,desktopOnly]);
 check(retained()&&!$('testSummary').textContent.includes('全部检查通过')&&
  panel().includes('隔离执行仍不可用'),'read-only recheck lost isolation or the adjustment action');
 click(adjust);
 check(ui.dialog==='confirm'&&q(person)?.checked&&$('dispatchImageScope')&&intact(),
  'adjustment lost images, bypassed the sheet or sent automatically');
 click(person);check(!q(person).checked&&intact(),'cannot temporarily exclude the blocked member');
 dismiss();
 testLinksUI.open(failure);click(retry);const missing=request(false);
 finish(missing,[codex,goodCage,{...codex,provider:'gravity'}]);
 check(retained()&&panel().includes('未核实隔离执行'),'missing isolation evidence counted as success');
 testLinksUI.repair('cage');const resolved=request();
 finish(resolved,[codex,goodCage,{...gravity,isolation:{available:true,reason:'ready'}}]);
 check(retained()&&q('.testRepair.fixed')&&!panel().includes('仍不可用')&&!q('[data-test-desktop]'),
  'new isolation evidence ignored or account shortcut stole preflight focus');
 click(retry);const changedDraft=request(false);
 box.value=draft+'已修改';box.dispatchEvent(new Event('input'));
 finish(changedDraft,[codex,goodCage,desktopOnly]);
 check(!ui.dialog&&!out.length&&box.value===draft+'已修改','different task inherited a prior failure');
 box.value=draft;box.dispatchEvent(new Event('input'));
 click('#testLinks');const regular=request(false);
 finish(regular,[codex,goodCage,desktopOnly]);
 const limited=()=>['桌面可用','隔离受限'].every(t=>$('testSummary').textContent.includes(t)&&q(tab('gravity')).textContent.includes(t));
 check(!q(adjust)&&panel().includes('可选')&&limited()&&!$('testSummary').textContent.includes('全部检查通过')&&
  q(tab('gravity')).getAttribute('aria-selected')==='true'&&intact(),'ordinary test hid a desktop-only limitation');
 click(repair);const ordinary=request();
 finish(ordinary,[codex,goodCage,desktopOnly]);
 check(limited()&&!panel().includes('无需修复')&&!$('testSummary').textContent.includes('连接正常')&&
  panel().includes('项目权限')&&panel().includes('其他成员')&&intact(),'repair hid a protected-channel limitation');
 click(retry);const healthy=request(false);
 finish(healthy,[codex,goodCage,{...desktopOnly,isolation:{available:true,reason:'ready'}}]);
 check(!limited()&&$('testSummary').textContent.includes('全部检查通过')&&intact(),'resolved limitation remained visible');
 dismiss();
 const saved=structuredClone(room);
 saved.preferences.projectDispatch={leader:lead.id,members:[lead.id,worker.id,agy.id],valid:true,
   revision:'saved-before-check',defaults:saved.preferences.dispatchDefaults};
 receive(saved);
 testLinksUI.open({...failure,desktopRevision:'saved-before-check'});
 check(q('[data-test-desktop]')&&q(adjust),'temporary choice replaced the persistent fallback');
 ui.target=worker.id;q(adjust).click();ui.target='flow';
 ui.progress='other-pending';q(adjust).click();ui.progress='';
 const root=S.root;S.root='/mock/another-project';q(adjust).click();S.root=root;
 check(ui.dialog==='connectionTest'&&intact(),'stale project, direct target or in-flight request launched a send');
 click(adjust);
 check(ui.dialog==='confirm'&&q(person)&&intact(),'saved quick-send bypassed explicit review');
 dismiss();
 // Switching delivery scopes intentionally detaches images. Each independent
 // flow receives a fresh synthetic attachment before its own preflight.
 const full=structuredClone(saved);
 full.preferences.projectDispatch.defaults.mode='full';
 full.bees[1].write=true;full.bees[2].enabled=false;
 imageInput.clear();conversation.mode='full';receive(full);image=await addImage();
 testLinksUI.open(failure);click(adjust);
 check(ui.dialog==='confirm'&&q('.pipelineRoster')&&intact(),'fixed pipeline bypassed review');
 dismiss();imageInput.clear();conversation.mode='auto';
 receive(structuredClone(room));image=await addImage();
 testLinksUI.open(failure);
 click(repair);const partial=request();
 finish(partial,[codex,{...gravity,status:'unknown',repair:{status:'retry',
   detail:'稍后复测 <img src=x> private@example.org'}}]);
 check(q('.testRepair.retry')&&!q('#testResult img')&&!panel().includes('private@example.org')&&
  $('testSummary').textContent.includes('2 项待复测')&&intact(),'unsafe receipt or missing source marked fixed');
 dismiss();
 const previousWindows=window.__HIVEMIND_WINDOWS__;
 try{
  window.__HIVEMIND_WINDOWS__=true;
  connections();click(repair);const win=request();
  finish(win,[codex,cage,{...gravity,actions:[{id:'bind',label:'绑定'}]}]);
  check(!q(tab('cage'))&&!q('#testResult [data-act="configure"]')&&!panel().includes('桌面端')&&
    q('.testRepair.fixed')&&!$('testSummary').textContent.includes('手动')&&intact(),
    'unsupported Windows source changed repair results');
  dismiss();
 }finally{window.__HIVEMIND_WINDOWS__=previousWindows}
 connections();
 click(repair);const last=request();finish(last,all);
 for(const el of [q('#overlay .modal'),q('.modalFoot'),q('#modalContent'),$('testResult'),$('testSources')])
  check(el.scrollWidth<=el.clientWidth+1,'horizontal overflow in '+(el.id||el.className));
 check(q(repair).getBoundingClientRect().bottom<=innerHeight&&
  q(retry).getBoundingClientRect().top===q(repair).getBoundingClientRect().top&&
  $('testResult').clientHeight>100&&intact(),'repair controls hidden or draft modified');
 await Promise.all(q('.testModal').getAnimations().map(a=>a.finished.catch(()=>{})));
}finally{bridge.postMessage=original}
return {width:innerWidth,repair:true,readOnly:true,protectedDraft:true,reviewOnly:true};
