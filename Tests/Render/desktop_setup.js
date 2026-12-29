// Four synthetic members. There is no other process behind this mock bridge.
const check=(ok,msg)=>{if(!ok)throw Error(msg)};
const q=s=>document.querySelector(s);
const click=s=>{const el=q(s);check(el&&!el.disabled&&el.getClientRects().length,'unavailable '+s);el.click()};
const bridge=window.webkit.messageHandlers.swarm,original=bridge.postMessage,out=[];
const room=structuredClone(S),scope='isolated-fixture',before='b'.repeat(64),after='a'.repeat(64);
const defaults={mode:'auto',intent:'',helperLimit:8,callLimit:15,teamwork:'balanced',router:true};
const preset={valid:true,leader:room.bees[0].id,members:room.bees.map(b=>b.id),defaults,revision:before};
const changed={...preset,defaults:{...defaults,helperLimit:0},revision:after};
for(const b of room.bees)Object.assign(b,{autoIssue:'',enabled:true,sourceDisabled:false,attached:false,write:false,parent:''});
room.preferences={...room.preferences,supervisorOnly:true,dispatchScope:scope,dispatchDefaults:defaults,projectDispatch:preset,projectUsesIsolation:true};
room.providers.gravity.readonly={available:false,at:Date.now(),reason:'isolated_login'};
const push=()=>receive(structuredClone(room));
const desktop='[data-test-desktop]',undo='[data-undo-desktop]',repair='#repairConnections',gravity='#testTab-gravity';
const blocked={provider:'gravity',status:'fail',selected:true,desktopRevision:before,isolation:{available:false,reason:'isolated_login'},
 detail:'本机已登录，隔离环境无法沿用登录。',repair:{status:'manual',detail:'仍有需要你确认的步骤。'},
 steps:['请点击「一键设置并复测」。','需要隔离时可改选其他成员。']};
const ok=provider=>({provider,status:'ok',selected:true,repair:{status:'ok',detail:'连接正常。'}});
const applied={...ok('gravity'),isolation:{available:false},repair:{status:'fixed',detail:'桌面通道检查通过。'}};
const result={status:'applied',before,after,detail:'桌面通道检查通过。'};
const finish=(m,row,extra={})=>receive({type:'connectionResult',token:m.token,root:room.root,repair:m.repair,
 done:true,reports:[ok('codex'),row,ok('cage')],...extra});
