'use strict';
// Windows can keep or reset this member's dedicated Codex session only.
function windowsSession(provider,member){
 const current=provider==='codex'&&member.provider==='codex'&&!member.attached&&member.session;
 if(current)return selectEl('session',
  opt(current,'当前专属会话 · '+current.slice(0,10),current)+opt('','新专属会话',current),'会话');
 const mode=provider==='codex'?'工作台专属会话':provider==='gravity'?'独立 CLI':'独立推理';
 return selectEl('session',opt('',mode,''),'会话',true);
}
function desktopSession(p,m,existing){
 const same=p===m.provider;
 const sessions=unbound(p,m.id);
 const selected=existing?sessions[0]?.id||'':same?m.session||'':'';
 if(selected&&!sessions.some(s=>s.id===selected))sessions.unshift({id:selected,label:'当前会话 '+selected.slice(0,10),mode:'已关联'});
 const sessionTitle=s=>p==='codex'&&same&&s.id===m.session&&!m.attached?
  '当前专属会话 · '+s.id.slice(0,10):s.label+' · '+s.mode;
 return selectEl('session',opt('',textSource(p)?'独立推理':p==='gravity'?'新建项目会话':'工作台管理',selected)+
  sessions.map(s=>opt(s.id,sessionTitle(s),selected)).join(''),'会话',textSource(p));
}
function sourceForm(existing=false){
 const p=$('provider').value,m=chosenBee;
 if(p==='peer'){
  $('sessionField').innerHTML='';
  $('sourceControls').innerHTML='<p class="fine">通过消息桥接入。参与流水线时需在原会话接收并附上 replyTo 回复。</p>';
  return;
 }
 $('sessionField').innerHTML=onWindows()?windowsSession(p,m):desktopSession(p,m,existing);
 $('sourceControls').innerHTML=(onWindows()?'':`<div id="codexSwitch" hidden>${checkEl('joinCodex',false,'接入已打开的原会话，沿用它的权限和模型')}</div>`)+`
  <div class="modelRow"><label for="model">模型与版本</label><div id="opusVersions" hidden></div></div>
  <select id="model" aria-describedby="providerHelp"></select>
  <div id="custom" hidden>${inp('modelCustom','','模型 ID','填入账号支持的完整模型标识符',160)}</div>
  <div id="providerHelp" class="fine" aria-live="polite"></div>`;
 ui.modelState='';
 refreshModels(true);
}
// Preserve selection and typing when discovery finishes in an open editor.
function refreshModels(sessionChanged=false){
 if(ui.dialog!=='edit'||!$('model')||!$('provider'))return;
 const p=$('provider').value,d=S.providers[p]||{},session=$('session').value;
 const meta=onWindows()?null:d.sessions?.find(s=>s.id===session),previous=chosenBee;
 const key=JSON.stringify([p,d.loading,d.models,d.modelNote,d.detail,meta?.id,meta?.model,meta?.status,meta?.mode,meta?.queueable,find(previous.id)?.codexInUse]);
 if(!sessionChanged&&ui.modelState===key)return;
 const resetModel=sessionChanged&&(!onWindows()||!ui.modelState);
 ui.modelState=key;
 if(sessionChanged&&!onWindows()){$('joinCodex').checked=false;ui.previousPin=null}
 const keep=p===previous.provider&&(onWindows()||session===(previous.session||''));
 const id=resetModel?(keep?previous.model||'':p==='cage'?meta?.model||'':''):$('model').value;
 const choices=[...(d.models||[])];
 if(!choices.some(o=>!o.id))choices.unshift({id:'',label:'账号默认'});
 if(id&&id!=='*'&&!choices.some(o=>o.id===id))choices.push({id,label:modelLabel(id,p)});
 const label=o=>{
  if(p!=='cage')return o.label;
  if(o.resolved){
   const actual=modelLabel(o.resolved,p).replace(/^Claude /,'');
   return o.label+' · 当前 '+(o.source==='alias'?actual.replace(/^\S+ /,''):actual);
  }
  if(o.source==='official')return o.label+' · 官方目录';
  return o.label;
 };
 $('model').innerHTML=choices.map(o=>opt(o.id,label(o),id)).join('')+opt('*','输入完整模型 ID…',id);
 const versions=choices.filter(o=>/^claude-opus-\d+-\d+$/.test(o.id)).sort((a,b)=>a.id.localeCompare(b.id,'en',{numeric:true}));
 const shortcuts=$('opusVersions');
 shortcuts.hidden=p!=='cage'||!versions.length;
 if(!shortcuts.hidden){
  shortcuts.innerHTML='<span>Opus</span>'+versions.map(o=>btn('opusVersion',h(o.id.slice(12).replace('-','.')),o.id,'versionChoice',o.label+(o.source==='official'?' · 需账号支持':''))).join('')+
   (choices.some(o=>o.id==='opus')?btn('opusVersion','自动','opus','versionChoice','跟随 Cage 的 Opus 版本'):'');
 }
 modelForm();
 alignEditor();
}
function privateCodex(){
 return $('provider')?.value==='codex'&&chosenBee?.provider==='codex'&&chosenBee.session&&
  $('session')?.value===chosenBee.session&&!chosenBee.attached;
}
function modelForm(){
 const p=$('provider').value,d=S.providers[p]||{};
 if(p==='peer')return;
 const session=onWindows()?null:d.sessions?.find(o=>o.id===$('session').value);
 const dedicated=privateCodex();
 const offer=dedicated&&find(chosenBee.id)?.codexInUse&&session?.queueable===true;
 if($('codexSwitch')){
  $('codexSwitch').hidden=!offer;
  if(!offer)$('joinCodex').checked=false;
 }
 const join=$('joinCodex')?.checked;
 const owner=p==='codex'&&session?.status==='已打开'&&(!dedicated||join);
 if(dedicated&&!onWindows()){
  const picked=$('session').selectedOptions[0];
  if(picked)picked.text=(join?'接入原会话 · ':'当前专属会话 · ')+chosenBee.session.slice(0,10);
 }
 if(p==='codex'){
  const fallback=[...$('model').options].find(o=>o.value==='');
  if(fallback)fallback.text=owner?'沿用原会话'+(session?.model?' · '+modelLabel(session.model,p):''):'账号默认';
 }
 if(owner&&!dedicated)$('model').value='';
 if(dedicated&&join){
  ui.previousPin=$('model').disabled?ui.previousPin:$('model').value;
  $('model').value='';
 }else if(dedicated&&$('model').disabled&&ui.previousPin!=null){
  $('model').value=ui.previousPin;
 }
 $('model').disabled=!!owner;
 const id=$('model').value,choice=d.models?.find(o=>o.id===id);
 $('custom').hidden=id!=='*';
 for(const shortcut of $('opusVersions').querySelectorAll('button')){
  shortcut.setAttribute('aria-pressed',String(shortcut.dataset.id===id));
 }
 const help=$('providerHelp');
 if(textSource(p)){
  help.textContent=(d.detail||'请在个性化设置中启用来源。')+' 仅接收派工文字。';
 }else if(onWindows()&&p==='gravity'){
  help.textContent='官方 agy.exe 每次独立执行，可能保留任务记录。命令和 MCP 已禁用。'+
    (id==='*'?'请填入 agy models 列出的模型 ID。':d.modelNote||'')+
    (privateRoom()?'当前已开启临时协作，Antigravity 不参与。':'');
 }else if(onWindows()&&p==='codex'){
  const reset=chosenBee.provider==='codex'&&chosenBee.session&&!dedicated;
  help.textContent=(reset?'保存后将启用新专属会话，不带入原会话历史。':'')+
    (privateRoom()?'临时协作期间使用临时会话。':'专属会话由工作台管理，派工时可临时执行。')+'不会接管 Codex 桌面对话。';
 }else if(p==='cage'){
  const via=choice?.source;
  const feedback=id==='*'?'按完整模型 ID 启动，实际权限由 Cage 账号决定。':
   via==='official'?'按官方 ID 指定版本。若当前账号不支持，将提示并停止。':
   via==='cage'?'Cage 已列出此版本，下一轮将使用指定 ID。':
   choice?.resolved?'跟随 Cage 设置，当前为 '+modelLabel(choice.resolved,p)+'。':
   d.loading?'正在读取 Cage 模型，版本列表会自动更新。':
   id?'下次派工时由 Cage 确认该型号。':d.modelNote||'使用 Debian 中 Claude Cage 的默认模型。';
  const code=choice?.resolved||(id!=='*'&&id)||'';
  help.innerHTML=(code?`<code>${h(code)}</code> `:'')+h(feedback);
 }else if(dedicated){
  help.textContent=join?'保存后订阅原会话的公开动态。发消息时将进入原窗口的队列，不会打断当前任务。':
    supervised()?'原窗口占用时，主管问答与派工临时执行，不创建分支，也不改变原绑定。':
    '派工时不自动创建分支。若被其他窗口占用，将临时执行。单独发消息时仍可从已保存的进度建立分支。';
 }else{
  help.textContent=(session?session.mode+'。':'')+(owner?'原线程沿用其模型与权限，忙时会在下一轮接收。':d.loading?'正在连接，模型列表会自动更新。':d.detail||'先在连接面板中检查引擎。');
 }
 if(session?.mode==='仅观察'&&$('role').value!=='king')$('enabled').checked=false;
}
function openCodexBinding(id){
 const b=find(id);
 if(onWindows()||!b?.codexInUse||S.busy||S.configuring)return;
 editor(id);
 if(!$('codexSwitch')?.hidden){
  $('joinCodex').checked=true;modelForm();roleForm();
  $('joinCodex').focus();
 }
}
function chooseOpus(button,id){
 if($('provider')?.value!=='cage'||!$('model')||$('model').disabled)return;
 $('model').value=id;modelForm();alignEditor();
}

