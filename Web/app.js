'use strict';
const post = (action,params={})=>window.webkit.messageHandlers.swarm.postMessage({action,root:S.root,...params});
let toastTimer=0,lastFocus=null,confirmAction=null,chosenBee=null;
const systemTheme=matchMedia('(prefers-color-scheme:dark)');
function applyTheme(){
 document.documentElement.dataset.theme=!S.theme||S.theme==='system'?(systemTheme.matches?'dark':'light'):S.theme;
}
systemTheme.addEventListener('change',applyTheme);
const drafts=new Map();
let sending=null;
const esc = (val)=>h(val).replace(/\n/g,'&#10;');
const inp = (id,value,label,placeholder='',length=100)=> `<label>${label}<input id="${id}" maxlength="${length}" value="${esc(value)}" placeholder="${esc(placeholder)}"></label>`;
const opt=(value,label,selected)=>`<option value="${esc(value)}" ${value===selected?'selected':''}>${h(label)}</option>`;
const selectEl=(id,body,label,disabled=false)=>`<label>${h(label)}<select id="${id}" ${disabled?'disabled':''}>${body}</select></label>`;
const checkEl=(id,value,label)=>`<label class="cb"><input id="${id}" type="checkbox" ${value?'checked':''}>${h(label)}</label>`;
const okBtn=(act,label)=>btn(act,label,'','primary');
const cancelBtn=()=>btn('dismiss','取消','','soft');
function toast(text,warning=false){
 $('toast').textContent=text;
 $('toast').classList.toggle('problem',warning);
 $('toast').hidden=false;
 clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,warning?6700:3400);
}
function receive(packet){
 switch(packet.type){
 // Windows handles these accelerators in the host, including when the web view has focus.
 case 'addBee':
   if(onWindows()&&!ui.dialog&&!S.busy&&!S.configuring&&!board.gesture&&!flights.replay)openBee();
   return;
 case 'zoomBoard':
   if(!onWindows()||ui.dialog||ui.mode!=='graph'||board.gesture)return;
   if(packet.value==='in')taskActions.zoomIn();
   if(packet.value==='out')taskActions.zoomOut();
   if(packet.value==='reset')taskActions.resetZoom();
   return;
 case 'openPreferences':if(!ui.dialog||['preferences','links'].includes(ui.dialog))openPreferences();else toast('请先完成当前操作');return;
 case 'showUpdates':showUpdates();return;
 case 'appUpdate':S.appUpdate=packet.appUpdate;refreshAppUpdate(true);return;
 case 'sourcesResult':sourcesResult(packet);return;
 case 'promoted':
   conversation.leader='';selectMember();toast('已更换主管 · '+(find(packet.id)?.name||'Supervisor'));return;
 case 'preferencesResult':preferencesResult(packet);return;
 case 'handbook':showBook(packet);return;
 case 'stream':updateStream(packet);return;
 case 'fatal':
   modal('fatal','无法打开工作间',`<p class="errorText">${h(packet.text)}</p>`);return;
 case 'showQuota':
   ui.hidePanel=false;ui.right='quota';render();$('meters').scrollTop=0;return;
 case 'notice':
   if(packet.request==='saveBook'||packet.request==='handbook')bookProblem(packet);
   if(packet.request==='layout'){board.pending=null;absorbPositions(S);graph()}
   if(packet.request==='send'){ui.progress='';sending=null}
   if(packet.request==='edit')document.querySelector('#overlay [data-act="save"]')?.removeAttribute('disabled');
   if($('send'))sendState();
   if(packet.request==='configure'&&ui.right!=='quota')connections();
   toast(packet.text,packet.error);return;
 case 'submitted':
   if(packet.token===ui.progress&&sending){
    if(ui.target===sending.target&&$('prompt').value===sending.value)$('prompt').value='';
    if(drafts.get(sending.target)===sending.value)drafts.delete(sending.target);
    if(sending.follow&&sending.follow===conversation.follow)conversation.follow='';
    ui.progress='';sending=null;sendState();ui.autoChat=true;
   }
   return;
 case 'appearance':
   Object.assign(S, {theme:packet.theme??S.theme,pinned:packet.pinned??S.pinned,quotaVisible:packet.quotaVisible??S.quotaVisible,
    metricsMode:packet.metricsMode??S.metricsMode,metricsContent:packet.metricsContent??S.metricsContent});
   applyTheme();header();instruments();if(ui.right==='quota')quotaPanel();return;
 case 'preview':
   modal('preview',pathName(packet.path),`<div class="line">${chip(packet.kind)}<span class="spacer"></span>${traceButton(packet.path,'mini')}${btn('reveal',ico('folder')+fileManager(),packet.path,'mini')}</div>
   <p class="fine">${h(packet.path)}</p>${packet.historical?'<p class="fine">历史任务曾记录这个路径。下方按当前磁盘状态预览，未保存当时的文件副本。</p>':''}<pre class="diff">${packet.text.split('\n').map(l=>`<span class="${l.startsWith('+')?'insert':l.startsWith('-')?'delete':''}">${h(l)}</span>`).join('\n')}</pre>${packet.partial?'<p>只显示前 40,000 字。</p>':''}`,'',true);return;
 case 'saved':
   if(!chosenBee?.id){
    const positioned=ui.anchor?.point&&!ui.anchor?.child;
    if(positioned)manualCamera();
    ui.justAdded=!positioned;
    ui.childClosed.clear();
   }
   ui.hidePanel=false;board.spotlight=packet.id;
   dismiss();switchDraft(supervised()?'flow':packet.id);ui.selected=packet.id;ui.right='chat';ui.autoChat=true;toast('已保存成员');return;
 case 'state':
   if(onWindows()){
    // A restored desktop snapshot must never offer pairing or attach a desktop session.
    packet={...packet,approvals:packet.approvals.filter(a=>a.type!=='join'),
     bees:packet.bees.map(b=>supportedSource(b.provider)&&!b.attached?b:{...b,sourceDisabled:true})};
   }
   if(S.root!==packet.root){
     dismiss();resetBoard();ui.target='flow';ui.selected='';ui.scale=1;ui.x=ui.y=0;ui.right='chat';ui.feed='events';ui.autoChat=true;
     drafts.clear();resetConversation();clearBooks();ui.childClosed.clear();$('prompt').value='';ui.progress='';sending=null;ui.fit=true;ui.unread=0;
   }
   if(ui.right!=='chat'&&S.root===packet.root&&S.messages.at(-1)?.id!==packet.messages.at(-1)?.id)ui.unread++;
   if(!S.busy&&packet.busy&&ui.mode==='graph'&&!ui.folded&&ui.feed==='events')ui.feed='flow';
   S=packet;absorbPositions(packet);applyPreferences(S.preferences);refreshAppUpdate();
   if(supervised()&&ui.target!=='flow'&&ui.target!==supervisor()?.id)switchDraft('flow');
   if(conversation.follow&&!S.runs.some(r=>r.id===conversation.follow))conversation.follow='';
   if(!canLead(find(conversation.leader)))conversation.leader='';
   if(ui.target!=='flow'&&find(ui.target)?.sourceDisabled)switchDraft('flow');
   if(flights.replay&&(S.busy||S.approvals.length))stopPlayback(false);
   if(S.approvals.length)ui.hidePanel=false;
   if(!find(ui.selected))ui.selected='';
   if(ui.target!=='flow'&&!find(ui.target))switchDraft('flow');
   if(S.approvals.length && S.approvals.some(a=>a.type==='join')&&ui.dialog==='links')dismiss();
   applyTheme();
   render();refreshModels();showTransfers();ui.seen=true;
   if(S.preferences?.needsSetup&&ui.dialog!=='fatal')openSources(true);
 }
}
window.receive=receive;
function showUpdates(){
 if(ui.dialog&&ui.dialog!=='preferences')return toast('请先完成当前操作');
 if(!S.appUpdate)return;
 openPreferences('updates');
 $('modalContent').scrollTop=0;
 $('prefTab-updates').focus({preventScroll:true});
}
function closePop(){
 $('popover').hidden=true;ui.pop='';
}
function dismiss(){
 if(ui.dialog==='sources'&&S.preferences?.needsSetup)return;
 if(ui.dialog==='book')cacheBookDraft();
 closePop();
 if(ui.dialog){
  clearAnchor();
  $('overlay').hidden=true;$('overlay').innerHTML='';$('layout').inert=false;$('instruments').inert=false;document.querySelector('.bar').inert=false;
  ui.dialog='';confirmAction=null;
  if(lastFocus?.isConnected)lastFocus.focus({preventScroll:true});
 }
}
function pop(trigger,body,key){
 if(key===ui.pop){closePop();return}
 const elem=$('popover'),r=trigger.getBoundingClientRect();
 elem.innerHTML=body;elem.hidden=false;ui.pop=key;
 const w=elem.offsetWidth,hh=elem.offsetHeight;
 let left=Math.max(10,Math.min(innerWidth-w-10,r.left+r.width/2-w/2));
 let up=r.bottom+hh+9>innerHeight&&r.top>hh+8;
 elem.style.left=left+'px'; elem.style.top=Math.max(8,Math.min(innerHeight-hh-8,up?r.top-hh-6:r.bottom+6))+'px';
 elem.style.transformOrigin=`${r.left+r.width/2-left}px ${up?'bottom':'top'}`;
 if(!matchMedia('(prefers-reduced-motion:reduce)').matches)elem.animate([{transform:'scale(.96)',opacity:0},{transform:'scale(1)',opacity:1}],{duration:145,easing:'cubic-bezier(.23,1,.32,1)'});
}
function modal(key,title,body,foot='',wide=false){
 closePop();
 if(!ui.dialog)lastFocus=document.activeElement;
 ui.dialog=key;
 clearAnchor();
 const host=$('overlay');
 $('layout').inert=true;$('instruments').inert=true;document.querySelector('.bar').inert=true;
 host.innerHTML=`<div class="modal ${wide?'wide':''}" role="dialog" aria-modal="true" aria-labelledby="dialogTitle">
 <div class="modalHead"><h2 id="dialogTitle">${h(title)}</h2>${key!=='fatal'?ib('dismiss','close','关闭'):''}</div>
 <div id="modalContent">${body}</div>${foot?'<div class="modalFoot">'+foot+'</div>':''}</div>`;
 host.hidden=false;host.querySelector('input[type=text],input:not([type]),button')?.focus({preventScroll:true});
}
function confirmDo(label,body,action,accept='确认',warning=false){
 modal('confirm',label,body,cancelBtn()+btn('confirmed',h(accept),'',warning?'danger':'primary'));confirmAction=action;
}
function connections(){
 if(S.preferences?.needsSetup)return openSources(true);
 modal('links','连接 Agent','',btn('sources','选择接入的 Agent','','soft','',S.busy||S.configuring)+btn('discover',ico('retry',15)+'重新检查','','soft')+okBtn('dismiss','完成'));
 connectionContent();
}
function connectionContent(){
 dom('modalContent',`<div class="pathBox">${ico('folder')}<span>${h(S.root||'未选目录')}</span>${btn('choose','更换','','mini')}</div>`+
 providerKeys().map(p=>{
  let data=S.providers[p]||{};
  const list=onWindows()?[]:(data.actions||[]).filter(a=>a.id!=='refresh_limits');
  return `<div class="linkRow"><div class="line"><strong>${badge({provider:p},20)} ${h(aliases[p])}</strong>${chip(connectionLabel(data),data.available?'online':'')}</div>
    ${p==='cage'?`<p class="desktopInfo">${dot(desktopState().kind)} Claude Desktop ${desktopState().title} · ${desktopState().plugin} · ${desktopState().link}</p>`:''}
    <p>${h(data.detail||'请先打开工作间。')}</p>
    <div class="linkButtons">${textSource(p)?btn('preferences',ico('sliders',14)+'模型设置',p,'mini'):''}${S.root?btn('newProvider',ico('plus',14)+'添加成员',p,'mini','',S.busy):''}
    ${unbound(p).length?btn('attachSession',ico('connect',14)+'加入已有会话 · '+unbound(p).length,p,'mini','',S.busy):''}
    ${list.map(a=>btn('configure',h(a.label),p+'|'+a.id,'mini','',S.configuring||S.busy)).join('')}</div></div>`;
 }).join('')+(onWindows()?`<p class="fine">${privateRoom()?'临时协作已开启，Codex 临时执行，Antigravity 不参与。':'只使用所选运行端，不接管桌面会话。'}</p>`:`<details class="instructions"><summary>已有的 Cage 桌面对话如何加入？</summary>
 <p>在 Cage 的插件页确认 The Hivemind（swarm-bridge）的权限，重新加载后在同一项目调用 <code>swarm_join</code>。在本窗口同意配对。在上级项目中，五个工具都要带相对目录参数，例如 <code>project="${h(pathName(S.root))}"</code>。</p>
 <p>用 <code>swarm_send</code> 主动发送，<code>swarm_receive</code> 等待一次回复。接收工具空闲时不会自动唤醒原对话。需要自动处理任务时，请直接添加 Claude Cage 成员。</p>
 ${S.root?btn('copyJoin',ico('copy',14)+'复制对话接入说明','','mini'):''}</details>
 <p class="fine">${privateRoom()?'临时协作已开启 · 已排除 Antigravity 和外部会话':S.relay?'本机消息桥已开启 · 原客户端沿用各自权限':'仅使用已选择的 Agent'}</p>`));
}
function unbound(p,id){
 if(onWindows())return [];
 return (S.providers[p]?.sessions||[]).filter(s=>!S.bees.some(b=>b.provider===p&&b.session===s.id&&b.id!==id));
}
function clearAnchor(){
 board.ghost?.remove();board.ghost=null;
 ui.anchor=null;$('overlay').classList.remove('anchored');
}
function alignEditor(){
 const a=ui.anchor,el=$('overlay').firstElementChild;
 if(!a||!el)return;
 const w=el.offsetWidth,hh=el.offsetHeight;
 const left=clamp(a.x+(a.x>innerWidth/2?-w-18:18),10,innerWidth-w-10);
 const y=clamp(a.y-hh*(a.toolbar?.91:.4),10,innerHeight-hh-10);
 el.style.left=left+'px';el.style.top=y+'px';
 el.style.transformOrigin=`${clamp(a.x-left,0,w)}px ${clamp(a.y-y,0,hh)}px`;
}
function openBee(anchor={},parent=''){
 if(!S.root){dismiss();post('choose');return}
 if(S.busy||S.configuring){toast('任务结束后可以调整成员，运行中仍可拖动位置。');return}
 let {x,y,point}=anchor;
 const item=board.nodes.get(parent),graphReady=ui.mode==='graph'&&ui.factor;
 if(!graphReady)return editor('',parent);
 if(x==null){
  const target=(item?.el||$('add')).getBoundingClientRect();
  x=target.left+target.width/2;y=target.top+(item?target.height/2:0);
 }
 if(parent&&item)point=vacant([item.x+Math.sign(item.x||1)*(item.small?198:232),item.y+Math.sign(item.y||1)*20],[...board.nodes.values()],true);
 editor('',parent,'',false,{x,y,point,toolbar:!point,child:!!parent});
}
function editor(id='',parent='',p='',existing=false,anchor=null){
 const b=find(id);
 if(onWindows()&&existing)return;
 if(b&&!supportedSource(b.provider))return toast('此成员的运行端仅适用于 macOS，请更换成员。',true);
 chosenBee=b||{name:proposedName('worker'),autoName:true,parent,style:(S.bees.length+1)%6,role:'worker',provider:p||find(parent)?.provider||'codex',model:'',session:'',duty:'',enabled:true};
 if(!id&&!providerKeys().includes(chosenBee.provider))chosenBee.provider=providerKeys()[0]||'codex';
 const m=chosenBee, peer=m.provider==='peer';
 const eligible=S.bees.filter(x=>{
   let owner=x;for(let i=0;owner&&i<8;i++){if(owner.id===id)return false;owner=find(owner.parent)}return true
 });
 let title=b?'成员设置':parent?'添加 Subagent':existing?'接入已有会话':'添加蜜蜂';
 modal('edit',title,`<div class="fields">
   <div class="profileForm"><div id="avatarPick"></div>${inp('beeName',m.name,'名称','留空按角色编号',26)}</div>
   <div class="pair">${selectEl('role',Object.entries(roles).filter(([v])=>!peer||v!=='king').map(([v,n])=>opt(v,n,m.role)).join(''),'角色',b?.role==='king')}
   ${selectEl('parent',opt('','独立成员',m.parent)+eligible.map(x=>opt(x.id,x.name,m.parent)).join(''),'上级成员')}</div>
   <div class="pair sourcePair">${selectEl('provider',Object.entries(aliases).filter(([v])=>peer?v==='peer':providerKeys().includes(v)||v===m.provider).map(([v,n])=>opt(v,n,m.provider)).join(''),'运行端',peer)}<div id="sessionField"></div></div>
   <div id="sourceControls"></div>
   ${anchor?'<details class="extraDuty"><summary>分工说明</summary>':''}
   <label>${anchor?'':'分工说明'}<textarea id="duty" rows="2" maxlength="1000" placeholder="例如，检查数据一致性和边界条件">${h(m.duty)}</textarea></label>${anchor?'</details>':''}
   <div class="options">${checkEl('enabled',m.enabled,'参与流水线')+checkEl('write',m.write,'允许修改项目文件')}</div>
   <div id="scopeWarning" class="fine"></div>
 </div>`,cancelBtn()+okBtn('save',b?'保存':'添加'));
 ui.autoName=!!m.autoName;ui.style=m.style;sourceForm(existing);roleForm();$('beeName').focus();
 if(anchor){
   ui.anchor=anchor;$('overlay').classList.add('anchored');
   if(anchor.point){
    const ghost=board.ghost=document.createElement('div');
    ghost.className='ghost';ghost.innerHTML=ico('plus',20);
    ghost.style.left=anchor.point[0]+'px';ghost.style.top=anchor.point[1]+'px';
    $('graph').append(ghost);
   }
   alignEditor();$('overlay').querySelector('details')?.addEventListener('toggle',alignEditor);
 }
 if(!b)$('beeName').select();
 $('beeName').addEventListener('input',()=>ui.autoName=!$('beeName').value.trim());
}
function roleForm(){
 const role=$('role').value,p=$('provider').value;
 $('parent').disabled=role==='king'; $('enabled').disabled=role==='king';
 if(role==='king'){$('enabled').checked=true;$('parent').value=''}
 $('write').disabled=role!=='worker'||p==='peer'||textSource(p);
 if($('write').disabled)$('write').checked=false;
 $('scopeWarning').textContent=(role==='king'&&chosenBee.role!=='king'?'原 Supervisor 将改为只读 Worker。':'')+
 (textSource(p)?'可以主控、分析或交付文字，文件操作请分配给有工具的组员。':p==='peer'?'权限由原客户端管理。':!onWindows()&&(p==='gravity'||$('session')?.value&&(!privateCodex()||$('joinCodex')?.checked))?'接入原会话时沿用原客户端权限，只读要求会随分工发送。':
 role==='worker'?(onWindows()?'默认只读。':'专属会话默认只读。')+'允许修改后，Worker 可在共享工作区写入。':'当前角色默认只读。');
 $('avatarPick').innerHTML=btn('style',bee(role==='king'?-1:ui.style),'','avatarBtn','更换蜜蜂配饰');
}
function saveBee(){
 const submit=document.querySelector('#overlay [data-act="save"]');
 if(!submit||submit.disabled)return;
 let b={id:chosenBee.id,name:$('beeName').value.trim(),provider:$('provider').value,role:$('role').value,
   parent:$('parent').value,style:ui.style,duty:$('duty').value.trim(),session:$('session')?.value||'',
   model:$('model')?.value==='*'?$('modelCustom').value.trim():$('model')?.value||'',
   enabled:$('enabled').checked,write:$('write').checked};
 b.autoName=!b.name||(ui.autoName&&b.name===(b.role===chosenBee.role?chosenBee.name:proposedName(b.role,b.id)));
 b.suggestedName=b.autoName;
 if(onWindows()&&(!supportedSource(b.provider)||b.session&&!privateCodex()))return toast('请选择工作台支持的运行端和会话。',true);
 if(!onWindows()&&privateCodex()&&$('joinCodex')?.checked){
  b.joinOriginal=b.session;b.model='';
 }
 if($('model')?.value==='*'&&!b.model){toast('请填写模型 ID',true);return}
 if(onWindows()&&b.provider==='gravity'&&b.model&&!/^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}$/.test(b.model)){
  toast('请填写 agy models 列出的模型 ID。',true);return;
 }
 submit.disabled=true;post('edit',{bee:b,...(ui.anchor?.point?{point:ui.anchor.point}:{})});
}
function beeMenu(t,id){
 const b=find(id);if(!b)return;
 const subscribed=!onWindows()&&b.session&&['codex','gravity'].includes(b.provider);
 const available=subscribed&&(S.providers[b.provider]?.sessions||[]).find(s=>s.id===b.session);
 pop(t,`<div class="popTitle">${h(b.name)}</div>`+
 (!supervised()||b.role==='king'?btn('select',ico('chat')+(supervised()?'向主管提问':'单独沟通'),id):'')+btn('details',ico('info')+'查看详情',id)+
 btn('openBook',ico('book')+'岗位说明',id)+
 (b.role==='king'?btn('openBook',ico('layers')+'模型分工指南','models'):'')+
 btn('edit',ico('sliders')+'编辑成员',id,'','',S.busy)+
 btn('sub',ico('branch')+'添加 Subagent',id,'','',S.busy)+
 (subscribed?btn('observe',ico('broadcast')+(b.observing?'取消观察':'订阅公开动态'),id,'','',b.status==='running'):'')+
 (available&&available.mode!=='仅观察'?btn('requests',ico('send')+(b.requests?'停止接收原会话提问':'接收原会话提问'),id,'','',b.status==='running'):'')+
 (b.replies?btn('resumeMail',ico('inbox')+'回传回复 · '+b.replies,id,'','',!!b.returning):'')+
 (b.role!=='king'?(b.provider==='peer'?'':btn('promote',ico('crown')+'设为 Supervisor',id,'',controlIssue(b),S.busy||!!controlIssue(b)))+
 '<hr>'+btn('remove',ico('trash')+(b.provider==='peer'?'撤销配对':'移除成员'),id,'warning','',S.busy):''),'bee'+id)
}
function team(){
 const primary=S.bees.find(b=>b.role==='king');
 modal('team','蜂群设置',`<div class="pathBox">${ico('folder')}<span>${h(S.root||'未选文件夹')}</span>${btn('choose','打开…','','mini')}</div>
 <div class="linkRow"><b>成员与分工</b>
 ${S.bees.map(b=>`<div class="simpleMember"><span class="miniBee">${art(b,false)}</span><b class="clip">${h(b.name)}</b>${roleTag(b)}<span class="spacer"></span>${b.id===primary?.id?ico('crown'):b.provider==='peer'?'':ib('promote','crown','设为 Supervisor',b.id)}${ib('openBook','book','岗位说明 · '+b.name,b.id)}${ib('edit','edit','设置',b.id)}</div>`).join('')}
 <div class="linkButtons">${btn('add',ico('plus',14)+'添加蜜蜂','','mini')+btn('preset','按已选来源组队','mixed','mini')+(providerKeys().includes('codex')?btn('preset','纯 Codex 模板','codex','mini'):'')}</div></div>
 <div class="linkRow"><div class="line"><b>成员自主转发</b>${btn('trust',S.trust?'关闭 · 余 '+S.remaining+' 次':'允许 6 次','','mini')}</div>
 <p>默认每次相互提问都需确认。开启后组内提问和回传共享 6 次模型调用，换工作间、换模板或重开应用后失效。${onWindows()?'':'插件和原会话主动发起的提问仍需确认。'}</p></div>
 <div class="linkRow"><div class="line"><b>自动派工</b>${btn('openBook',ico('book',14)+'模型分工指南','models','mini','',!S.root)}</div><p>${supervised()?'由主管负责对接，组员执行、验证、起草，主管汇总。':'选择 Supervisor 或 Worker 负责。简单咨询可以直接回答。'}每次最多安排 8 个步骤。点击成员旁的书本编辑岗位说明。下一次任务开始时，负责人会参考指南，成员会收到各自的职责。</p></div>
 <div class="linkRow"><b>整条流水线</b><p>Supervisor 规划，Worker 按分工并行处理，之后 Reviewer 验收，${supervised()?'Liaison 起草，Supervisor 验收并向你交付。':'Liaison 在本窗口交付。'}为防止写入冲突，获准修改的 Worker 依次运行。Subagent 的成果回传给上级。</p>
 <p>模型可以在最终回复中单独写一行 <code>[[to:Reviewer1]] 问题</code>，按名称或成员 ID 提问。${supervised()?'组员只能在组内传递消息。':'<code>[[to:user]] 消息</code> 会发给你。'}${onWindows()?'':'原会话需在成员菜单开启“接收原会话提问”。'}</p></div>`,
 btn('clear','清除面板记录','','warning')+'<div class="spacer"></div>'+okBtn('dismiss','完成'));
}
function details(b){
 const kids=branchRows(b).slice(1);
 modal('detail',b.name,`<div class="line">${roleTag(b)}${status(b)}</div>
 <p>${h(b.duty||'按角色分工')} · ${b.write?'允许修改':'只读分工'}</p>
 <p class="fine">已选模型　${h(labelOf(b))}</p>
 <div class="line"><code>${h(b.id)}</code>${btn('copyID','复制成员 ID',b.id,'mini')}</div>
 ${b.session?`<p class="fine">会话 ${h(b.session)}</p>`:''}
 <p class="fine">${b.parent?'上级 · '+h(title(b.parent))+'　':''}最近用时 ${duration(b)} · ${kids.length} 个 Subagent</p>
 ${kids.map(e=>`<div class="simpleMember" style="padding-left:${e.depth*8}px">${ico('branch',15)}${h(e.b.name)} <small>${e.native?'原生':'自建'}</small>${status(e.b)}</div>`).join('')}
 <div id="detailUsage" data-member="${h(b.id)}">${usageRow(b)}</div><p class="break">${h(b.summary)}</p>`,
 btn('openBook',ico('book',14)+'岗位说明',b.id,'soft')+btn('sub','添加 Subagent',b.id,'soft','',S.busy)+btn('edit','成员设置',b.id,'primary','',S.busy));
}
function send(){
 let text=$('prompt').value.trim(),target=ui.target;
 if(!text||$('send').disabled)return;
 const dispatch=(delegate,flow)=>{
  sending={target,value:$('prompt').value,follow:delegate?.follow||flow?.follow};
  ui.progress=String(Date.now());post('send',{text,target,token:ui.progress,interrupt:true,...(delegate?{delegate}:flow?{flow}:{})});sendState();
 };
 if(isAuto())confirmDispatch(dispatch);
 else if(target==='flow'){
  const nodes=S.bees.filter(b=>b.enabled&&!privateExclusion(b)),bad=nodes.filter(b=>b.provider!=='peer'&&!S.providers[b.provider]?.available);
  const owner=supervisor();
  const issue=owner&&(privateRoom()||onWindows()&&owner.sourceDisabled)&&controlIssue(owner);
  if(issue)return toast(issue+'，请先更换主控。',true);
  if(supervised()&&!nodes.some(b=>['worker','review'].includes(b.role)))return toast('请启用可参与的 Worker 或 Reviewer，或直接向主管提问。',true);
  if(bad.length){connections();toast(onWindows()?'有参与成员尚未连接。请检查相应运行端，或在成员设置中取消参与。':'有参与成员尚未连接。可完成绑定，或在成员设置中取消参与。',true);return}
  confirmPipeline(nodes,dispatch);
 }else if(!onWindows()&&find(target)?.session&&find(target)?.attached){
   confirmDo('发到已绑定的原会话？','<p>沿用该客户端的权限和会话历史。若对方忙碌，消息可能在下一轮到达。</p>',dispatch,'发送');
 }else dispatch();
}