const next=action=>{const m=out.shift();check(m?.action===action&&m.root===room.root&&!out.length,'unexpected request '+action);return m};
const run=()=>{
 click(repair);const first=next('testConnections');
 check(first.repair===true&&!first.desktopSetup&&!first.text&&!first.images,'generic request altered permissions');
 finish(first,blocked);
 check(q(gravity).getAttribute('aria-selected')==='true'&&q(desktop)&&!out.length,'one-click option missing');
 const panel=$('testResult');
 check(['本项目','项目权限','保留','4','8','无法强制只读','未发送','撤销'].every(t=>panel.textContent.includes(t))&&
  !panel.textContent.includes('需手动处理')&&!panel.textContent.includes('仍有需要你确认')&&
  $('testSummary').textContent.includes('可一键设置'),'scope, consequence or action missing');
 const button=q(desktop),rect=button.getBoundingClientRect(),frame=panel.getBoundingClientRect();
 if(innerWidth>=780)check(rect.bottom<=frame.bottom+1&&rect.left>=frame.left&&rect.right<=frame.right+1,'setup hidden below fold');
 click(desktop);button.click();
 const setup=next('testConnections');
 check(setup.token!==first.token&&setup.repair===true&&setup.desktopSetup.revision===before&&
  Object.keys(setup).sort().join()==='action,desktopSetup,repair,root,token'&&
  Object.keys(setup.desktopSetup).join()==='revision'&&!q(desktop),'overbroad or duplicate request');
 return setup;
};
const draft='保留的测试问题',box=$('prompt');
const field=value=>{box.value=value;box.dispatchEvent(new Event('input',{bubbles:true}))};
bridge.postMessage=p=>out.push(p);
try{
 push();selectMember();field(draft);
 check($('links').textContent.includes('隔离受限')&&$('links').title.includes('默认分工'),'green status hid blocked project');
 const canceled=run();
 finish(canceled,applied,{token:'older',desktopSetup:result});
 finish(canceled,applied,{root:'/elsewhere',desktopSetup:result});
 finish(canceled,blocked,{done:false});
 check(!q(undo)&&!q(desktop)&&q('.testRepairAction').disabled,'premature outcome');
 dismiss();
 const stop=next('testConnections');
 check(stop.token===canceled.token&&stop.cancelDesktopSetup===true&&!stop.repair,'no targeted cancel');
 finish(canceled,applied,{desktopSetup:result});
 check(!ui.dialog&&!out.length,'late receipt reopened or submitted');
 const failed=run();
 finish(failed,blocked,{desktopSetup:{status:'failed',before,after:before,detail:'保存失败，请重新测试。'}});
 check(!q(undo)&&$('testResult').textContent.includes('保存失败')&&!$('testSummary').textContent.includes('已设置'),'false success');
 dismiss();
 const restored=run();
 finish(restored,{...ok('gravity'),isolation:{available:true}},{desktopSetup:{status:'unchanged',before,after:before,detail:'隔离通道已恢复，保留原分配。'}});
 check(!q(undo)&&!q(desktop)&&$('testResult').textContent.includes('保留原分配')&&box.value===draft,'unneeded settings change');
 dismiss();
 const stale=run();
 finish(stale,applied,{desktopSetup:result});
 check(!q(undo)&&!$('testSummary').textContent.includes('已设置'),'receipt without a matching saved setting');
 dismiss();
 const complete=run();
 room.preferences.projectDispatch=changed;room.preferences.projectUsesIsolation=false;push();
 finish(complete,applied,{desktopSetup:result});
 check(q(undo)&&!q(desktop)&&$('testSummary').textContent.includes('已设置')&&$('testResult').textContent.includes('隔离')&&
  $('testResult').textContent.includes('直接发送')&&!$('links').textContent.includes('隔离受限')&&
  !out.length&&box.value===draft,'success with no scoped undo or lost draft');
 dismiss();click(repair);finish(next('testConnections'),applied);click(gravity);
 click(undo);
 const save=next('savePreferences');
 check(save.expectedRevision===after&&save.projectDefault&&save.dispatchScope===scope&&save.leader===preset.leader&&
  JSON.stringify(save.members)===JSON.stringify(preset.members)&&JSON.stringify(save.dispatchDefaults)===JSON.stringify(defaults)&&
  !save.text&&!save.images,'unscoped undo');
 room.preferences.projectDispatch=preset;room.preferences.projectUsesIsolation=true;push();
 receive({type:'preferencesResult',token:save.token,operation:'dispatch',ok:true,preferences:structuredClone(room.preferences)});
 const retest=next('testConnections');
 check(!retest.repair&&!retest.desktopSetup,'undo re-applied');
 finish(retest,blocked);
 check(q(desktop)&&!q(undo)&&!out.length&&box.value===draft,'undo changed draft or hid limitation');
 const old=q(desktop);
 room.preferences.projectDispatch={...preset,revision:'c'.repeat(64)};push();old.click();
 check(!q(desktop)&&!out.length,'stale project action available');
 dismiss();
 room.preferences.projectDispatch=preset;push();
 click('#send');const attempt=next('send');field(draft+'已编辑');
 receive({type:'notice',request:'send',token:attempt.token,root:S.root,error:true,connection:blocked,text:'该次派工未提交。'});
 check(!ui.dialog&&!out.length&&box.value===draft+'已编辑','old failure bound to a new draft');
 room.preferences.projectDispatch=changed;room.preferences.projectUsesIsolation=true;
 room.bees[1].write=true;push();
 check($('links').textContent.includes('隔离受限'),'writer required isolation with no assistants');
 room.bees[1].write=false;room.preferences.projectUsesIsolation=false;push();
 check(!$('links').textContent.includes('隔离受限'),'old restriction survived policy refresh');
 const edited=draft+'已编辑';
 const ready={...ok('gravity'),desktopReadyFor:after,isolation:{available:false,reason:'isolated_login'},
  detail:'本项目的默认分工使用 Antigravity 桌面端，已连接，无需重复登录。',
  members:[{name:'Liaison1',role:'liaison',status:'ok',detail:'连接已就绪'}],
  checks:[{label:'桌面项目',status:'ok',detail:'当前目录已连接。'},
   {label:'本机 CLI',optional:true,status:'ok',detail:'本机账号已登录。'},
   {label:'隔离环境（可选）',optional:true,status:'warn',detail:'隔离环境未识别本机登录。'}]};
 const scopeFold=() => q('#testResult details[data-connection-fold="isolation"]');
 const summary=()=>$('testSummary').textContent,shown=()=>$('testResult').innerText;
 const desktopOK=()=>q(gravity).textContent.includes('桌面已就绪')&&q(gravity+' .dot.done')&&
  !summary().includes('隔离受限')&&summary().includes('默认分工')&&q('#testResult .testState.ok');
 for(const action of ['#testLinks',repair]){
  click(action);finish(next('testConnections'),ready);click(gravity);
  check(desktopOK()&&shown().includes('无需重复登录')&&shown().includes('项目权限')&&shown().includes('保留对话')&&
   shown().includes('无法强制只读')&&!shown().includes('未识别')&&!shown().includes('受限')&&
   !q(desktop)&&!out.length&&box.value===edited,'saved working desktop was flagged as a failure');
  const fold=scopeFold();
  check(fold&&!fold.open&&fold.innerText.includes('当前分工不需要'),'optional check not clearly disclosed');
  click('#testResult details[data-connection-fold="isolation"] summary');
  check(fold.open&&shown().includes('未识别')&&shown().includes('本机 CLI'),'isolated status hidden');
  push();check(scopeFold()?.open&&desktopOK(),'routine refresh reset diagnostics');
  room.preferences.projectUsesIsolation=true;push();
  check(!desktopOK()&&shown().includes('重新测试')&&!out.length,'required isolation inherited desktop claim');
  room.preferences.projectUsesIsolation=false;push();
  room.providers.gravity.available=false;push();
  check(!desktopOK()&&shown().includes('重新测试'),'desktop disconnected with a ready receipt');
  room.providers.gravity.available=true;push();
  room.preferences.projectDispatch={...changed,revision:'c'.repeat(64)};push();
  check(!desktopOK()&&!out.length&&box.value===edited,'stale saved revision marked ready');
  dismiss();room.preferences.projectDispatch=changed;push();
 }
 // A different plan really does need isolation. Both entry points must
 // go to a review sheet, never quick-send or apply the desktop override.
 room.preferences.projectDispatch={...changed,revision:'d'.repeat(64)};
 room.preferences.projectUsesIsolation=true;room.bees[1].write=true;push();
 const adjust='[data-test-plan]';
 const inspect=()=>{
  click(repair);finish(next('testConnections'),{...blocked,desktopRevision:undefined,
   detail:'本次派工需要隔离执行。当前分工包含文件改动提案。',steps:['在分工中改选可用成员。']});
  check(q(adjust)&&!q(desktop)&&shown().includes('文件改动提案')&&!out.length,
   'no direct path to review a protected project assignment');
 };
 inspect();
 const button=q(adjust);
 room.preferences.projectDispatch={...room.preferences.projectDispatch,revision:'e'.repeat(64)};push();
 button.click();check(!q(adjust)&&ui.dialog==='connectionTest'&&!out.length,'previous assignment action was reused');
 dismiss();inspect();click(adjust);
 check(ui.dialog==='confirm'&&q('.autoRoster')&&q('[data-person="'+room.bees[3].id+'"]').checked&&
  box.value===edited&&!out.length&&!q('.modalFoot [data-act="confirmed"]').hidden,'review sent or lost draft');
 dismiss();field('');inspect();click(adjust);
 check(ui.dialog==='confirm'&&q('.modalFoot [data-act="confirmed"]').hidden&&!out.length,
  'settings opened without a draft can send');
 dismiss();field(edited);room.bees[1].write=false;room.preferences.projectUsesIsolation=false;
 room.preferences.projectDispatch=null;
 const hint=show=>{
  room.providers.gravity.readonly.at=Date.now();push();
  click(repair);const test=next('testConnections');
  finish(test,{...applied,isolation:{available:false,reason:'isolated_login'}});
  check(!q(desktop)&&!q(undo)&&!out.length&&$('testResult').textContent.includes('本次改用桌面端')===show,
   'incorrect first project suggestion');
  dismiss();
 };
 hint(true);
 room.bees[1].write=true;hint(false);
 room.bees[1].write=false;room.bees[2].parent=room.bees[1].id;hint(false);
 room.bees[2].parent='';room.bees[2].role='router';hint(false);
}finally{bridge.postMessage=original}
return {width:innerWidth,oneStep:true,projectOnly:true,cancel:true,undo:true,stale:true};
