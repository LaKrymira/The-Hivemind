'use strict';
const post = (action,params={})=>window.webkit.messageHandlers.swarm.postMessage({action,root:S.root,...params});
let toastTimer=0,lastFocus=null,confirmAction=null,chosenBee=null;
const systemTheme=matchMedia('(prefers-color-scheme:dark)');
function applyTheme(){
 document.documentElement.dataset.theme=!S.theme||S.theme==='system'?(systemTheme.matches?'dark':'light'):S.theme;
}
systemTheme.addEventListener('change',applyTheme);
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
 case 'connectionResult':testLinksUI.receive(packet);return;
 // Windows handles these accelerators in the host, including when the web view has focus.
 case 'addBee':
   if(onWindows()&&!ui.dialog&&!ui.pop&&!S.busy&&!S.configuring&&!board.gesture&&!flights.replay)openBee();
   return;
 case 'zoomBoard':
   if(!onWindows()||ui.dialog||ui.pop||ui.mode!=='graph'||board.gesture)return;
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
 case 'supervisorSkill':
   if(ui.dialog==='team')modal('supervisorSkill','主管技能',
    '<p class="fine">主管从第一次派工开始自动使用。模型指南与个人岗位说明可在蜂群设置里单独编辑。</p>'+messageMarkdown(packet.body),
    btn('team','返回蜂群设置','','soft')+okBtn('dismiss','完成'),true);
   return;
 case 'historyPreview':
   if(ui.dialog!=='team'||S.root!==packet.root)return;
   if(!packet.messages)return toast('没有可精简的内部记录。未完成或待核实的任务将保留。');
   const storage=packet.bytes>=1048576?(packet.bytes/1048576).toFixed(2)+' MB':(packet.bytes/1024).toFixed(1)+' KB';
   confirmDo('精简当前工作间的内部记录？',
    `<p>将移除 ${h(packet.messages)} 条已交付或已回传的内部消息，涉及 ${h(packet.runs)} 个已结束任务。预计节省 ${storage}。</p>
    <p>保留你的目标、最终答复、分工和操作回执。不会更改项目文件或原客户端历史。内部正文移除后无法恢复。</p>`,
    ()=>{if(S.root===packet.root)post('trimHistory',{revision:packet.revision})},'精简记录',true);
   return;
 case 'handbook':showBook(packet);return;
 case 'stream':updateStream(packet);return;
 case 'fatal':
   modal('fatal','无法打开工作间',`<p class="errorText">${h(packet.text)}</p>`);return;
 case 'showProject':
   if(ui.dialog)return toast('请先完成当前操作');
   selectMember();
   return;
 case 'batchReturned':
   if(packet.root===S.root)toast('已退回本批。可以补充要求后再派工。');
   return;
 case 'showQuota':
   ui.hidePanel=false;ui.right='quota';render();$('meters').scrollTop=0;return;
 case 'notice':
   if(packet.request==='testConnections'){testLinksUI.receive(packet);return}
   if(packet.request==='saveBook'||packet.request==='handbook')bookProblem(packet);
   if(packet.request==='layout'){board.pending=null;absorbPositions(S);graph()}
   const blocked=packet.request==='send'&&packet.root===S.root&&drafts.preflight(packet);
   if(packet.request==='send'&&!drafts.finish(packet,false))return;
   if(packet.request==='edit')document.querySelector('#overlay [data-act="save"]')?.removeAttribute('disabled');
   if($('send'))sendState();
   if(blocked&&!ui.dialog){
    testLinksUI.open(blocked);return;
   }
   if(packet.request==='configure'&&ui.right!=='quota')connections();
   toast(packet.text,packet.error);return;
 case 'submitted':
   if(drafts.finish(packet,true)){sendState();ui.autoChat=true}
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
   const router=$('role')?.value==='router'||find(packet.id)?.role==='router';
   dismiss();switchDraft(supervised()||router?'flow':packet.id);ui.selected=packet.id;ui.right='chat';ui.autoChat=true;
   if(find(packet.id))render();
   toast('已保存成员');return;
 case 'state':
   if(onWindows()){
    // A restored desktop snapshot must never offer pairing or attach a desktop session.
    packet={...packet,approvals:packet.approvals.filter(a=>a.type!=='join'),
     bees:packet.bees.map(b=>supportedSource(b.provider)&&!b.attached?b:{...b,sourceDisabled:true})};
   }
   const draftChange=drafts.prepare(packet);
   if(S.root!==packet.root){
     testLinksUI.reset();
     dismiss();resetBoard();ui.target='flow';ui.selected='';ui.scale=1;ui.x=ui.y=0;ui.right='chat';ui.feed='events';ui.autoChat=true;
     clearTimeout(toastTimer);$('toast').hidden=true;$('toast').textContent='';
     resetConversation(packet.preferences);clearBooks();ui.childClosed.clear();ui.progress='';ui.fit=true;ui.unread=0;
   }
   if(ui.right!=='chat'&&S.root===packet.root&&S.messages.at(-1)?.id!==packet.messages.at(-1)?.id){
     const previous=new Set(S.messages.map(m=>m.id));
     ui.unread+=packet.messages.filter(m=>m.to==='user'&&m.from!=='user'&&!m.internal&&m.stage!=='work'&&!previous.has(m.id)).length;
   }
   if(!S.busy&&packet.busy&&ui.mode==='graph'&&!ui.folded&&ui.feed==='events')ui.feed='flow';
   S=packet;absorbPositions(packet);applyPreferences(S.preferences);refreshAppUpdate();
   if(conversation.follow&&!S.runs.some(r=>r.id===conversation.follow))conversation.follow='';
   if(!canLead(find(conversation.leader)))conversation.leader='';
   drafts.resume(draftChange);
   if(flights.replay&&(S.busy||S.approvals.length))stopPlayback(false);
   if(S.approvals.length)ui.hidePanel=false;
   if(!find(ui.selected))ui.selected='';
   if(S.approvals.some(a=>a.type==='join')&&['links','connectionTest'].includes(ui.dialog))dismiss();
   applyTheme();
   render();refreshModels();showTransfers();ui.seen=true;
   if(ui.dialog==='connectionTest')testLinksUI.refresh();
   if(ui.dialog==='event')refreshEventMeter();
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
let popTrigger=null,actionTrigger=null;
// A state update can replace the opening button while a dialog is visible.
const focusOrigin=node=>({node,region:node?.closest('[id]')?.id});
function focusBack(origin){
 let trigger=origin?.node;
 if(!trigger||trigger===document.body)return;
 if(!trigger.isConnected&&origin.region){
  const region=$(origin.region),{act,id}=trigger.dataset;
  trigger=trigger.id?region:[...(region?.querySelectorAll('[data-act]')||[])].find(t=>t.dataset.act===act&&t.dataset.id===id);
 }
 if(!trigger?.isConnected||trigger.disabled||!trigger.getClientRects().length)trigger=$('folder');
 trigger.focus({preventScroll:true});
}
function closePop(restore=true){
 if(!ui.pop)return;
 const menu=$('popover'),trigger=popTrigger;
 menu.getAnimations().forEach(a=>a.cancel());
 menu.hidden=true;ui.pop='';popTrigger=null;
 if(trigger.node.getAttribute('aria-controls')==='popover')trigger.node.setAttribute('aria-expanded','false');
 if(restore)focusBack(trigger);
}
function dismiss(){
 $('links').setAttribute('aria-expanded','false');
 if(ui.dialog==='connectionTest')testLinksUI.reset();
 if(ui.dialog==='sources'&&S.preferences?.needsSetup)return;
 if(ui.dialog==='book')cacheBookDraft();
 closePop();
 if(ui.dialog){
  clearAnchor();
  $('overlay').hidden=true;$('overlay').innerHTML='';$('layout').inert=false;$('instruments').inert=false;document.querySelector('.bar').inert=false;
  ui.dialog='';confirmAction=null;
  focusBack(lastFocus);lastFocus=null;
 }
}
function pop(trigger,body,key){
 if(key===ui.pop){closePop();return}
 closePop(false);
 const elem=$('popover'),r=trigger.getBoundingClientRect();
 elem.innerHTML=body;elem.hidden=false;ui.pop=key;popTrigger=focusOrigin(trigger);
 // The metrics switch already describes the visibility of the instruments bar.
 if(!trigger.hasAttribute('aria-controls')||trigger.getAttribute('aria-controls')==='popover'){
  trigger.setAttribute('aria-haspopup','menu');trigger.setAttribute('aria-controls','popover');trigger.setAttribute('aria-expanded','true');
 }
 elem.setAttribute('role','menu');
 elem.setAttribute('aria-label',trigger.getAttribute('aria-label')||trigger.title||trigger.textContent.trim());
 elem.tabIndex=-1;
 for(const item of elem.querySelectorAll('button')){item.setAttribute('role','menuitem');item.tabIndex=-1}
 const {width:w,height:hh}=elem.getBoundingClientRect(),scale=w/elem.offsetWidth||1;
 let left=Math.max(10,Math.min(innerWidth-w-10,r.left+r.width/2-w/2));
 let up=r.bottom+hh+9>innerHeight&&r.top>hh+8;
 elem.style.left=left/scale+'px';elem.style.top=Math.max(8,Math.min(innerHeight-hh-8,up?r.top-hh-6:r.bottom+6))/scale+'px';
 elem.style.transformOrigin=`${(r.left+r.width/2-left)/scale}px ${up?'bottom':'top'}`;
 elem.scrollTop=0;(elem.querySelector('button:enabled')||elem).focus();
 if(!matchMedia('(prefers-reduced-motion:reduce)').matches)elem.animate([{transform:'scale(.96)',opacity:0},{transform:'scale(1)',opacity:1}],{duration:145,easing:'cubic-bezier(.23,1,.32,1)'});
}
function modal(key,title,body,foot='',wide=false){
 $('links').setAttribute('aria-expanded',String(key==='links'));
 if(ui.dialog==='connectionTest'&&key!=='connectionTest')testLinksUI.reset();
 closePop();
 if(!ui.dialog)lastFocus=actionTrigger||focusOrigin(document.activeElement);
 ui.dialog=key;confirmAction=null;
 clearAnchor();
 const host=$('overlay');
 $('layout').inert=true;$('instruments').inert=true;document.querySelector('.bar').inert=true;
 host.innerHTML=`<div class="modal ${wide?'wide':''}" role="dialog" aria-modal="true" aria-labelledby="dialogTitle">
 <div class="modalHead"><h2 id="dialogTitle">${h(title)}</h2>${key!=='fatal'?ib('dismiss','close','关闭'):''}</div>
 <div id="modalContent" tabindex="-1">${body}</div>${foot?'<div class="modalFoot">'+foot+'</div>':''}</div>`;
 host.hidden=false;
 const initial=key==='confirm'?'.modalFoot [data-act="dismiss"]':'#modalContent :is(input[type=text],input:not([type]),textarea,[role="tab"][aria-selected="true"],[data-source]):enabled';
 (host.querySelector(initial)||host.querySelector('.modalHead button')||$('modalContent')).focus({preventScroll:true});
}
function confirmDo(label,body,action,accept='确认',warning=false){
 modal('confirm',label,body,cancelBtn()+btn('confirmed',h(accept),'',warning?'danger':'primary'));confirmAction=action;
}
function connections(){
 if(S.preferences?.needsSetup)return openSources(true);
 const disabled=!S.root||S.busy||S.configuring;
 modal('links','连接 Agent','',btn('sources','选择接入的 Agent','','soft','',S.busy||S.configuring)+
  btn('testLinks','测试连接','','soft','仅验证连接，不发送任务',disabled)+
  btn('repairLinks',ico('retry',15)+'一键检查并修复','','soft','一键检查并修复 · 不发送任务，不更改权限',disabled)+
  okBtn('dismiss','完成'),true);
 connectionContent();
}
function desktopAccess(){
 if(onWindows()||!S.root||!providerKeys().includes('cage'))return '';
 const d=desktopState(),info=S.providers.cage||{},project=info.desktopProject;
 const code=codeLabel(info);
 const codeNote=codeState(info)==='ready'?(info.mounted===false||info.mountPending?'目录待确认':
   !info.shared?'当前目录未共享':info.available?'可独立派工，无需唤醒 Desktop':'派工状态待检查'):
   codeState(info)==='signed_out'?'仅无人值守派工需要登录':'请检查 Cage 默认账号';
 const instruction=privateRoom()?'临时协作已暂停外部对话。':!S.relay?'本机消息通道未启动。':
  !info.shared?'先检查项目共享范围。':project?.state==='switch'?'此工作间不在 Cage 的活动项目中。请切换到对应的共享项目。':
  !project||project.state!=='ready'?'在 Cage 中选择对应的项目，再点「测试连接」。':
  info.mountPending||info.mounted===false?'请先在「测试连接」中核对目录访问。':
  info.bridge!=='loaded'?'在 Cage 的插件页启用 The Hivemind 并重新加载。':
  !d.signed?(info.desktopAccount==='signed_out'?'要使用已有对话，请在 Cage 中打开并登录 Claude Desktop。':'请在 Cage 中核对 Desktop 账号状态。'):
  S.cageDesktop!=='awake'?(info.available?'只有使用现有桌面对话时才需要打开 Desktop。':'在 Cage 内打开 Claude Desktop，等窗口出现后重新测试。'):
  d.listening?'正在等待新消息。接收结束后会保留配对。':
  d.prepared?'在已登录的桌面对话首次使用时自动接入，无需逐项目确认。':
  d.paired?'配对已保留。在原对话接收一次即可等待下一条消息。':
  d.suspended?(d.auto?'请重新测试自动接入。':'可重新开启自动接入。')+'若要手动接入，请先在原 Desktop 成员设置里点「撤销配对」。':
  info.desktopLink==='revoked'?'此工作间已撤销配对。重新配对需要你确认。':
  info.desktopLink==='conflict'?'发现旧的配对记录。核对后可手动重新配对。':
  d.auto?'自动接入未就绪。请核对消息桥版本，或手动配对。':'首次手动配对需要在本窗口确认。';
 const repair=['revoked','conflict'].includes(info.desktopLink);
 const action=d.usable&&!d.listening&&!d.suspended?btn('copyJoin',ico('copy',13)+(repair?'复制重新配对说明':d.prepared||d.paired?'复制接收指令':'复制 Desktop 接入说明'),
   '','mini desktopCopy','',S.configuring||!!info.loading):'';
 const guide=d.usable&&!d.suspended?'<details class="testChat" data-connection-fold="desktop">'+connectionSummary('在 Claude Desktop 中使用')+
   '<p>将指令粘贴到 Cage 内的目标对话。需要时从输入框的「+」或「/」找到 computer → swarm-bridge。'+
   (d.prepared||d.paired?'用 swarm_roster 核对工作间。':'首次调用 swarm_join 后，请在工作台核对配对申请。')+
   (d.relative?'指令含工作间相对路径。':'')+'</p>'+
   '<p>swarm_receive 等待一次新消息。默认只收发消息，在成员设置里勾选参与后，主管才能在接收期间交给它普通任务。空闲对话不会被唤醒。</p></details>':'';
 return '<div class="desktopAccess"><div class="line desktopInfo">'+dot(d.connected?'done':d.kind)+
   '<b>Claude Desktop '+h(d.signed?d.account:d.title)+'</b><span>'+h(d.signed?d.title:d.account)+'</span>'+
   (info.bridge==='loaded'?'':'<span>'+h(d.plugin)+'</span>')+'<span class="spacer"></span><strong>'+h(d.link)+'</strong></div>'+
   '<p>'+h(instruction)+'</p><div class="linkButtons">'+action+
   btn('sources',d.auto?'管理自动接入':'设置自动接入','','textBtn','',S.busy||S.configuring)+'</div>'+guide+
   '<div class="desktopCode">Claude Code '+h(code)+' · '+h(codeNote)+'</div></div>';
}
function copyDesktopInstruction(){
 const d=desktopState(),info=S.providers.cage;
 if(!d.usable||d.listening||d.suspended||S.configuring||info.loading)return toast('连接已变化，请重新测试。',true);
 const repair=['revoked','conflict'].includes(info.desktopLink);
 const args=d.relative?{project:d.relative}:{};
 const init=d.prepared||d.paired?'':'先调用 swarm_join，参数 '+JSON.stringify({name:proposedName('worker'),...args,...(repair?{rePair:true}:{})})+'，等我确认。';
 const text='请使用 Cage 的 computer 消息桥连接 The Hivemind。'+init+
   (d.relative?'所有工具都用同一个 project 参数。':'使用当前共享项目，省略 project。')+
   '调用 swarm_roster '+JSON.stringify(args)+' 核对成员，再调用 swarm_receive '+JSON.stringify({...args,timeout:20})+
   ' 等待一次消息。如果收到任务，用 swarm_send 回复原发送者，并把原消息 id 填入 replyTo。没有新消息就结束，不要循环接收或检查文件夹。';
 post('copy',{text});toast('已复制，请粘贴到 Cage 里的 Claude Desktop 对话。');
}
function connectionContent(){
 connectionDom('modalContent',`<div class="pathBox">${ico('folder')}<span>${h(S.root||'未选目录')}</span>${btn('choose','更换','','mini')}</div>`+
 connectionHelp('“已就绪”代表什么？如何修复连接？')+
 providerKeys().map(p=>{
  let data=S.providers[p]||{};
  const list=onWindows()?[]:(data.actions||[]).filter(a=>a.id!=='refresh_limits');
  const desk=p==='cage'&&desktopState();
  return `<div class="linkRow"><div class="line"><strong>${badge({provider:p},20)} ${h(aliases[p])}</strong>${chip(desk&&connectionReady(data)?(desk.connected?'Code 和 Desktop 就绪':'Code 就绪'):desk?.connected?'Desktop 就绪':desk?.signed&&!data.available?'Desktop 已登录':connectionLabel(data),connectionReady(data)||desk?.connected?'online':'')}</div>
    ${p==='cage'?desktopAccess():''}
    ${p==='gravity'&&!onWindows()&&data.readonly?`<details class="testChat" data-connection-fold="isolation">${connectionSummary('需要隔离执行时 · '+(data.readonly.available?'可用':'查看限制'))}
     <p>普通桌面任务无需单独申请只读授权。临时助手或受控文件修改等任务，会在单独的环境中执行，防止直接改动项目文件。</p>
     <p>${h(data.readonly.detail)} ${data.readonly.at?h(at(data.readonly.at,true)):''}</p></details>`:''}
    ${desk?.connected&&!data.available?'':'<p>'+h(data.detail||'请先打开工作间。')+(data.probe?.at?' · '+h(at(data.probe.at,true)):'')+'</p>'}
    <div class="linkButtons">${textSource(p)?btn('preferences',ico('sliders',14)+'模型设置',p,'mini'):''}${S.root?btn('newProvider',ico('plus',14)+(p==='cage'?'添加 Code 成员':'添加成员'),p,'mini','',S.busy):''}
    ${unbound(p).length?btn('attachSession',ico('connect',14)+'加入已有会话 · '+unbound(p).length,p,'mini','',S.busy):''}
    ${list.map(a=>btn('configure',h(a.label),p+'|'+a.id,'mini','',S.configuring||S.busy)).join('')}</div></div>`;
 }).join('')+(onWindows()?`<p class="fine">${privateRoom()?'临时协作已开启，Codex 临时执行，Antigravity 不参与。':'只使用所选运行端，不接管桌面会话。'}</p>`:`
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
 const a=ui.anchor,host=$('overlay'),el=host.firstElementChild;
 if(!a||!el)return;
 const w=el.offsetWidth,hh=el.offsetHeight;
 const ax=a.x*host.clientWidth/innerWidth,ay=a.y*host.clientHeight/innerHeight;
 const left=clamp(ax+(ax>host.clientWidth/2?-w-18:18),10,host.clientWidth-w-10);
 const y=clamp(ay-hh*(a.toolbar?.91:.4),10,host.clientHeight-hh-10);
 el.style.left=left+'px';el.style.top=y+'px';
 el.style.transformOrigin=`${clamp(ax-left,0,w)}px ${clamp(ay-y,0,hh)}px`;
}
function openBee(anchor={},parent=''){
 if(parent&&find(parent)?.role==='router')return toast('Router 专职规划，请在 Worker 下增加子成员。');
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
 const mayRoute=!peer&&!parent&&!existing&&!b?.attached&&!S.bees.some(x=>
  x.id!==id&&(x.role==='router'||id&&x.parent===id));
 const eligible=S.bees.filter(x=>{
   if(x.role==='router')return false;
   let owner=x;for(let i=0;owner&&i<8;i++){if(owner.id===id)return false;owner=find(owner.parent)}return true
 });
 let title=b?'成员设置':parent?'添加 Subagent':existing?'接入已有会话':'添加蜜蜂';
 modal('edit',title,`<div class="fields">
   <div class="profileForm"><div id="avatarPick"></div>${inp('beeName',m.name,'名称','留空按角色编号',26)}</div>
   <div class="pair">${selectEl('role',Object.entries(roles).filter(([v])=>v==='router'?mayRoute:(!peer||v!=='king')).map(([v,n])=>opt(v,n,m.role)).join(''),'角色',b?.role==='king')}
   ${selectEl('parent',opt('',m.role==='king'?'Supervisor · 终审':'默认由 Supervisor 审批',m.parent)+eligible.map(x=>opt(x.id,x.name,m.parent)).join(''),'上级成员')}</div>
   <div class="pair sourcePair">${selectEl('provider',Object.entries(aliases).filter(([v])=>peer?v==='peer':providerKeys().includes(v)||v===m.provider).map(([v,n])=>opt(v,n,m.provider)).join(''),'运行端',peer)}<div id="sessionField"></div></div>
   <div id="sourceControls"></div>
   ${anchor?'<details class="extraDuty"><summary>分工说明</summary>':''}
   <label>${anchor?'':'分工说明'}<textarea id="duty" rows="2" maxlength="1000" placeholder="例如，检查数据一致性和边界条件">${h(m.duty)}</textarea></label>${anchor?'</details>':''}
   <div class="options">${checkEl('enabled',m.enabled,'参与流水线')+checkEl('write',m.write,'允许提交文件改动')}</div>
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
 const router=role==='router';
 $('parent').disabled=role==='king'||router; $('enabled').disabled=role==='king';
 if(role==='king')$('enabled').checked=true;
 if($('parent').disabled)$('parent').value='';
 if($('session')){
  if(router&&$('session').value&&!privateCodex()){
    $('session').value='';refreshModels(true);
  }
  $('session').disabled=router||textSource(p)||onWindows()&&!privateCodex();
 }
 if(router&&$('joinCodex')){$('joinCodex').checked=false;$('joinCodex').disabled=true}
 else if($('joinCodex'))$('joinCodex').disabled=false;
 $('write').disabled=role!=='worker'||p==='peer'||textSource(p);
 if($('write').disabled)$('write').checked=false;
 $('scopeWarning').textContent=router?'Router 在自动派工时选人、拆解任务并分配助手名额。由 Supervisor 终审和交付。':(role==='king'&&chosenBee.role!=='king'?'原 Supervisor 将改为只读 Worker。':'')+
 (textSource(p)?'可以主控、分析或交付文字，文件操作请分配给有工具的组员。':p==='peer'?'权限由原客户端管理。':!onWindows()&&(p==='gravity'||$('session')?.value&&(!privateCodex()||$('joinCodex')?.checked))?p==='gravity'&&!$('session')?.value?'修改任务只用受限的 Antigravity CLI，终审后由工作台写入。':'原会话沿用客户端权限，不参加受控写入。':
 role==='worker'?'默认只读。开启后可提案，逐级批准并由 Supervisor 终审后工作台才写入项目。':'当前角色只读。');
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
 const subscribed=b.role!=='router'&&!onWindows()&&b.session&&['codex','gravity'].includes(b.provider);
 const available=subscribed&&(S.providers[b.provider]?.sessions||[]).find(s=>s.id===b.session);
 pop(t,`<div class="popTitle">${h(b.name)}</div>`+
 (b.role!=='router'&&(!supervised()||b.role==='king')?btn('select',ico('chat')+(supervised()?'向主管提问':'单独沟通'),id):'')+btn('details',ico('info')+'查看详情',id)+
 btn('openBook',ico('book')+'岗位说明',id)+
 (b.role==='king'?btn('openBook',ico('layers')+'模型分工指南','models'):'')+
 btn('edit',ico('sliders')+'编辑成员',id,'','',S.busy)+
 (b.role==='router'?'':btn('sub',ico('branch')+'添加 Subagent',id,'','',S.busy))+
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
 <div class="linkRow"><div class="line"><b>自动派工</b>${btn('showSkill',ico('book',14)+'主管技能','','mini')}${btn('openBook',ico('layers',14)+'模型分工指南','models','mini','',!S.root)}</div><p>${supervised()?'由主管负责对接，组员执行、验证、起草，主管汇总。':'选择 Supervisor 或 Worker 负责。简单咨询可以直接回答。'}每轮最多 16 步。可添加一位 Router，授权它安排临时助手。未选 Router 时由主管分工。点击成员旁的书本编辑岗位说明。下一次任务开始时，负责人会参考指南，成员会收到各自的职责。</p></div>
 <div class="linkRow"><b>整条流水线</b><p>Supervisor 规划，Worker 按分工并行处理，之后 Reviewer 验收，${supervised()?'Liaison 起草，Supervisor 验收并向你交付。':'Liaison 在本窗口交付。'}改动只在内存中暂存，逐级核验。Supervisor 终审通过后由工作台写入。审批失败不会自动重试。</p>
 <p>模型可以在最终回复中单独写一行 <code>[[to:Reviewer1]] 问题</code>，按名称或成员 ID 提问。${supervised()?'组员只能在组内传递消息。':'<code>[[to:user]] 消息</code> 会发给你。'}${onWindows()?'':'原会话需在成员菜单开启“接收原会话提问”。'}</p></div>`,
 btn('historyPreview','精简内部记录','','soft','',S.busy||!S.root)+btn('clear','清除面板记录','','warning')+'<div class="spacer"></div>'+okBtn('dismiss','完成'));
}
function helperCapability(b){
 const description={
   codex:'Codex 有原生子代理。受管临时任务关闭原生创建，已有会话可观察公开进度。',
   cage:'Cage 内的 Claude 支持原生委派。受管调用不启用 Agent 工具。',
   gravity:'Antigravity 支持原生子代理。只读 CLI 不开放原生委派，原窗口是否创建以客户端回执为准。',
   local:'当前本地兼容接口仅提供对话，未声明原生子代理能力。',
   dsh:'dsh 提供子代理工具。本应用以无工具模式调用。',
   peer:'外部成员由原客户端控制，工作台不能代为创建子代理。'
 };
 const why=b.role==='router'?'负责选择成员和分配临时助手名额。':
  b.role==='king'?'未选 Router 时可兼任分工，保留终审权。':
  b.role!=='worker'?'只有 Worker 的分工可以申请临时助手。':
  b.provider==='peer'||b.attached?'原会话和外部成员不参加隔离派工。':
  b.autoIssue||!b.enabled||b.sourceDisabled?'当前不可派工。请先启用成员并检查连接。':
  '可申请工作台助手。自动派工时分配名额后，以同一模型只读执行，由你选定的父成员核验。';
 return `<div class="linkRow"><b>子智能体</b><p>${h(why)}</p><p class="fine">${h(description[b.provider]||'尚无原生能力资料。')}</p></div>`;
}
function details(b){
 const kids=branchRows(b).slice(1);
 modal('detail',b.name,`<div class="line">${roleTag(b)}${status(b)}</div>
 <p>${h(b.duty||'按角色分工')} · ${b.write?'可提交改动':'只读分工'}</p>
 <p class="fine">已选模型　${h(labelOf(b))}</p>
 <div class="line"><code>${h(b.id)}</code>${btn('copyID','复制成员 ID',b.id,'mini')}</div>
 ${b.session?`<p class="fine">会话 ${h(b.session)}</p>`:''}
 <p class="fine">${b.parent?'上级 · '+h(title(b.parent))+'　':''}最近用时 ${duration(b)} · ${kids.length} 个 Subagent</p>
 ${kids.map(e=>`<div class="simpleMember" style="padding-left:${e.depth*8}px">${ico('branch',15)}${h(e.b.name)} <small>${e.native?(e.b.managed?'工作台':'原生'):'自建'}</small>${status(e.b)}</div>`).join('')}
 ${helperCapability(b)}<div id="detailUsage" data-member="${h(b.id)}">${usageRow(b)}</div><p class="break">${h(b.summary)}</p>`,
 btn('openBook',ico('book',14)+'岗位说明',b.id,'soft')+(b.role==='router'?'':btn('sub','添加 Subagent',b.id,'soft','',S.busy))+btn('edit','成员设置',b.id,'primary','',S.busy));
}
function imageCapable(member){
 return !!member&&!member.sourceDisabled&&!member.attached&&['codex','cage'].includes(member.provider);
}
function send(review=false){
 const draft=$('prompt').value.trim(),target=ui.target,address=drafts.address(),version=imageInput.version();
 const settingsOnly=review===true&&target==='flow'&&!draft&&!imageInput.has()&&S.root&&!ui.progress&&!S.busy&&!S.stopping&&!S.configuring;
 if(!settingsOnly&&((!draft&&!imageInput.has())||imageInput.busy()||$('send').disabled))return;
 const dispatch=(delegate,flow,revision)=>{
  if(address!==drafts.address()||draft!==$('prompt').value.trim()||version!==imageInput.version()||$('send').disabled||
     target!=='flow'&&!drafts.permitted(find(target)))return toast('收件人、草稿或协作状态已变化，请重新确认。',true);
  const images=imageInput.payload(),text=dispatchGoal(),media={};
  if(images.length){
   const recipient=target!=='flow'?find(target):delegate?
    delegate.members.map(find).find(b=>b?.role==='router')||find(delegate.leader):supervisor();
   if(!imageCapable(recipient))return toast('当前收件人不支持图片。请使用工作台管理的 Codex 或 Claude Cage。',true);
   media.images=images;
   media.imageRecipient={id:recipient.id,provider:recipient.provider,model:recipient.model||''};
  }
  drafts.begin(delegate?.follow||flow?.follow,revision);sendState();
  const token=ui.progress;
  try{post('send',{text,target,token,interrupt:true,...media,...(revision?{projectRevision:revision}:{}),...(delegate?{delegate}:flow?{flow}:{})})}
  catch{drafts.finish({token},false);sendState();toast('发送请求未完成，已保留草稿。请先核对是否送达。',true)}
 };
 if(isAuto())confirmDispatch(dispatch,review===true);
 else if(target==='flow'){
  const nodes=S.bees.filter(b=>b.enabled&&!privateExclusion(b)),bad=nodes.filter(b=>b.provider!=='peer'&&!S.providers[b.provider]?.available);
  const owner=supervisor();
  const issue=owner&&(privateRoom()||onWindows()&&owner.sourceDisabled)&&controlIssue(owner);
  if(issue)return toast(issue+'，请先更换主控。',true);
  if(supervised()&&!nodes.some(b=>['worker','review'].includes(b.role)))return toast('请启用可参与的 Worker 或 Reviewer，或直接向主管提问。',true);
  if(bad.length){connections();toast(onWindows()?'有参与成员尚未连接。请检查相应运行端，或在成员设置中取消参与。':'有参与成员尚未连接。可完成绑定，或在成员设置中取消参与。',true);return}
  confirmPipeline(nodes,dispatch,review===true);
 }else if(!onWindows()&&find(target)?.session&&find(target)?.attached){
   confirmDo('发到已绑定的原会话？','<p>沿用该客户端的权限和会话历史。若对方忙碌，消息可能在下一轮到达。</p>',dispatch,'发送');
 }else dispatch();
 if(settingsOnly&&ui.dialog==='confirm'&&$('rememberDispatch')){
  $('dialogTitle').textContent='项目分配设置';
  $('modalContent').querySelector('.confirmGoal')?.remove();
  $('overlay').querySelector('.modalFoot [data-act="confirmed"]').hidden=true;
  $('overlay').querySelector('.modalFoot [data-act="dismiss"]').textContent='完成';
  confirmAction=null;
 }
}


function switchDraft(next){
 if(next===ui.target){if(next==='flow'&&!$('prompt').value)drafts.take(next);return}
 drafts.park();ui.target=next;drafts.take(next);
}
function fillDraft(text,original){
 const box=$('prompt');
 // Programmatic edits must detach the old receipt just like typing.
 box.value=text;box.dispatchEvent(new Event('input'));box.focus();
 if(original?.imageCount)toast('已放回文字，原消息中的 '+original.imageCount+' 张图片需要重新添加。');
 else if(original)toast('已放回草稿，请确认后再发送');
}
function restoreFailed(id){
 const m=S.messages.find(x=>x.id===id);
 if(!m||m.from!=='user'||!find(m.to)||!['异常','未发送','中断，未重发'].includes(m.delivery))return;
 if(!drafts.permitted(find(m.to)))return toast('当前无法单独联系原收件人，消息未放入其他对话。',true);
 if(m.text.length>$('prompt').maxLength){toast('消息较长，请使用复制按钮分段编辑。',true);return}
 if(imageInput.has())return toast('草稿中已有图片，请先发送或移除图片。',true);
 selectMember(m.to);
 const box=$('prompt');
 if(box.value&&box.value!==m.text){
  toast('已有草稿，未覆盖。可以复制原消息后自行合并。',true);box.focus();return;
 }
 fillDraft(m.text,m);
}
function selectMember(id=''){
 ui.hidePanel=false;switchDraft(find(id)?.role==='router'||supervised()&&id!==supervisor()?.id?'flow':id||'flow');ui.selected=id;ui.autoChat=true;ui.right='chat';ui.unread=0;render();
}
function runInfo(id){
 const r=S.runs.find(x=>x.id===id);
 if(!r)return;
 const participants=Object.entries(r.participants||{}).filter(([,p])=>p);
 const answers=S.messages.filter(m=>m.run===id&&(!r.compacted||m.to==='user'&&m.text?.trim()));
 const active=new Set([...$('modalContent').querySelectorAll('details[open]')].map(el=>el.dataset.key));
 const view=$('modalContent'),top=view.scrollTop;
 const outline=r.approval?'':r.mode==='auto'?stepOutline(r,answers,active):participants.map(([key,p])=>{
   const reply=answers.find(m=>m.from===key)?.text;
   const meta=[aliases[p.provider],r.participants[p.parent]?.name&&'上级 '+r.participants[p.parent].name].filter(Boolean);
   const content=(p.assignment?`<pre class="assignment">${h(p.assignment)}</pre>`:'')+stepProof(r,p,key)+stepReply(r,key,p,reply);
   return runStepCard(key,active,
     `<b class="clip">${h(p.name)}</b>${Object.hasOwn(roles,p.role)?roleTag(p):''}<span class="clip stepPreview">${h(p.assignment)}</span>
     ${stepTiming(p)}${status(p)}`,
     (meta.length&&content?`<p class="fine">${h(meta.join(' · '))}</p>`:'')+content);
 }).join('');
 const chain=groupedRuns().get(r.thread||r.id)||[];
 const turns=chain.length<2?'':`<div class="turnTabs">${[...chain].reverse().map((turn,i)=>
  btn('run','第 '+(i+1)+' 轮',turn.id,turn.id===id?'mini chosen':'mini',(turn.text||'').slice(0,200))).join('')}</div>`;
 const text=r.text||'',goal=messageMarkdown(text);
 const objective=text.length>280||text.split('\n',5).length>4?
  `<details class="runGoal" data-key="goal" ${active.has('goal')?'open':''}><summary><span class="clip">${h(taskTitle(r))}</span></summary>${goal}</details>`:goal;
 const calls=!r.budget&&r.total?' · '+h(r.done||0)+'/'+h(r.total)+' 轮调用':'';
 const progress=liveRun(r)&&r.total?`<div class="runProgress">${meter(100*r.done/r.total)}</div>`:'';
 const outcome=r.approval?approvalOutcome(r):unverifiedEdit(r)?`<span class="state waiting">${dot('waiting')}已回复 · 文件改动待核实</span>`:status(r);
 dom('modalContent',`${turns}<div class="line">${outcome}<span>${r.end||liveRun(r)?duration(r):'—'}${calls}</span></div>
 ${objective}${progress}${compactNotice(r)}${taskEvidence(r,true,active)}
 ${outline?`<div class="runSteps">${outline}</div>`:''}
 ${!r.approval&&r.changes?.length?`<details data-key="files" ${active.has('files')?'open':''}><summary>期间观察到的文件变更 · ${r.changes.length}</summary>
   <p class="fine">包含同时发生的手动修改，最多保留最近 80 项。</p><pre>${h(r.changes.join('\n'))}</pre></details>`:''}
 <h3>${r.approval&&approvalState(r).state!=='done'?'审批状态':r.blocker?'阻塞说明':r.status==='done'?'交付结果':'任务状态'}</h3>
 ${messageMarkdown(r.approval?approvalDelivery(r,answers):answers.filter(m=>m.stage==='final').map(m=>m.text).join('\n\n')||r.summary||stages[r.stage]||'处理中…')}
 ${r.approval||participants.length||r.compacted?'':answers.map(m=>`<details data-key="${h(m.id)}"><summary>${h(m.name)} · ${at(m.at)}</summary>${messageMarkdown(m.text)}</details>`).join('')}`);
 view.scrollTop=top;
}
function refreshEventMeter(){
 const box=$('eventMeter'),event=S.events.find(e=>e.id===box?.dataset.event);
 if(!box)return;
 if(!event)return dom('eventMeter','<p class="fine">这条动态已移出最近记录，用量不再更新。</p>');
 const m=event.meter,info=activityMeasure(m);
 if(!m)return dom('eventMeter',`<p class="fine">${info.hint}没有可归属到这条动态的 Token 和费用数据。</p>`);
 const running=m.status==='running';
 const status={running:'进行中',done:'已结束',error:'异常',stopped:'已停止'}[m.status]||'未提供';
 const fact=(title,text)=>`<div><dt>${title}</dt><dd>${h(text)}</dd></div>`;
 const parts=[['输入',m.input],['其中缓存读取',m.cached]];
 if(activityCount(m.cacheWrite))parts.push(['其中缓存写入',m.cacheWrite]);
 parts.push(['输出',m.output]);
 const counts=parts.map(([k,n])=>fact(k,activityCount(n)?num(n):'未提供')).join('');
 const price=info.amount||info.price;
 const basis={reported:'上游报告的参考费用',estimate:'按参考单价估算',custom:'按自订单价估算'}[m.basis]||'参考费用';
 const source=[aliases[m.provider]||m.provider,m.model].filter(Boolean).join(' · ');
 const reason=info.amount?basis+'，实际扣款以服务商账单为准。':running?'等待本轮回执，暂时无法确定费用。':'缺少费用回执或适用单价，费用未知。';
 const role=info.owner?'汇总时，本轮只计入这条记录。':'同轮动态共用这份用量，请不要累加。';
 const top=$('modalContent').scrollTop;
 dom('eventMeter',`<section class="eventReceipt">
  <div class="line"><b>${info.label}</b><span>${h(status)}</span></div>
  <div class="eventSource">${h(source)}</div>
  <dl>${fact(m.partial?'已知 Token':'本轮 Token',info.total||(running?'待回传':'未提供'))}${fact('参考费用',price)}${counts}
   ${m.rateDate?fact('单价日期',m.rateDate):''}${m.turn?fact('调用编号',m.turn):''}</dl>
  <p>${role}${h(reason)}${info.range?m.note?'估算区间的依据见下方说明。':'金额为估算区间。':''}</p>
  ${m.note?`<p>${h(m.note)}</p>`:''}</section>`);
 $('modalContent').scrollTop=top;
}
const taskActions={
 returnBatch:(t,id)=>confirmBatchReturn(t,id),
 showUpdates,
 openBook:(_,id)=>openBook(id),editBook:editBook,saveBook:saveBook,
 cancelBook:cancelBook,revealBook:()=>post('revealBook',{id:currentBook.id}),
 sidebar:()=>{ui.hidePanel=!ui.hidePanel;header();if(!ui.hidePanel)rightPanel()},
 toggleQuota:()=>post('toggleQuota'),
 refreshBalance:()=>{if(dshBalance().canRefresh)post('discover',{provider:'dsh'})},
 metricsMenu:metricsMenu,metricsMode:(_,mode)=>setMetrics(mode),
 metricsContent:(_,content)=>setMetrics(S.metricsMode==='hidden'?'open':S.metricsMode,content),
 metricsDetail:(_,key)=>metricsDetail(key),
 workspace:t=>pop(t,`<div class="popTitle clip" title="${h(S.root)}">${h(pathName(S.root))}</div>`+
     btn('reveal',ico('folder')+'在'+fileManager()+'中打开')+btn('feed',ico('flow')+'查看流转','flow')+
     (!S.fs&&!S.fsPending?btn('retryWatch',ico('retry')+'重新连接文件事件'):'')+
     btn('feed',ico('file')+'文件变更','files')+'<hr>'+workspaceOptions(),'workspace'),
 retryWatch:()=>post('retryWatch'),
 transfer:(t,id)=>transferInfo(id),replay:(t,id)=>replayStep(id),arrange:arrangeBoard,undo:undoMove,
 trace:(t,id)=>fileTrace(id),playFile:(t,id)=>playSequence('path',id),
 playRun:(t,id)=>playSequence('run',id),stopPlay:()=>stopPlayback(),nextPlay:()=>playIndex(1),prevPlay:()=>playIndex(-1),
 folders:t=>pop(t,workspaceOptions()+(S.root?'<hr>'+btn('reveal',ico('folder')+'在'+fileManager()+'中显示'):'')+
  (S.recent?.length?'<hr><div class="popTitle">最近打开</div>'+S.recent.map(p=>btn('recent',ico('folder')+`<span class="clip">${h(pathName(p))}</span>`+(S.root===p?ico('check',14):''),p,'',p,workspaceLocked())).join(''):''),'folders'),
 newWorkspace:()=>{if(!workspaceLocked()){dismiss();post('choose',{create:true})}},
 choose:()=>{if(!workspaceLocked()){dismiss();post('choose')}},
 reuse:()=>{if(S.root&&!workspaceLocked()){dismiss();post('choose',{clone:true})}},
 recent:(t,path)=>{if(!workspaceLocked()&&S.recent?.includes(path))post('recent',{path})},
 reveal:(t,path)=>post('reveal',{path}),
 theme:t=>pop(t,[['system','contrast','跟随系统'],['light','sun','浅色'],['dark','moon','深色']].map(([v,i,n])=>btn('setTheme',ico(i)+n+(S.theme===v?ico('check',14):''),v)).join(''),'theme'),
 setTheme:(t,value)=>post('theme',{value}),pin:()=>post('pin'),preferences:(_,tab)=>openPreferences(tab),sources:()=>openSources(false),links:connections,testLinks:()=>testLinksUI.open(),repairLinks:(_,id)=>testLinksUI.repair(id),team,discover:()=>post('discover'),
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
 remove:(t,id)=>confirmDo('移除'+title(id)+'？',onWindows()?'<p>其下级将改由 Supervisor 直接审批，项目文件会保留。</p>':'<p>其下级将改由 Supervisor 直接审批。原客户端会话和项目文件都会保留。外部成员的配对会立即失效。</p>',()=>post('remove',{id}),'移除',true),
 observe:(t,id)=>post('observe',{id,on:!find(id).observing}),
 requests:(t,id)=>find(id).requests?post('observe',{id,on:true,requests:false}):confirmDo('接收原会话的提问？',
  `<p>将订阅 ${h(title(id))} 的公开动态。此后，原会话的最终回复中，独占一行的 <code>[[to:Bee1]] 问题</code> 可向本组提问。每次转发由你确认，关闭订阅或切换项目后失效。</p>`,
  ()=>post('observe',{id,on:true,requests:true}),'接收提问'),
 resumeMail:(t,id)=>confirmDo('回传给 '+title(id)+'？',
  '<p>将保留的回复交给这位成员，请它继续原任务。这会使用一次模型调用。也可以等到下次向它发送消息时一并传递。</p>',
  ()=>post('resumeMail',{id}),'立即回传'),
 copyJoin:copyDesktopInstruction,
 copyID:(t,id)=>{post('copy',{text:id});toast('成员 ID 已复制')},
 preset:(t,value)=>confirmDo('用模板替换现有成员？',onWindows()?'<p>成员关系与专属会话关联将被替换，保留历史消息。模板默认只读。</p>':'<p>成员关系与本面板的会话关联将被替换。保留历史消息，原客户端会话不会被删除。模板默认只读。</p>',()=>post('preset',{mixed:value==='mixed'}),'应用模板'),
 showSkill:()=>post('supervisorSkill'),historyPreview:()=>post('historyPreview'),
 clear:()=>confirmDo('清除当前工作间的面板记录？',onWindows()?'<p>清除本地消息、用量、任务历史和动态。保留项目文件。</p>':'<p>清除本地消息、用量、任务历史和动态。不会清除原客户端记录、配对或项目文件。</p>',()=>post('clear'),'清除',true),
 trust:()=>S.trust?(post('trust',{on:false}),dismiss()):confirmDo('允许组内自主转发 6 次？','<p>提问和自动回传各计一次，最多再调用 6 次模型。消息会连同相关成员信息交给接收方。仅在任务内容和成员都可信时开启。</p>',()=>post('trust',{on:true,roundTrips:true}),'允许 6 次'),
 mode:(t,v)=>{if(v!=='graph')stopPlayback(false);ui.mode=v;render()},select:(t,id)=>selectMember(id),unselect:()=>selectMember(),beeMenu,
 zoomOut:()=>zoomBy(1/1.16),zoomIn:()=>zoomBy(1.16),
 resetZoom:()=>{ui.fit=false;ui.scale=1;ui.x=ui.y=0;positionGraph()},
 fit:()=>{ui.x=ui.y=0;ui.fit=true;positionGraph()},
 foldChild:(t,id)=>{ui.childClosed.has(id)?ui.childClosed.delete(id):ui.childClosed.add(id);graph()},
 child:(t,i)=>{let c=S.children[i];if(!c)return;modal('child',c.name,`<div class="line">${chip(c.managed?'工作台子智能体':'Native Subagent')}${status(c)}</div>
 <p>来自 ${h(title(c.owner))} · ${at(c.at,true)}</p>${c.sourceName?`<p class="fine">原会话名称 · ${h(c.sourceName)}</p>`:''}<pre>${h(c.text||'等待更多公开进度')}</pre><p class="fine">${c.managed?h([c.requestedBy==='worker'?'Worker 自主申请':'Router 分配',aliases[c.provider],c.model,c.usage?.total!=null?num(c.usage.total)+' Token':'','只读执行，随任务释放'].filter(Boolean).join(' · ')):'由原客户端报告。请在上级成员中追加消息。'}</p>`)},
 feed:(t,v)=>{ui.feed=v;ui.folded=false;headerFeed();$('rows').scrollTop=0},
 fold:()=>{ui.folded=!ui.folded;headerFeed()},
 preview:(t,i)=>post('preview',{path:S.files[i].path}),
 event:(t,id)=>{const e=S.events.find(q=>q.id===id);if(!e)return;
  const long=e.text.length>42||e.text.includes('\n');
  const by=[activityAuthor(e),e.actorName&&e.owner?'上级 '+title(e.owner):'',at(e.at,true)].filter(Boolean).join(' · ');
  modal('event',long?'动态详情':e.text,`<p class="fine">${h(by)}</p>
   <div id="eventMeter" data-event="${h(id)}" aria-live="polite"></div>
   ${long?`<pre>${h(e.text)}</pre>`:''}${e.detail?`<pre>${h(e.detail)}</pre>`:''}`,
   e.meter?btn('preferences','自定义单价','rates','soft','在个性化设置中调整自定义单价'):'');
  refreshEventMeter()},
 run:(t,id)=>{
  if(!S.runs.some(x=>x.id===id))return;
  ui.run=id;modal('run','任务详情','',btn('retry','填入原目标',id,'soft')+
   (!S.busy&&S.transfers?.some(e=>e.run===id)?btn('playRun',ico('start',14)+'回放流转',id,'soft'):'')+
   (!S.busy?btn('follow',ico('chat',14)+'接着追问',id,'primary'):''),true);runInfo(id)
 },
 retry:(t,id)=>{
  const r=S.runs.find(x=>x.id===id);if(!r)return;
  if(!r.text)return toast('没有可填入的原目标。',true);
  if(r.text.length>$('prompt').maxLength)return toast('原目标较长，请复制后分段编辑。',true);
  if(imageInput.has())return toast('草稿中已有图片，请先发送或移除图片。',true);
  dismiss();setDispatchMode(r.mode==='auto'?'auto':'full',r.leader);
  if($('prompt').value&&$('prompt').value!==r.text){toast('已有草稿，未覆盖。');return}
  fillDraft(r.text,S.messages.find(m=>m.id===r.message||m.run===r.id&&m.stage==='goal'))
 },
 pause:()=>post('pause'),stop:()=>confirmDo('停止派工？',onWindows()?'<p>取消本机任务和等待，保留已发生的文件变更。</p>':'<p>取消本机任务和等待。已由原客户端接收的任务可能仍在执行，文件变更会保留。</p>',()=>post('stop'),'停止',true),
 right:(t,v)=>{ui.right=v;ui.allUsage=false;if(v==='chat')ui.unread=0;rightPanel();$('meters').scrollTop=0},
 allow:(t,id)=>post('approve',{id,allow:true}),deny:(t,id)=>post('approve',{id,allow:false}),
 message:(t,id)=>{let m=S.messages.find(x=>x.id===id);if(m)modal('message',m.name,messageMarkdown(m.text),btn('copyMsg','复制消息',id,'soft'),true)},
 copyMsg:(t,id)=>{post('copy',{text:S.messages.find(x=>x.id===id)?.text||''});toast('消息已复制')},
 targets:recipientMenu,leaders:leaderMenu,promote:(_,id)=>changeSupervisor(id),foldChat:toggleConversation,
 jumpThread:(_,id)=>locateExchange(id),jumpResult:(_,id)=>locateExchange(id,true),
 lead:(_,id)=>setDispatchMode('auto',id,conversation.follow),leadDirect:(_,id)=>setDispatchMode('auto',id,'',true),
 dispatchMode:(_,mode)=>setDispatchMode(mode,'',conversation.follow),follow:(_,id)=>followGoal(id),
 endFollow:()=>{conversation.follow='';composeRecipient(find(ui.target));sendState();$('prompt').focus()},
 attach:t=>S.files.length?pop(t,'<div class="popTitle">插入相对路径</div>'+S.files.map(f=>btn('filePath',ico('file')+`<span class="clip">${h(f.path)}</span>`+(f.historical?chip('历史'):''),f.path,'',f.path)).join(''),'attach'):toast('目前没有变更的文件。也可以直接输入项目内的相对路径。'),
 filePath:(t,path)=>{
  if(!S.files.some(f=>f.path===path))return toast('路径已更新，请重新选择。');
  const el=$('prompt'),value='“'+path+'” ';
  if(el.value.length+value.length-(el.selectionEnd-el.selectionStart)>el.maxLength)return toast('草稿长度已达上限，未插入路径。',true);
  el.setRangeText(value,el.selectionStart,el.selectionEnd,'end');el.dispatchEvent(new Event('input'));el.focus()
 },
 draft:(t,text)=>{
  const el=$('prompt');el.focus();
  if(el.value)return toast('已有草稿，未覆盖。');
  fillDraft(text)
 },send:()=>send(),reviewDispatch:()=>send(true),clearProjectDefault,
 dismiss,confirmed:()=>{const fn=confirmAction;dismiss();fn?.()}
};
let drag=null,skipClick=false;
document.addEventListener('click',e=>{
 if(skipClick&&e.detail>0){skipClick=false;return}
 const t=e.target.closest('[data-act]');
 if(!t){if(e.target===$('overlay')&&ui.dialog!=='fatal')dismiss();return}
 const a=t.dataset.act;
 // WebKit doesn't focus a button on pointer activation. Keep the actual opener,
 // including the control behind a menu item, while its action runs.
 actionTrigger=$('popover').contains(t)?popTrigger:focusOrigin(t);
 if(!['folders','theme','beeMenu','targets','leaders','attach','workspace','metricsMenu'].includes(a))closePop();
 try{taskActions[a]?.(t,t.dataset.id)}finally{actionTrigger=null}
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
function dialogTab(backward){
 const host=$('overlay');
 // Content, enabled fields and tab panels can change while a dialog is open.
 for(const area of host.querySelectorAll('#dialogTitle,#modalContent,.confirmGoal,.pipelineRoster')){
  area.tabIndex=area.scrollHeight>area.clientHeight?0:-1;
 }
 const stops=[...host.querySelectorAll('button,input,textarea,select,summary,a[href],[tabindex]')].filter(el=>
  el.tabIndex>=0&&!el.matches(':disabled')&&!el.closest('[inert],[aria-hidden="true"],details:not([open]) > :not(summary)')&&
  (el.type!=='radio'||el.checked)&&el.getClientRects().length&&getComputedStyle(el).visibility==='visible');
 const i=stops.indexOf(document.activeElement);
 const next=backward?(i<=0?stops.at(-1):stops[i-1]):stops[i+1]||stops[0];
 (next||$('modalContent')).focus();
}
// Catch repeats and keys aimed at a covered control before its own shortcut runs.
document.addEventListener('keydown',e=>{
 if(e.isComposing||e.keyCode===229){e.stopPropagation();return}
 const key=e.key;
 if(e.repeat&&(key==='Escape'||key==='Enter'&&(commandKey(e)||e.target.closest?.('button,summary')))){
  e.preventDefault();e.stopPropagation();return;
 }
 if(!ui.pop&&!ui.dialog)return;
 if(key==='Escape'){
  e.preventDefault();e.stopPropagation();
  if(ui.pop)closePop();else if(ui.dialog!=='fatal')dismiss();
  return;
 }
 if(ui.pop){
  e.stopPropagation();
  if(key==='Tab'){closePop();return}
  const menu=$('popover');
  if(['ArrowDown','ArrowUp','Home','End'].includes(key)){
   e.preventDefault();
   const items=[...menu.querySelectorAll('button:enabled')],i=items.indexOf(document.activeElement);
   const next=key==='Home'?items[0]:key==='End'?items.at(-1):key==='ArrowUp'?items[i-1]||items.at(-1):items[i+1]||items[0];
   next?.focus();
  }else if(!menu.contains(e.target)||commandKey(e)&&['Enter','n','N'].includes(key))e.preventDefault();
  return;
 }
 if(key==='Tab'&&!e.metaKey&&!e.ctrlKey&&!e.altKey){
  e.preventDefault();e.stopPropagation();dialogTab(e.shiftKey);
 }else if(!$('overlay').contains(e.target)){e.preventDefault();e.stopPropagation()}
},true);
document.addEventListener('keydown',e=>{
 if(e.defaultPrevented)return;
 if(e.key==='Enter'&&commandKey(e)){
  if(ui.dialog==='edit')saveBee();else if(ui.dialog==='book'&&$('bookText'))saveBook();else if(!ui.dialog&&ui.right==='chat')send();
  e.preventDefault();return;
 }
 if(ui.dialog||ui.pop)return;
 if(e.key==='Escape'){
  if(board.gesture)stopGesture(true);
  else if(flights.replay)stopPlayback();
  else if(ui.selected&&!e.target.closest?.('input,textarea,select,[contenteditable]'))selectMember();
  else return;
  e.preventDefault();return;
 }
 if(commandKey(e)&&e.key.toLowerCase()==='z'&&e.target.closest?.('#canvas')&&board.history.length){e.preventDefault();undoMove();return}
 if(!onWindows()&&e.key.toLowerCase()==='n'&&e.metaKey&&!S.busy){e.preventDefault();taskActions.add()}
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
 if(ui.pop&&!e.target.closest('#popover')&&!popTrigger.node.contains(e.target))closePop(false);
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