function switchDraft(next){
 if(next===ui.target)return;
 if($('prompt').value)drafts.set(ui.target,$('prompt').value);else drafts.delete(ui.target);
 ui.target=next;$('prompt').value=drafts.get(next)||'';
}
function restoreFailed(id){
 const m=S.messages.find(x=>x.id===id);
 if(!m||m.from!=='user'||!find(m.to)||!['异常','未发送','中断，未重发'].includes(m.delivery))return;
 if(m.text.length>$('prompt').maxLength){toast('消息较长，请使用复制按钮分段编辑。',true);return}
 selectMember(m.to);
 const box=$('prompt');
 if(box.value&&box.value!==m.text){
  toast('已有草稿，未覆盖。可以复制原消息后自行合并。',true);box.focus();return;
 }
 box.value=m.text;sendState();box.focus();toast('已放回草稿，请确认后再发送');
}
function selectMember(id=''){
 ui.hidePanel=false;switchDraft(supervised()&&id!==supervisor()?.id?'flow':id||'flow');ui.selected=id;ui.autoChat=true;ui.right='chat';ui.unread=0;render();
}
function runInfo(id){
 const r=S.runs.find(x=>x.id===id);
 if(!r)return;
 const participants=Object.entries(r.participants||{});
 const answers=S.messages.filter(m=>m.run===id);
 const active=new Set([...$('modalContent').querySelectorAll('details[open]')].map(el=>el.dataset.key));
 const view=$('modalContent'),top=view.scrollTop;
 const outline=r.mode==='auto'?stepOutline(r,answers,active):participants.map(([key,p])=>{
   const reply=answers.find(m=>m.from===key)?.text;
   return `<details data-key="${h(key)}" ${active.has(key)?'open':''}><summary><span class="runStep">
     <b class="clip">${h(p.name)}</b>${roleTag(p)}<span class="spacer"></span>
     <small>${duration(p)}</small>${status(p)}</span></summary>
     <p class="fine">${h(aliases[p.provider])}${p.parent?' · 上级 '+h(r.participants[p.parent]?.name):''}</p>
     ${p.assignment?`<pre class="assignment">${h(p.assignment)}</pre>`:''}
     ${messageMarkdown(reply||p.note||(p.status==='running'?find(key)?.summary||'正在处理':states[p.status]))}</details>`;
 }).join('');
 const chain=groupedRuns().get(r.thread||r.id)||[];
 const turns=chain.length<2?'':`<div class="turnTabs">${[...chain].reverse().map((turn,i)=>
  btn('run','第 '+(i+1)+' 轮',turn.id,turn.id===id?'mini chosen':'mini',turn.text.slice(0,200))).join('')}</div>`;
 dom('modalContent',`${turns}<div class="line">${status(r)}<span>${duration(r)} · ${r.done}/${r.total}${r.mode==='auto'?' 轮调用':''}</span></div>
 ${messageMarkdown(r.text)}${meter(100*r.done/r.total)}${taskEvidence(r,true)}
 <div class="runSteps">${outline}</div>
 ${r.changes?.length?`<details data-key="files" ${active.has('files')?'open':''}><summary>期间观察到的文件变更 · ${r.changes.length}</summary>
   <p class="fine">包含同时发生的手动修改，最多保留最近 80 项。</p><pre>${h(r.changes.join('\n'))}</pre></details>`:''}
 <h3>${r.blocker?'阻塞说明':r.status==='done'?'交付结果':'任务状态'}</h3>
 ${messageMarkdown(answers.filter(m=>m.stage==='final').map(m=>m.text).join('\n\n')||r.summary||stages[r.stage]||'处理中…')}
 ${participants.length?'':answers.map(m=>`<details data-key="${h(m.id)}"><summary>${h(m.name)} · ${at(m.at)}</summary>${messageMarkdown(m.text)}</details>`).join('')}`);
 view.scrollTop=top;
}
const taskActions={
 showUpdates,
 openBook:(_,id)=>openBook(id),editBook:editBook,saveBook:saveBook,
 cancelBook:cancelBook,revealBook:()=>post('revealBook',{id:currentBook.id}),
 sidebar:()=>{ui.hidePanel=!ui.hidePanel;header();if(!ui.hidePanel)rightPanel()},
 toggleQuota:()=>post('toggleQuota'),
 refreshBalance:()=>{if(dshBalance().canRefresh)post('discover',{provider:'dsh'})},
 metricsMenu:metricsMenu,metricsMode:(_,mode)=>setMetrics(mode),
 metricsContent:(_,content)=>setMetrics(S.metricsMode==='hidden'?'open':S.metricsMode,content),
 metricsDetail:(_,key)=>metricsDetail(key),
 workspace:t=>pop(t,`<div class="popTitle">${h(pathName(S.root))}</div>`+
     btn('reveal',ico('folder')+'在'+fileManager()+'中打开')+btn('feed',ico('flow')+'查看流转','flow')+
     (!S.fs&&!S.fsPending?btn('retryWatch',ico('retry')+'重新连接文件事件'):'')+
     btn('feed',ico('file')+'文件变更','files')+btn('choose',ico('folderadd')+'切换工作间…','','','',S.busy),'workspace'),
 retryWatch:()=>post('retryWatch'),
 transfer:(t,id)=>transferInfo(id),replay:(t,id)=>replayStep(id),arrange:arrangeBoard,undo:undoMove,
 trace:(t,id)=>fileTrace(id),playFile:(t,id)=>playSequence('path',id),
 playRun:(t,id)=>playSequence('run',id),stopPlay:()=>stopPlayback(),nextPlay:()=>playIndex(1),prevPlay:()=>playIndex(-1),
 folders:t=>pop(t,btn('choose',ico('folderadd')+'打开文件夹…')+(S.root?btn('reuse',ico('branch')+'将蜂群用于新文件夹…','','','',S.busy)+btn('reveal',ico('folder')+'在'+fileManager()+'中显示'):'')+
  (S.recent?.length?'<hr><div class="popTitle">最近打开</div>'+S.recent.map((p,i)=>btn('recent',ico('folder')+`<span class="clip">${h(pathName(p))}</span>`+(S.root===p?ico('check',14):''),i,'',p)).join(''):''),'folders'),
 choose:()=>{dismiss();post('choose')},reuse:()=>{dismiss();post('choose',{clone:true})},recent:(t,i)=>post('recent',{path:S.recent[i]}),reveal:(t,path)=>post('reveal',{path}),
 theme:t=>pop(t,[['system','contrast','跟随系统'],['light','sun','浅色'],['dark','moon','深色']].map(([v,i,n])=>btn('setTheme',ico(i)+n+(S.theme===v?ico('check',14):''),v)).join(''),'theme'),
 setTheme:(t,value)=>post('theme',{value}),pin:()=>post('pin'),preferences:(_,tab)=>openPreferences(tab),sources:()=>openSources(false),links:connections,team,discover:()=>post('discover'),
 configure:(t,x)=>{
   const [provider,option]=x.split('|'),a=S.providers[provider]?.actions?.find(q=>q.id===option);
   if(!a)return;
   confirmDo(a.label+'？',`<p class="break">${h(S.root)}</p><p>${h(a.warning)}</p>`,()=>{post('configure',{provider,option});if(option!=='refresh_limits')connections()});
 },
 newProvider:(t,p)=>editor('','',p), attachSession:(t,p)=>editor('','',p,true),
 add:()=>openBee(),
 style:()=>{ui.style=(ui.style+1)%6;roleForm()},
 opusVersion:chooseOpus,bindCodex:(_,id)=>openCodexBinding(id),restoreFailed:(_,id)=>restoreFailed(id),
 save:saveBee,edit:(t,id)=>editor(id),sub:(t,id)=>openBee({},id),details:(t,id)=>details(find(id)),
 remove:(t,id)=>confirmDo('移除'+title(id)+'？',onWindows()?'<p>Subagent 会成为独立成员，项目文件会保留。</p>':'<p>Subagent 会成为独立成员。不会删除原客户端会话或项目文件。外部成员的配对会立即失效。</p>',()=>post('remove',{id}),'移除',true),
 observe:(t,id)=>post('observe',{id,on:!find(id).observing}),
 requests:(t,id)=>find(id).requests?post('observe',{id,on:true,requests:false}):confirmDo('接收原会话的提问？',
  `<p>将订阅 ${h(title(id))} 的公开动态。此后，原会话的最终回复中，独占一行的 <code>[[to:Bee1]] 问题</code> 可向本组提问。每次转发由你确认，关闭订阅或切换项目后失效。</p>`,
  ()=>post('observe',{id,on:true,requests:true}),'接收提问'),
 resumeMail:(t,id)=>confirmDo('回传给 '+title(id)+'？',
  '<p>将保留的回复交给这位成员，请它继续原任务。这会使用一次模型调用。也可以等到下次向它发送消息时一并传递。</p>',
  ()=>post('resumeMail',{id}),'立即回传'),
 copyJoin:()=>{
  let text='请调用 swarm_join，以 '+proposedName('worker')+' 加入 The Hivemind。目标工作间为 '+S.root+'。如果当前 Cage 项目就是该目录，省略 project。如果当前项目是它的上级目录，五个蜂群工具都要传入相对路径 project。请用 swarm_roster 确认名单，然后用 swarm_receive 等一次消息。收到任务后，用 swarm_send 回复原发送者，replyTo 填入原消息 id。不要定时检查文件或循环调用接收工具。';
  post('copy',{text});toast('接入说明已复制，请粘贴到 Cage 对话中');
 },
 copyID:(t,id)=>{post('copy',{text:id});toast('成员 ID 已复制')},
 preset:(t,value)=>confirmDo('用模板替换现有成员？',onWindows()?'<p>成员关系与专属会话关联将被替换，保留历史消息。模板默认只读。</p>':'<p>成员关系与本面板的会话关联将被替换。保留历史消息，原客户端会话不会被删除。模板默认只读。</p>',()=>post('preset',{mixed:value==='mixed'}),'应用模板'),
 clear:()=>confirmDo('清除当前工作间的面板记录？',onWindows()?'<p>清除本地消息、用量、任务历史和动态。保留项目文件。</p>':'<p>清除本地消息、用量、任务历史和动态。不会清除原客户端记录、配对或项目文件。</p>',()=>post('clear'),'清除',true),
 trust:()=>S.trust?(post('trust',{on:false}),dismiss()):confirmDo('允许组内自主转发 6 次？','<p>提问和自动回传各计一次，最多再调用 6 次模型。消息会连同相关成员信息交给接收方。仅在任务内容和成员都可信时开启。</p>',()=>post('trust',{on:true,roundTrips:true}),'允许 6 次'),
 mode:(t,v)=>{if(v!=='graph')stopPlayback(false);ui.mode=v;render()},select:(t,id)=>selectMember(id),unselect:()=>selectMember(),beeMenu,
 zoomOut:()=>zoomBy(1/1.16),zoomIn:()=>zoomBy(1.16),
 resetZoom:()=>{ui.fit=false;ui.scale=1;ui.x=ui.y=0;positionGraph()},
 fit:()=>{ui.x=ui.y=0;ui.fit=true;positionGraph()},
 foldChild:(t,id)=>{ui.childClosed.has(id)?ui.childClosed.delete(id):ui.childClosed.add(id);graph()},
 child:(t,i)=>{let c=S.children[i];if(!c)return;modal('child',c.name,`<div class="line">${chip('Native Subagent')}${status(c)}</div>
 <p>来自 ${h(title(c.owner))} · ${at(c.at,true)}</p>${c.sourceName?`<p class="fine">原会话名称 · ${h(c.sourceName)}</p>`:''}<pre>${h(c.text||'等待更多公开进度')}</pre><p class="fine">由原客户端创建。请在上级成员中追加消息。</p>`)},
 feed:(t,v)=>{ui.feed=v;ui.folded=false;headerFeed();$('rows').scrollTop=0},
 fold:()=>{ui.folded=!ui.folded;headerFeed()},
 preview:(t,i)=>post('preview',{path:S.files[i].path}),
 event:(t,id)=>{let e=S.events.find(q=>q.id===id); if(!e)return;modal('event',e.text,
 `<p class="fine">${h(e.bee?title(e.bee):'工作间')} · ${at(e.at,true)}</p><pre>${h(e.detail||e.text)}</pre>`)},
 run:(t,id)=>{
  if(!S.runs.some(x=>x.id===id))return;
  ui.run=id;modal('run','任务详情','',btn('retry','填入原目标',id,'soft')+
   (!S.busy&&S.transfers?.some(e=>e.run===id)?btn('playRun',ico('start',14)+'回放流转',id,'soft'):'')+
   (!S.busy?btn('follow',ico('chat',14)+'接着追问',id,'primary'):''),true);runInfo(id)
 },
 retry:(t,id)=>{
  const r=S.runs.find(x=>x.id===id);if(!r)return;
  dismiss();setDispatchMode(r.mode==='auto'?'auto':'full',r.leader);
  if($('prompt').value&&$('prompt').value!==r.text){toast('已有草稿，未覆盖。');return}
  $('prompt').value=r.text;sendState();$('prompt').focus()
 },
 pause:()=>post('pause'),stop:()=>confirmDo('停止派工？',onWindows()?'<p>取消本机任务和等待，保留已发生的文件变更。</p>':'<p>取消本机任务和等待。已由原客户端接收的任务可能仍在执行，文件变更会保留。</p>',()=>post('stop'),'停止',true),
 right:(t,v)=>{ui.right=v;ui.allUsage=false;if(v==='chat')ui.unread=0;rightPanel();$('meters').scrollTop=0},
 allow:(t,id)=>post('approve',{id,allow:true}),deny:(t,id)=>post('approve',{id,allow:false}),
 message:(t,id)=>{let m=S.messages.find(x=>x.id===id);if(m)modal('message',m.name,messageMarkdown(m.text),btn('copyMsg','复制消息',id,'soft'),true)},
 copyMsg:(t,id)=>{post('copy',{text:S.messages.find(x=>x.id===id)?.text||''});toast('消息已复制')},
 targets:recipientMenu,leaders:leaderMenu,promote:(_,id)=>changeSupervisor(id),foldChat:toggleConversation,
 jumpThread:(_,id)=>locateExchange(id),jumpResult:(_,id)=>locateExchange(id,true),
 lead:(_,id)=>setDispatchMode('auto',id,conversation.follow),leadDirect:(_,id)=>setDispatchMode('auto',id),
 dispatchMode:(_,mode)=>setDispatchMode(mode,'',conversation.follow),follow:(_,id)=>followGoal(id),
 endFollow:()=>{conversation.follow='';composeRecipient(find(ui.target));$('prompt').focus()},
 attach:t=>S.files.length?pop(t,'<div class="popTitle">插入相对路径</div>'+S.files.map(f=>btn('filePath',ico('file')+`<span class="clip">${h(f.path)}</span>`+(f.historical?chip('历史'):''),f.path,'',f.path)).join(''),'attach'):toast('目前没有变更的文件。也可以直接输入项目内的相对路径。'),
 filePath:(t,path)=>{if(!S.files.some(f=>f.path===path))return toast('路径已更新，请重新选择。');const el=$('prompt');el.setRangeText('“'+path+'” ',el.selectionStart,el.selectionEnd,'end');el.focus();sendState()},
 draft:(t,text)=>{$('prompt').value=text;sendState();$('prompt').focus()},send,
 dismiss,confirmed:()=>{const fn=confirmAction;dismiss();fn?.()}
};
let drag=null,skipClick=false;
document.addEventListener('click',e=>{
 if(skipClick&&e.detail>0){skipClick=false;return}
 const t=e.target.closest('[data-act]');
 if(!t){if(e.target===$('overlay')&&ui.dialog!=='fatal')dismiss();return}
 const a=t.dataset.act;
 if(!['folders','theme','beeMenu','targets','leaders','attach','workspace','metricsMenu'].includes(a))closePop();
 taskActions[a]?.(t,t.dataset.id);
});
document.addEventListener('change',e=>{
 if(!ui.dialog)return;
 switch(e.target.id){
 case 'provider': sourceForm();roleForm();break;
 case 'role':
   if(ui.autoName)$('beeName').value=$('role').value===chosenBee.role?chosenBee.name:proposedName($('role').value,chosenBee.id);
   roleForm();break;
 case 'session': refreshModels(true);roleForm();break;
 case 'joinCodex':case 'model': modelForm();roleForm();break;
 }
 alignEditor();
});
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'&&board.gesture){e.preventDefault();stopGesture(true);return}
 if(e.key==='Escape'&&flights.replay&&!ui.dialog&&!ui.pop){e.preventDefault();stopPlayback();return}
 if(commandKey(e)&&e.key.toLowerCase()==='z'&&!ui.dialog&&e.target.closest('#canvas')&&board.history.length){e.preventDefault();undoMove();return}
 if(e.key==='Escape'){if(ui.pop)closePop();else if(ui.dialog&&ui.dialog!=='fatal')dismiss();else if(ui.selected&&!ui.dialog)selectMember();return}
 if(!e.isComposing&&e.key==='Enter'&&commandKey(e)){
  if(ui.dialog==='edit')saveBee();else if(ui.dialog==='book'&&$('bookText'))saveBook();else if(!ui.dialog&&ui.right==='chat')send();
  e.preventDefault();
 }
 if(e.key==='Tab'&&ui.dialog){
   const q=[...$('overlay').querySelectorAll('button,input,textarea,select,summary')].filter(el=>!el.disabled&&el.offsetWidth);
   if(e.shiftKey&&e.target===q[0]){q.at(-1)?.focus();e.preventDefault()}
   if(!e.shiftKey&&e.target===q.at(-1)){q[0]?.focus();e.preventDefault()}
 }
 if(!onWindows()&&!ui.dialog&&e.key.toLowerCase()==='n'&&e.metaKey&&!S.busy){e.preventDefault();taskActions.add()}
 if(e.target===$('view')&&e.key.startsWith('Arrow')){
  e.preventDefault();
  manualCamera();
  ui.x+=e.key==='ArrowLeft'?50:e.key==='ArrowRight'?-50:0;
  ui.y+=e.key==='ArrowUp'?50:e.key==='ArrowDown'?-50:0;
  positionGraph();
 }
 if(e.target===$('resize')&&['ArrowUp','ArrowDown'].includes(e.key)){sizeFeed($('feed').offsetHeight+(e.key==='ArrowUp'?20:-20));e.preventDefault()}
});
function sizeFeed(height){
 ui.folded=false;$('layout').classList.remove('folded');
 $('layout').style.setProperty('--feedH',Math.round(Math.max(116,Math.min(height,window.innerHeight*.55)))+'px');
}
document.addEventListener('pointerdown',e=>{
 skipClick=false;
 if(ui.pop&&!e.target.closest('#popover')&&!e.target.closest('[data-act="folders"],[data-act="theme"],[data-act="targets"],[data-act="leaders"],[data-act="beeMenu"],[data-act="attach"],[data-act="metricsMenu"]'))closePop();
 if(e.button!==0||e.target.closest('button'))return;
 let v=e.target.closest('#resize');if(!v)return;
 try{v.setPointerCapture(e.pointerId)}catch{}
 drag={v,y:e.clientY,height:$('feed').offsetHeight};v.classList.add('dragging');
});
document.addEventListener('pointermove',e=>{
 if(!drag)return;
 sizeFeed(drag.height+drag.y-e.clientY);
});
function endDrag(){drag?.v.classList.remove('dragging');drag=null}
document.addEventListener('pointerup',endDrag);document.addEventListener('pointercancel',endDrag);
$('prompt').addEventListener('input',sendState);
window.addEventListener('resize',alignEditor);
const motionEnvironment={active:null,lowPower:false};
function syncMotion(){
 // A focused WebKit document can be covered by another app. AppKit knows the
 // actual window's occlusion; use the web events until the first native report.
 const {active,lowPower}=motionEnvironment;
 const paused=active===null?document.hidden||!document.hasFocus():!active;
 document.documentElement.classList.toggle('motionPaused',paused);
 document.documentElement.classList.toggle('lowPower',lowPower);
 syncFlightClock(paused,lowPower||reducedMotion.matches);
}
window.setMotionEnvironment=({active,lowPower})=>{
 if(typeof active==='boolean')motionEnvironment.active=active;
 if(typeof lowPower==='boolean')motionEnvironment.lowPower=lowPower;
 syncMotion();
};
reducedMotion.addEventListener('change',syncMotion);
document.addEventListener('visibilitychange',syncMotion);
window.addEventListener('blur',syncMotion);
window.addEventListener('focus',syncMotion);
syncMotion();
platformLabels();
bindCanvas();
$('brandIcon').innerHTML=bee(-1);$('attach').innerHTML=ico('file',16);
post('ready');
