'use strict';
// One bounded visual effect per reported operation. Animation replays never talk to an agent.
const verbs={read:'读取',write:'写入',edit:'修改',create:'新建',move:'移动',delete:'删除',disk:'文件变化',
 assign:'派工',dispatch:'任务',handoff:'交接成果',message:'组内消息',reply:'回复',deliver:'交付'};
const flights={seen:null,active:new Map(),frame:0,replay:null,paused:false,still:false};
const flowIcon=e=>e.path?'file':e.kind==='assign'?'crown':e.kind==='deliver'?'checkfile':'message';
const eventTone=e=>e.phase==='failed'?'bad':e.phase==='request'?'request':e.kind==='read'?'read':
  e.kind==='disk'?'disk':e.path&&e.actor?'write':'route';
const eventVerb=e=>(e.phase==='request'?'请求':'')+(verbs[e.kind]||'消息')+(e.phase==='failed'?'失败':'');
function receiptText(e){
 if(e.kind==='disk')return '目录变更';
 if(e.phase==='failed')return '操作失败';
 if(e.phase==='request')return e.observed?'同路径有变更':'结果未上报';
 if(e.phase==='sent')return '已发送';
 return e.observed?'已完成 · 有变更':'已完成';
}
function transferRows(events){
 return [...events].sort((a,b)=>(b.updated||b.at)-(a.updated||a.at)).map(e=>{
  const hint=[e.sender,'→',e.receiver,'·',eventVerb(e),e.path].join(' ');
  return `<div class="transferLine ${eventTone(e)}">
    ${btn('transfer',`<time>${at(e.updated||e.at)}</time>
     <span class="journey"><b class="clip">${h(e.sender)}</b>${ico('right',13)}<b class="clip">${h(e.receiver)}</b></span>
     <span class="verb">${ico(flowIcon(e),14)}${h(eventVerb(e))}</span><span class="clip eventPath">${h(e.path)}</span>
     <small>${h(receiptText(e))}</small>`,e.id,'entry',hint)}
    ${ib('replay','start','在画布回放这一步',e.id,'play',14)}
  </div>`;
 }).join('')||empty('trace','还没有流转记录','派工、文件操作和交接会显示在这里。');
}
function transferInfo(id){
 const e=S.transfers.find(r=>r.id===id);if(!e)return;
 const change=e.path?S.files.findIndex(f=>f.path===e.path):-1;
 const note=e.kind==='disk'?'文件夹报告了变更，无法确认由谁操作。':
  e.actor?(e.phase==='request'?'工具已发出请求，还没有报告操作结果。':e.phase==='failed'?'工具报告这次操作失败。':'工具报告操作已完成。')+
   (e.observed?' 文件系统也报告了同路径变更，其他程序可能同时在编辑。':''):
  e.kind==='handoff'||e.kind==='assign'?'本轮任务包含了上游成果或分工。'+(e.path?'下游收到的内容中提到了此文件，文件仍在共享目录中。':''):
  '记录本次任务或消息的传递方向。';
 modal('transfer',eventVerb(e),`<div class="line"><b class="break">${h(e.sender)} → ${h(e.receiver)}</b>${chip(receiptText(e))}</div>
  ${e.path?`<pre>${h(e.path)}</pre>`:''}
  <p>${h(note)}</p><p class="fine">${at(e.at,true)}${e.updated?' · 更新于 '+at(e.updated):''}</p>`,
  (change>=0?btn('preview',ico('file',15)+'当前文件',change,'soft'):'')+
  traceButton(e.path)+
  btn('replay',ico('start',14)+'回放这一步',id,'primary'));
}
function traceButton(path,css='soft'){
 if(!path||!S.transfers?.some(e=>e.path===path))return '';
 return btn('trace',ico('trace',15)+'文件轨迹',path,css);
}
function fileTrace(path){
 const entries=S.transfers.filter(e=>e.path===path);
 if(!entries.length)return toast('这份文件的流转已不在最近记录中。');
 modal('trace','文件轨迹',`<div class="line"><strong class="break">${h(path)}</strong>${chip(entries.length+' 步')}</div>
  <p class="fine">按工具请求、目录变化和成果交接的发生顺序排列。只显示本机保留的记录。</p>
  <div class="traceList">${entries.map(e=>btn('transfer',`<time>${at(e.at,true)}</time>
  <span class="clip">${h(e.sender)} → ${h(e.receiver)}</span>
  <b>${h(eventVerb(e))}</b><small>${receiptText(e)}</small>${ico('next',14)}`,e.id,'traceItem')).join('')}</div>`,
  btn('dismiss','关闭','','soft')+btn('playFile',ico('start',15)+'按顺序回放',path,'primary','任务空闲时回放，不会再次执行工具',S.busy),true);
}
function stopPlayback(refresh=true){
 if(!flights.replay)return;
 clearTimeout(flights.replay.timer);flights.replay=null;
 $('playback').hidden=true;
 for(const f of flights.active.values())if(f.replay)clearFlight(f);
 for(const n of document.querySelectorAll('.onTrack,.stepFocus'))n.classList.remove('onTrack','stepFocus');
 if(refresh){header();headerFeed()}
}
function playSequence(field,id){
 if(S.busy)return toast('等待当前任务结束后可连续回放。');
 const items=S.transfers.filter(e=>e[field]===id);
 if(!items.length)return toast('本次流转已不在最近记录中。');
 stopPlayback(false);dismiss();
 ui.mode='graph';ui.childClosed.clear();ui.feed='flow';ui.folded=false;
 ui.fit=true;ui.x=ui.y=0;
 flights.replay={items,index:-1,label:field==='path'?pathName(id):'流水线'};
 for(const f of flights.active.values())clearFlight(f);
 render();playIndex(1);
}
function playIndex(delta){
 const p=flights.replay;if(!p)return;
 clearTimeout(p.timer);
 for(const f of flights.active.values())if(f.replay)clearFlight(f);
 for(const n of document.querySelectorAll('.onTrack,.stepFocus'))n.classList.remove('onTrack','stepFocus');
 p.index=clamp(p.index+delta,0,p.items.length);
 if(p.index===p.items.length)return stopPlayback();
 const e=p.items[p.index];
 const drawn=animateFlight(e,true);
 for(const k of [e.source,e.target])board.nodes.get(k)?.el.classList.add('onTrack');
 const row=[...document.querySelectorAll('#rows [data-act="transfer"]')].find(n=>n.dataset.id===e.id);
 if(row){
   row.parentNode.classList.add('stepFocus');
   const r=row.getBoundingClientRect(),v=$('rows').getBoundingClientRect();
   if(r.top<v.top||r.bottom>v.bottom)$('rows').scrollTop+=r.top-v.top-4;
 }
 $('playback').hidden=false;
 dom('playback',`<span class="playTitle clip" title="${h(p.label)}">${drawn?h(p.label):'成员已移除'}</span>${chip('回放 '+(p.index+1)+' / '+p.items.length,'active')}`+
  btn('prevPlay',ico('back',15),'','icon','上一步',p.index===0)+
  btn('nextPlay',ico('next',15),'','icon','下一步',p.index===p.items.length-1)+
  ib('stopPlay','close','结束回放 · Esc'));
 // Only a presentation timer. Replay uses the already-loaded snapshot, never a provider or directory.
 scheduleStep(p,drawn?2320:1200);
}
function scheduleStep(p,delay){
 p.remaining=delay;
 if(flights.paused)return;
 p.until=performance.now()+delay;
 p.timer=setTimeout(()=>{if(flights.replay===p)playIndex(1)},delay);
}
function replayStep(id){
 const e=S.transfers.find(r=>r.id===id);if(!e)return;
 stopPlayback(false);dismiss();
 ui.mode='graph';ui.fit=true;ui.x=ui.y=0;ui.childClosed.clear();render();
 if(!animateFlight(e,true))toast('当时的成员已不在画布中，可在流转记录查看原始信息。');
}
function flightCurve(e){
 let a=board.nodes.get(e.source),b=board.nodes.get(e.target);
 if(e.kind==='disk')a=b;
 if(e.source==='user'&&b)a={x:b.x+(b.x>0?-100:100),y:b.y-6,small:true};
 if(e.target==='user'&&a)b={x:a.x+(a.x>0?-100:100),y:a.y-6,small:true};
 if(!a||!b)return null;
 if(a===b)return {path:'',at:t=>[a.x,a.y-74+t*25]};
 const branch=e.source!=='folder'&&e.target!=='folder'&&
   (a.parent===e.target||b.parent===e.source);
 if(a.hub||b.hub)return course(a,b,'access');
 if(e.source==='user'||e.target==='user')return {path:'',at:t=>[a.x+(b.x-a.x)*t,a.y-43]};
 return course(a,b,branch?'branch':'step');
}
function clearFlight(f){
 if(f.expiry)clearTimeout(f.expiry);
 f.el.remove();f.edge.remove();flights.active.delete(f.event.id);
 if(!flights.active.size&&flights.frame){cancelAnimationFrame(flights.frame);flights.frame=0}
}
function clearFlights(){
 stopPlayback(false);
 for(const f of flights.active.values())clearFlight(f);
 flights.seen=null;
}
function scheduleFlight(f,now){
 const elapsed=now-f.start;
 if(elapsed>=f.duration)return clearFlight(f);
 paintFlight(f,elapsed/f.duration);
 if(!f.el.isConnected)return;
 if(flights.still)f.expiry=setTimeout(()=>clearFlight(f),f.duration-elapsed);
 else if(!flights.frame)flights.frame=requestAnimationFrame(advanceFlights);
}
function syncFlightClock(paused,still){
 if(paused===flights.paused&&still===flights.still)return;
 const now=performance.now(),p=flights.replay;
 if(flights.frame){cancelAnimationFrame(flights.frame);flights.frame=0}
 if(p?.timer){
  clearTimeout(p.timer);p.timer=0;
  p.remaining=Math.max(0,p.until-now);
 }
 flights.paused=paused;
 flights.still=still;
 for(const f of flights.active.values()){
  if(f.expiry){clearTimeout(f.expiry);f.expiry=0}
  if(paused){
   // A replay belongs to the user. Live events stay in the activity log and
   // never reappear as fresh animations when an occluded window is uncovered.
   if(f.replay)f.pausedAt??=now;
   else clearFlight(f);
   continue;
  }
  if(f.pausedAt!=null){f.start+=now-f.pausedAt;f.pausedAt=null}
  scheduleFlight(f,now);
 }
 if(p&&!paused)scheduleStep(p,p.remaining);
}
function animateFlight(e,replay=false){
 if(flights.paused||ui.mode!=='graph'||!flightCurve(e))return false;
 const old=flights.active.get(e.id);
 if(old)clearFlight(old);
 // Rapid parallel reads should not obscure every member with a pile of labels.
 for(const f of flights.active.values()){
   if(f.event.source===e.source&&f.event.target===e.target)clearFlight(f);
 }
 if(flights.active.size>=5)clearFlight(flights.active.values().next().value);
 const el=document.createElement('div'),edge=document.createElementNS('http://www.w3.org/2000/svg','path');
 const tone=eventTone(e);
 edge.setAttribute('class','pulseWire '+tone);
 $('wires').append(edge);
 el.className='parcel '+tone;
 el.innerHTML=`<span class="parcelIcon">${ico(flowIcon(e),15)}</span><span class="parcelInfo"><b>${replay?'回放 · ':''}${h(eventVerb(e))}</b>${e.path?`<span class="clip">${h(pathName(e.path))}</span>`:''}</span>`;
 $('traffic').append(el);
 const f={event:e,el,edge,replay,start:performance.now(),duration:flights.replay?2220:replay?3200:e.path?2500:1850,curve:null};
 flights.active.set(e.id,f);
 scheduleFlight(f,f.start);
 return true;
}
function paintFlight(f,t){
 const c=flightCurve(f.event);
 if(!c)return clearFlight(f);
 if(c.path!==f.curve){f.edge.setAttribute('d',c.path);f.curve=c.path}
 const reduced=flights.still;
 // The pause halfway leaves time to read the filename even for instant tools.
 const progress=reduced?.50:t<.32?.5*(1-(1-t/.32)**2):t<.63?.50:.50+.50*((t-.63)/.37)**1.7;
 const [x,y]=c.at(progress);
 const opacity=reduced?1:clamp(Math.min(t/.065,(1-t)/.11),0,1);
 const inv=clamp(1/(ui.factor||1),.83,1.65);
 f.el.style.transform=`translate3d(${x}px,${y}px,0) translate(-50%,-50%) scale(${inv})`;
 f.el.style.opacity=String(opacity);
 f.edge.style.opacity=String(opacity*.87);
}
function advanceFlights(now){
 flights.frame=0;
 if(flights.paused||flights.still)return;
 for(const f of flights.active.values()){
  const t=clamp((now-f.start)/f.duration,0,1);
  if(t>=1||ui.mode!=='graph')clearFlight(f);else paintFlight(f,t);
 }
 if(flights.active.size)flights.frame=requestAnimationFrame(advanceFlights);
}
function showTransfers(){
 const events=S.transfers||[];
 const seen=new Map(events.map(e=>[e.id,e.phase]));
 if(flights.seen&&ui.mode==='graph'){
  const fresh=events.filter(e=>flights.seen.get(e.id)!==e.phase);
  if(fresh.length&&flights.replay)stopPlayback();
  if(!flights.paused)for(const e of fresh.slice(-12))animateFlight(e);
 }
 if(!events.length&&flights.active.size)clearFlights();
 flights.seen=seen;
}

