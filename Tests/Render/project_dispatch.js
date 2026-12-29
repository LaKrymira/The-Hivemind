// Verify the public controls and the payload sent over the native bridge.
const check=(ok,msg)=>{if(!ok)throw Error(msg)};
const room=structuredClone(S),[lead,worker,review,other]=room.bees;
const bridge=window.webkit.messageHandlers.swarm,original=bridge.postMessage,output=[];
bridge.postMessage=p=>output.push(p);
const tap=sel=>{const b=document.querySelector(sel);check(b&&!b.disabled&&b.getClientRects().length,'Unavailable '+sel);b.click()};
const field=text=>{$('prompt').value=text;$('prompt').dispatchEvent(new Event('input',{bubbles:true}))};
const push=()=>receive(structuredClone(room));
const next=act=>{const p=output.shift();check(p?.action===act,'Expected '+act+' instead of '+p?.action);return p};
const scope='offline-v1',preset={mode:'auto',intent:'',teamwork:'balanced',helperLimit:8,router:true,callLimit:0};
room.preferences={...room.preferences,supervisorOnly:true,dispatchDefaults:preset,dispatchScope:scope,projectDispatch:null};
for(const b of room.bees)Object.assign(b,{autoIssue:'',enabled:true,sourceDisabled:false,attached:false,write:false});
const acknowledge=request=>{
 room.preferences.projectDispatch=request.dispatchDefaults==null?null:
  {defaults:request.dispatchDefaults,leader:request.leader,members:request.members,valid:true,revision:'revision-1'};
 push();
 receive({type:'preferencesResult',operation:'dispatch',token:request.token,ok:true,preferences:structuredClone(room.preferences),detail:'已保存'});
};
try{
 push();selectMember();field('请分析');
 tap('#send');
 check(ui.dialog==='confirm','New room lost its first review');
 tap('[data-person="'+review.id+'"]');tap('#rememberDispatch');
 const req=next('savePreferences');
 check(req.projectDefault&&req.dispatchScope===scope&&req.members[0]===lead.id&&
       !req.members.includes(review.id)&&req.members.includes(worker.id)&&!req.text&&!req.images,'Stored narrowed default incorrectly');
 acknowledge(req);
 check(!output.length&&$('prompt').value==='请分析','Remember triggered a send');
 dismiss();
 tap('#send');
 const quick=next('send');
 check(!ui.dialog&&quick.projectRevision==='revision-1'&&quick.delegate.helperLimit===8&&
       !quick.delegate.members.includes(review.id)&&quick.delegate.members.includes(worker.id)&&
       !quick.delegate.shareFollow&&!quick.delegate.follow,'Quick send reopened the sheet or added members');
 receive({type:'notice',error:true,token:quick.token,request:'send',text:'模拟失败'});
 check($('prompt').value==='请分析'&&!ui.dialog,'Failure lost goal or opened a second sheet');
 tap('#send');const retry=next('send');receive({type:'submitted',token:retry.token});
 field('第二轮');tap('#send');const second=next('send');
 check(second.delegate.helperLimit===8&&!ui.dialog&&second.text==='第二轮','Repeated request lost preset');
 receive({type:'submitted',token:second.token});
 check(document.querySelector('#recipient .defaultTag'),'Saved project has no visible indicator');
 tap('#recipient .targetBtn');tap('[data-act="reviewDispatch"]');
 check(ui.dialog==='confirm'&&document.querySelector('.modalFoot [data-act="confirmed"]').hidden&&
    $('dialogTitle').textContent==='项目分配设置'&&!output.length,'Empty draft cannot review project preset safely');
 dismiss();
 field('单次临时分配');tap('#recipient .targetBtn');tap('[data-act="reviewDispatch"]');
 check(ui.dialog==='confirm'&&!document.querySelector('[data-person="'+review.id+'"]').checked,'Review did not restore exclusions');
 tap('input[name="helperLimit"][value="0"]');tap('.modalFoot [data-act="confirmed"]');
 const once=next('send');check(!once.projectRevision&&once.delegate.helperLimit===0,'One-time changes still used sticky settings');
 receive({type:'submitted',token:once.token});
 const record=structuredClone(room.preferences.projectDispatch);
 for(const b of room.bees)b.parent='';
 lead.provider='codex';worker.provider='gravity';other.provider='gravity';review.provider='cage';
 push();field('连接中断前的草稿');tap('#send');
 const failed=next('send');
 const report={provider:'gravity',selected:true,status:'fail',detail:'账号已登录，隔离通道不可用',
  steps:['请设置本项目使用桌面端。'],checks:[],members:[],desktopRevision:record.revision};
 receive({type:'notice',request:'send',token:failed.token,error:true,root:room.root,connection:report,text:'已保留草稿'});
 check(ui.dialog==='connectionTest'&&$('prompt').value==='连接中断前的草稿'&&!output.length,
   'Preflight error lost draft, started a second check or reopened assignment');
 check(['项目权限','保留','无法强制只读','一键设置并复测'].every(t=>$('testResult').textContent.includes(t)),
  'Desktop fallback lacked inline consent');
 tap('[data-test-desktop]');
 const change=next('testConnections');
 check(ui.dialog==='connectionTest'&&change.repair===true&&change.desktopSetup?.revision===record.revision&&
  !output.length&&!change.text&&!change.members,'Desktop setup was not one scoped request');
 room.preferences.projectDispatch={...record,defaults:{...record.defaults,helperLimit:0},revision:'desktop-project'};
 push();
 receive({type:'connectionResult',token:change.token,root:room.root,repair:true,done:true,at:Date.now(),
  desktopSetup:{status:'applied',before:record.revision,after:'desktop-project',detail:'项目已保存。'},
  reports:[{provider:'codex',selected:true,status:'ok'},{provider:'cage',selected:false,status:'ok'},
   {provider:'gravity',selected:true,status:'ok',isolation:{available:false},repair:{status:'fixed',detail:'项目已保存。'}}]});
 check(document.querySelector('[data-undo-desktop]')&&$('testSummary').textContent.includes('已设置'),'Missing undo or receipt');
 dismiss();
 check(!output.length&&$('prompt').value==='连接中断前的草稿','Saved route submitted content');
 tap('#testLinks');const statusRequest=next('testConnections');
 receive({type:'connectionResult',token:statusRequest.token,root:room.root,done:true,at:Date.now(),reports:[
  {provider:'codex',selected:true,status:'ok',detail:'已连接'},
  {provider:'gravity',selected:true,status:'ok',detail:'项目默认使用桌面端，无需重复登录。',
   checks:[{label:'只读登录（可选）',status:'warn',detail:'当前项目不使用隔离 CLI。'}]},
  {provider:'cage',selected:false,status:'fail',detail:'Cage 已登记项目，读取共享目录超时。',
   steps:['先查看 Mac 是否有文件夹访问提示，核对应用和目录后自行选择。',
          '若此前拒绝过访问，可在「系统设置 → 隐私与安全性 → 文件与文件夹」检查 The Hivemind 的权限。',
          '在 Mac 终端执行 cage login，按 Cage 浏览器提示完成 Claude Code 登录。'],
   checks:[{label:'项目挂载',status:'unknown',detail:'Cage 已登记项目，读取共享目录超时。'}]}
 ]});
 check($('testSummary').textContent.includes('默认通道通过')&&$('testResult').textContent.includes('不影响默认派工')&&
  $('testResult').textContent.includes('文件与文件夹')&&$('testResult').scrollWidth<=$('testResult').clientWidth+1,
  'An unselected stalled mount obscured the working desktop route');
 tap('[data-source-test="gravity"]');
 check($('testResult').textContent.includes('可选')&&!document.querySelector('[data-test-desktop]'),
  'Optional CLI re-triggered the desktop switch');
 dismiss();
 check(!output.length&&$('prompt').value==='连接中断前的草稿','Testing re-opened a request or erased the draft');
 tap('#send');const direct=next('send');
 check(!ui.dialog&&direct.projectRevision&&direct.delegate.helperLimit===0&&direct.delegate.members.length===3&&
       !direct.delegate.members.includes(review.id),'Desktop route did not persist');
 receive({type:'submitted',token:direct.token});
 room.preferences.projectDispatch=structuredClone(record);
 room.preferences.projectDispatch.valid=false;push();field('权限变化');tap('#send');
 check(ui.dialog==='confirm'&&!output.length,'Changed scope sent silently');
 check(!document.querySelector('[data-person="'+review.id+'"]').checked,'Scope change expanded saved exclusions');
 dismiss();
 room.preferences.projectDispatch=structuredClone(record);
 worker.attached=true;worker.session='joined';push();tap('#send');
 check(ui.dialog==='confirm'&&!output.length,'External session silently accepted');
 check(!document.querySelector('[data-person="'+review.id+'"]').checked,'Attached conversation re-added excluded members');
 dismiss();worker.attached=false;worker.session='';push();
 const oldRun={...room.runs[0],id:'past-boss',mode:'auto',text:'旧请求',leader:worker.id,
  participants:{[worker.id]:{...worker}},end:1,status:'done'};
 room.runs.unshift(oldRun);push();followGoal(oldRun.id);tap('#send');
 check(ui.dialog==='confirm'&&!output.length&&$('followScopeHint').textContent.includes(lead.name),
    'A changed leader silently received earlier history');
 dismiss();setDispatchMode('auto',lead.id);room.runs.shift();push();
 field('切换项目');const root=room.root;room.root+='/other';room.preferences.projectDispatch=null;push();
 field('其他项目');tap('#send');check(ui.dialog==='confirm'&&!output.length,'Project preference leaked');dismiss();
 room.root=root;room.preferences.projectDispatch=record;push();
 field('还原后');tap('#recipient .targetBtn');tap('[data-act="clearProjectDefault"]');
 const clear=next('savePreferences');check(clear.dispatchDefaults===null&&clear.projectDefault,'Wrong reset operation');
 acknowledge(clear);tap('#send');check(ui.dialog==='confirm'&&!output.length,'Cleared setting still skips confirmation');dismiss();
 setDispatchMode('full');tap('#send');tap('#rememberDispatch');
 const fixed=next('savePreferences');check(fixed.dispatchDefaults.mode==='full'&&fixed.members.length===4,'Saving pipeline');
 acknowledge(fixed);dismiss();tap('#send');const flow=next('send');
 check(flow.projectRevision&&flow.flow&&!ui.dialog&&flow.flow.members.length===4,'Pipeline still asks for confirmation');
 receive({type:'submitted',token:flow.token});
 room.preferences.supervisorOnly=false;room.preferences.projectDispatch=record;push();
 setDispatchMode('auto',worker.id);selectMember(review.id);field('单聊草稿');
 room.root=root+'/new';room.preferences.projectDispatch=null;push();
 room.root=root;room.preferences.projectDispatch=record;push();
 check(ui.target===review.id&&$('prompt').value==='单聊草稿','Direct draft was lost');
 selectMember();
 check(currentLead()?.id===lead.id&&!$('prompt').value,'Direct draft changed main project leader');
 room.preferences.projectDispatch={...record,leader:worker.id,members:[worker.id,other.id]};
 push();setDispatchMode('auto',worker.id);
 tap('#recipient .targetBtn');tap('[data-act="clearProjectDefault"]');
 acknowledge(next('savePreferences'));
 check(currentLead()?.id===lead.id,'Clearing a Worker preset did not restore the Supervisor');
 check(!output.length,'Unexpected additional commands');
}finally{bridge.postMessage=original}
return {projectDefaults:true,automatic:true,pipeline:true,once:true,width:innerWidth};
