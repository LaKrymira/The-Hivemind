'use strict';
// As with dom(), compare the actual markup. Only keep it on the visible
// rows, never a second copy of the whole conversation or a cache by ID.
function patchChat(id,rows){
 const host=$(id);
 if(host._room!==S.root){host.replaceChildren();host._room=S.root}
 const focus=host.contains(document.activeElement)?document.activeElement:null;
 let next=host.firstElementChild,keep;
 for(const html of rows){
  if(next&&next._markup!==html){
   // History can drop the oldest messages while a new one is appended.
   keep??=new Set(rows);
   while(next&&!keep.has(next._markup)){
    const old=next;next=old.nextElementSibling;old.remove();
   }
  }
  if(next?._markup===html){next=next.nextElementSibling;continue}
  if(next)next.insertAdjacentHTML('beforebegin',html);
  else host.insertAdjacentHTML('beforeend',html);
  (next?next.previousElementSibling:host.lastElementChild)._markup=html;
 }
 while(next){const old=next;next=old.nextElementSibling;old.remove()}
 if(focus&&!focus.isConnected&&focus.dataset.act){
  for(const el of host.querySelectorAll('[data-act]')){
   if(el.dataset.act===focus.dataset.act&&el.dataset.id===focus.dataset.id){
    el.focus({preventScroll:true});break;
   }
  }
 }
}
// Keep the same line in view when earlier messages age out or change height.
// Rows are ordered vertically. Read only log(n) bounds and only while reading.
function readingAnchor(box,host=$('chatHistory')){
 const rows=host.children,y=box.getBoundingClientRect().top;
 let start=0,end=rows.length;
 while(start<end){
  const mid=(start+end)>>1;
  if(rows[mid].getBoundingClientRect().bottom<=y)start=mid+1;
  else end=mid;
 }
 return rows[start];
}
function rightPanel(){
 const sel=find(ui.selected), chat=ui.right==='chat';
 const detail=supervised()?null:sel,box=$('inbox');
 // The hidden pane won't receive state patches. Drop expanded handoffs and
 // live tails up front so they don't outlive the engine's retained messages.
 if(!chat&&!box.hidden){
  const expanded=$('chatHistory').querySelectorAll(':scope>.sideChat.isOpen,:scope>.topic:has(.runFold.isOpen)');
  const streams=$('chatStreams');
  if(expanded.length||streams.firstElementChild){
   box._reading={top:box.scrollTop,bottom:box.scrollHeight-box.scrollTop-box.clientHeight<60};
   for(const row of expanded)row.remove();
   streams.replaceChildren();
  }
 }
 taskContext(chat,detail);
 let un=S.approvals.length;
 const u=totals();
 dom('rightHead',btn('right',ico('message',17)+(detail?'对话':'主对话')+(un?' '+chip(un,'attention'):ui.unread?' '+chip(ui.unread):''),'chat',chat?'active':'')+
     btn('right',ico('bars',16)+'用量'+(u.count?`<small>${compact(u.sum)}</small>`:''),'usage',ui.right==='usage'?'active':'')+
     btn('right',ico('ticket',16)+'额度','quota',ui.right==='quota'?'active':''));
 $('composer').hidden=!chat; $('inbox').hidden=!chat; $('meters').hidden=chat; $('selected').hidden=!sel||ui.right==='quota'||ui.right==='usage'&&ui.allUsage;
 dom('selected',sel?`<div class="profile">
     ${ib('unselect','back','回到全组')}
     <div class="miniBee">${art(sel)}</div>
     <div class="miniCol"><strong class="clip">${h(sel.name)}</strong><small class="clip">${h(roles[sel.role])} · ${h(provider(sel))}</small></div>
     ${ib('beeMenu','dots','成员操作',sel.id)}
   </div><div class="agentBlurb">
     <div class="line">${status(sel)}<span class="clip">${h(labelOf(sel))}</span></div>
     ${sel.duty?`<div class="clamp" title="${h(sel.duty)}">${h(sel.duty)}</div>`:''}
     ${sel.session?`<div class="clip subtle">${sel.observing?(sel.requests?'接收提问 · ':'已订阅 · '):sel.tracking?'同步状态 · ':''}会话 ${h(sel.session.slice(0,12))}…</div>`:''}
     ${sel.status==='error'&&activityOf(sel).kind==='error'?`<div class="errorText">${h(sel.summary)}</div>`:''}
     <div class="miniActions">${btn("edit",ico("edit",14)+"设置",sel.id,"mini","编辑成员",S.busy)}
      ${btn("sub",ico("plus",14)+"Subagent",sel.id,"mini","添加 Subagent",S.busy)}
      ${btn("details",ico("info",14)+"详情",sel.id,"mini")}</div>
   </div>
`:'');
 const held=!onWindows()&&chat&&!un?S.bees.filter(b=>b.codexInUse&&(sel?b.id===sel.id:b.enabled)):[];
 $('approvals').hidden=!un&&!held.length;
 const locks=held.map(b=>`<div class="codexBranch">
  <div>${ico('branch',15)}<b class="clip">${h(b.name)}</b><span>已在 Codex 中打开</span>
  ${btn('bindCodex','接入原会话',b.id,'mini','在成员设置中确认使用原窗口的消息队列',S.busy||S.configuring)}</div>
  <p>${ui.target==='flow'||supervised()?'本轮临时执行，保留原窗口和绑定。':'仍被占用时，单独发送将从现有进度分支。'}</p></div>`).join('');
 dom('approvals',locks+S.approvals.map(a=>`<div class="approve"><div><b>${h(a.name)}</b>
 ${a.type==='join'? '申请加入 · '+h(aliases[a.client]||'外部客户端') : '希望转发到 '+h(a.to)}</div>
 <p>${a.type==='join'?'只允许组内收发。触发模型调用需单独确认。':h(a.text)}</p>
 <div class="line">${btn('deny','拒绝',a.id,'soft')+btn('allow',a.type==='join'?'允许加入':'确认转发',a.id,'primary')}</div></div>`).join(''));
 if(!chat){if(ui.right==='quota')quotaPanel();else usagePanel();return}

 const body=roomHistory(detail);
 const active=S.bees.filter(b=>(!detail||b.id===detail.id)&&b.status==='running'&&
   (!b.flowId||!S.runs.some(r=>r.id===b.flowId&&r.approval))&&
   (!supervised()||b.role==='king'&&(!b.flowId||b.phase==='wrap'))&&
   (detail||!b.flowId||b.phase!=='work'||!S.runs.some(r=>r.id===b.flowId)))
    .map(b=>streamItem(b));
 if(!body.length&&!active.length)body.push(workspaceWelcome(detail));
 const saved=box._reading;
 if(saved)delete box._reading;
 const bottom=saved?.bottom??(box.scrollHeight-box.scrollTop-box.clientHeight<60);
 const last=S.runs[0],latest=!detail&&last?.status==='done'&&S.messages.findLast(m=>
   m.pending||m.delivery==='等待确认'||m.from==='user'||m.to==='user'&&!m.internal&&m.stage!=='work');
 const newDelivery=latest?.to==='user'&&latest.run===last.id&&
    ![...box.querySelectorAll('.exchange[data-finished]')].some(el=>el.dataset.run===last.id);
 const prev=saved?.top??box.scrollTop,follow=bottom||ui.autoChat;
 const anchor=!saved&&!follow&&prev?readingAnchor(box):null,top=anchor?.getBoundingClientRect().top;
 patchChat('chatHistory',body);
 patchChat('chatStreams',active);
 // A snapshot is authoritative even when the prior stream ended with a
 // different value. Keep live text out of the surrounding row's markup.
 for(const b of S.bees)if(b.status==='running'){
  const span=$('stream-'+b.id),text=b.stream||b.summary||'等待回复…';
  if(span&&span.textContent!==text)span.textContent=text;
 }
 if(follow){
  box.scrollTop=box.scrollHeight;
  if(newDelivery)locateExchange(last.id,true);
 }else if(anchor?.isConnected)box.scrollTop+=anchor.getBoundingClientRect().top-top;
 else box.scrollTop=prev;
 ui.autoChat=false;
 const dest=find(ui.target);
 composeRecipient(dest);
 $('prompt').disabled=!S.root;
 const watchLabel=S.fsPending?'等待文件访问':S.fs?'文件事件已连接':'监测未连接';
 dom('shareHint',S.root?btn('reveal',ico('folder',13)+`<span class="clip">${h(pathName(S.root))}</span>`+dot(S.fs?'done':'waiting')+watchLabel,'','hint',S.root):btn('choose',ico('folder',14)+'选择共享目录','','hint'));
 sendState();
}
function updateStream(packet){
 if(S.root!==packet.root)return;
 const box=$('inbox');
 let scroll;
 for(const piece of packet.pieces){
   const b=find(piece.id);
   if(!b||b.status!=='running'||b.turn!==piece.turn)continue;
   b.stream=piece.text;
   const span=$('stream-'+b.id);
   if(!span||ui.right!=='chat'||span.textContent===b.stream)continue;
   scroll??=box.scrollHeight-box.scrollTop-box.clientHeight<60;
   span.textContent=b.stream;
 }
 if(scroll)box.scrollTop=box.scrollHeight;
}
function sendState(){
 imageInput.sync();
 const pending=ui.progress||S.stopping||S.configuring;
 const direct=ui.target!=='flow'&&find(ui.target),images=imageInput.has();
 const saved=images&&!direct&&directProjectPlan(isAuto()?'auto':'full',isAuto()?currentLead():supervisor());
 const planner=saved&&(saved.members.map(find).find(b=>b?.role==='router')||find(saved.leader));
 const account=direct?.provider==='cage'&&S.providers.cage?.authIssue;
 const unsupported=images&&ui.target!=='flow'&&!imageCapable(direct);
 const blocked=direct?.sourceDisabled?'来源未接入':direct?.provider==='gravity'&&privateRoom()?'不支持临时协作':
  account?connectionLabel(S.providers.cage):imageInput.busy()?'正在处理图片':
  unsupported?'暂不支持图片':images&&direct?.status==='running'?'请等本轮完成':'';
 const scope=!images?'':imageInput.busy()?'正在处理图片…':unsupported?
  (onWindows()?'请选用工作台管理的 Codex，或移除图片。':'请选用工作台管理的 Codex 或 Claude Cage，或移除图片。'):
  direct?'图片仅发给 '+direct.name+(direct.status==='running'?' · 等待本轮完成':''):
  planner?dispatchImageScope(planner).message:
  isAuto()?'图片只发给本轮规划者，确认时可查看收件人。':'图片只发给 Supervisor，组员接收文字说明。';
 if($('imageScope').textContent!==scope)$('imageScope').textContent=scope;
 $('send').disabled=!!pending||!!blocked||!S.root||(!images&&!$('prompt').value.trim())||(S.busy&&ui.target==='flow');
 $('testLinks').disabled=!!pending||!S.root||!!S.busy;
 repairButtonState();
 $('kbd').classList.toggle('composeIssue',!!blocked);
 $('send').title=account||blocked||(onWindows()?'发送 · Ctrl+Enter':'发送 · ⌘ ↵');
 dom('send',ico('arrow',17)+(isAuto()?'派工':ui.target==='flow'?'启动':'发送'));
 $('kbd').textContent=blocked||(S.busy&&ui.target==='flow'?(supervised()?'主管协调中':'可单独追加消息'):onWindows()?'Ctrl+Enter 发送':'⌘ ↵ 发送');
}
function totals(){
 const known=S.bees.filter(b=>b.usage?.total!=null);
 return {sum:known.reduce((sum,b)=>sum+b.usage.total,0), count:known.length};
}
function meter(v,remaining=false){
 const used=v==null?null:remaining?100-v:v;
 return `<div class="barMeter ${used==null?'na':used>=90?'high':used>=75?'med':''}"><i style="width:${Math.min(100,Math.max(0,v||0))}%"></i></div>`;
}
function usageRow(b){
 const u=b.usage||{}, value=pct(u);
 const context=contextInfo(b);
 const last=u.model?modelLabel(u.model,b.provider):labelOf(b);
 return `<div class="usageRow" data-member="${h(b.id)}">
  <div class="usageHead"><div class="miniBee">${art(b,false)}</div>
   <div class="miniCol"><strong class="clip">${h(b.name)}</strong><small class="clip" title="${h(u.model?'最近上报 · '+u.model:last)}">${h(provider(b))} · ${u.model?'最近 ':'当前 '}${h(last)}</small></div>
   <b>${num(u.total)}</b></div>
  <div class="line usageStatus"><span>${dot(activityOf(b).kind)} ${h(awakeLabel(b))}${working(b)?' · 工作中':''}</span>
   <span>${h(context.has?context.time:'')}</span></div>
  <div class="line" title="${h(context.hint)}"><span>${context.label}上下文</span><span>${u.context!=null?num(u.context)+' / '+(u.window?num(u.window):'上限未知'):'未上报'} ${value==null?'':' · '+percent(value)}</span></div>
  ${meter(value)}
  <div class="tokenStats"><div>输入<b>${num(u.input)}</b></div><div>输出<b>${num(u.output)}</b></div><div>缓存命中<b>${num(u.cached)}</b></div></div>
  ${u.at?`<small class="subtle">${u.scope==='turn'?'已采集的轮次':'会话累计'} · ${at(u.at,true)}</small>`:''}
 </div>`;
}
function balancePanel(preferences=false){
 const b=dshBalance();
 const refresh=btn('refreshBalance',ico('retry',13)+(b.status==='loading'?'查询中':'刷新余额'),'dsh','mini','仅查询 dsh 余额',!b.canRefresh);
 const action=!preferences&&b.status==='missing'?btn('preferences',ico('lock',13)+'设置密钥','dsh','mini'):refresh;
 const summary=b.items.map(r=>`<div class="balanceItem">
   <div class="balanceTotal"><span>${r.currency} · ${b.previous?'上次余额':'总余额'}</span><b>${r.total}</b></div>
   <div class="balanceParts"><span>赠金 <b>${r.granted}</b></span><span>充值 <b>${r.toppedUp}</b></span></div>
  </div>`).join('');
 const state=b.previous&&b.insufficient?b.label+' · 上次余额不足':b.label;
 return `<div class="balancePanel ${b.tone}">
  <div class="balanceHead"><strong>${badge({provider:'dsh'},17)}${preferences?'dsh 账户余额':'DeepSeek Harness'}</strong>${action}</div>
  <div class="balanceBody" role="status" aria-live="polite">
   ${b.label==='余额'?'':`<div class="balanceFlag">${h(state)}</div>`}
   ${summary}
   ${b.time?`<div class="balanceTime">${b.previous?'上次更新':'更新时间'} ${h(b.time)}</div>`:''}
   ${b.detail?`<div class="balanceDetail">${h(b.detail)}</div>`:''}
  </div></div>`;
}
function cageRepairButton(){
 if(!S.root||onWindows()||!providerKeys().includes('cage'))return '';
 return btn('repairLinks','一键检查并修复','cage','textBtn',
  '一键检查并修复已接入的来源，先看 Claude Cage。不发任务，不更改权限。',S.busy||S.stopping||S.configuring);
}
function quota(p){
 if(p==='dsh')return `<section class="quota" data-engine="dsh">${balancePanel()}</section>`;
 const info=S.providers[p]||{}, limits=validLimits(info), loading=info.loading||info.refreshing||info.quotaLoading;
 const expired=info.limits?.length&&!limits.length;
 const desk=p==='cage'&&!onWindows()&&S.root?desktopState():null;
 const source=info.quotaAt?'Antigravity CLI':info.fromCall?'会话上报':p==='cage'?'Cage 默认账号':'连接检查';
 const message=p==='local'?'本地推理没有订阅额度，服务返回的 Token 见「用量」。':loading&&!limits.length?'正在后台查询，可继续工作。':
  info.authIssue||info.quotaDetail||(expired?'数据已过期，请刷新查看最新额度。':!limits.length?
  p==='gravity'?(onWindows()?'独立 CLI 暂未上报额度。':'Antigravity 暂无可用额度数据。可在 Models & Usage 中核对。'):p==='cage'?'在 Debian 里查询 Claude Cage 默认账号，或等待任务上报。':'暂未上报，已有 Token 统计见「用量」。':'');
 return `<div class="quota" data-engine="${p}"><div class="line"><strong>${badge({provider:p},19)} ${h(aliases[p])}</strong>
 <span class="sourceState">${loading?dot('running')+' 更新中':info.authIssue?connectionLabel(info):limits.length?'剩余':expired?'已过期':'未上报'}</span></div>
 ${S.root&&limits.length&&info.available===false&&!info.loading?`<p class="quotaOffline">${dot('waiting')} 当前工作间${connectionLabel(info)}。这里显示的是账号额度。 ${btn('links','查看连接','','textBtn')}</p>`:''}
 ${limits.map(l=>`<div class="line quotaLine"><span>${h(l.name)}</span><b title="${rounded(100-l.percent)}%">${leftPercent(l.percent)}</b></div>${meter(100-l.percent,true)}
 ${l.reset?`<small class="subtle">${at(l.reset*1000,true)} 重置</small>`:''}`).join('')}
 ${limits.length&&info.limitAt?`<small class="sample" title="${h(info.quotaSource||source)}">${h(source)} · ${at(info.limitAt,true)}</small>`:''}
 ${desk?`<p class="fine quotaAccounts">Claude Code ${h(codeLabel(info))}<br>Desktop ${h(desk.account)} · ${h(desk.title)}</p>`:''}
 ${message?`<p class="fine">${h(message)}</p>`:''}
 ${desk?cageRepairButton():''}
 ${(info.actions||[]).filter(a=>a.id==='refresh_limits').map(a=>btn('configure',ico('retry',14)+h(a.label),p+'|'+a.id,'mini','',S.configuring||S.busy||loading)).join('')}</div>`;
}
let expireLimits=null;
function validLimits(info){
 if(info.authIssue)return [];
 return (info.limits||[]).filter(l=>Number.isFinite(l.percent)&&l.percent>=0&&l.percent<=100&&(!l.reset||l.reset*1000>Date.now())&&(!info.limitUntil||info.limitUntil>Date.now()));
}
function quotaPanel(){
 dom('meters',`<div class="line meterHeader"><h3>剩余额度</h3><div class="miniActions">${btn('toggleQuota',ico('float',14)+(S.quotaVisible?'隐藏浮窗':'悬浮窗'),'','mini','切换独立进度与额度悬浮窗 · '+quotaShortcut())+btn('discover',ico('retry',13)+'刷新','','mini')}</div></div>
 ${providerKeys().map(quota).join('')}
 <p class="fine">${providerKeys().includes('dsh')?'订阅额度过期后隐藏。dsh 过期金额标为上次余额。':'仅显示来源实际提供的额度，15 分钟后隐藏旧数据。'}</p>`);
}
function usagePanel(){
 const u=totals(), sel=ui.allUsage?null:find(ui.selected);
 dom('meters',`<div class="totals"><div class="line"><strong>全组累计 Token</strong>${ib('discover','retry','更新用量与连接')}</div>
   <b class="amount">${u.count?num(u.sum):'—'}</b><p>${u.count}/${S.bees.length} 位成员有记录${onWindows()?'':' · 含已接入会话的历史'}</p>${shareLegend(u.sum)}</div>
 <div class="usageSection">${sel?'当前成员':'成员上下文'}</div>${(sel?[sel]:S.bees).map(usageRow).join('')}
 <p class="fine">输入包含缓存命中。上下文取最近一次模型请求，各端的统计范围有所不同。未报告窗口大小时只显示实际用量。</p>`);
}
function render(){
 header();instruments();
 if(ui.mode==='graph')graph();else memberList();
 headerFeed();rightPanel();
 refreshDetailActivity();
 if(ui.dialog==='links')connectionContent();
 if(ui.dialog==='run')runInfo(ui.run);
}

