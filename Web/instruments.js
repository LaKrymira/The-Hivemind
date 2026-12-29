'use strict';
// UserDefaults stores these two display choices. Account data stays in engine state.
const barProviders=['codex','gravity','cage'];
const metricsLabels={open:'展开',compact:'收起',hidden:'隐藏'};
const metricsChoices={all:'用量和额度',usage:'只看用量',quota:'只看额度'};
function metricsMenu(t){
 const group=(list,action,selected)=>Object.entries(list).map(([value,label])=>
  btn(action,ico(({open:'expand',compact:'fold',hidden:'eyeoff',all:'grid',usage:'bars',quota:'ticket'})[value],15)+label+
   (value===selected?ico('check',14):''),value)).join('');
 pop(t,'<div class="popTitle">顶部数据栏</div>'+group(metricsLabels,'metricsMode',S.metricsMode||'open')+
     '<hr>'+group(metricsChoices,'metricsContent',S.metricsContent||'all'),'metricsMenu');
}
function setMetrics(mode='open',content=S.metricsContent||'all'){
 if(!Object.hasOwn(metricsLabels,mode)||!Object.hasOwn(metricsChoices,content))return;
 S.metricsMode=mode;S.metricsContent=content;
 instruments();
 const bar=$('instruments');
 if(!bar.hidden&&!reducedMotion.matches)bar.animate([{opacity:.45,transform:'translateY(-3px)'},{opacity:1,transform:'none'}],
  {duration:160,easing:'cubic-bezier(.2,.75,.2,1)'});
 if(bar.hidden)$('metricsSwitch').focus({preventScroll:true});
 post('metricsBar',{mode,content});
}
function metricsDetail(key){
 ui.hidePanel=false;ui.right=barProviders.includes(key)||key==='dsh'?'quota':'usage';
 ui.allUsage=ui.right==='usage';
 header();rightPanel();
 const box=$('meters');
 const target=ui.right==='quota'?box.querySelector('[data-engine="'+key+'"]'):
  Array.from(box.querySelectorAll('.usageRow')).find(row=>row.dataset.member===key);
 box.scrollTop=0;
 if(target&&target.getBoundingClientRect().bottom>box.getBoundingClientRect().bottom){
  box.scrollTop=target.getBoundingClientRect().top-box.getBoundingClientRect().top-8;
 }
}



// The ring measures the share of observed tokens, never the fraction of a plan.
function tokenShares(){
 return [...barProviders,'local','dsh','peer'].map(key=>({
  name:aliases[key],color:'var(--share-'+key+')',
  value:S.bees.reduce((n,b)=>n+(b.provider===key?(b.usage?.total||0):0),0)
 })).filter(x=>x.value>0);
}
function shareLegend(sum){
 if(!sum)return '';
 return '<div class="shareLegend">'+tokenShares().map(part=>`<div><i style="background:${part.color}"></i>
   <span>${h(part.name)}</span><b>${num(part.value)}</b><small>${percent(part.value*100/sum)}</small></div>`).join('')+'</div>';
}
function tokenInstrument(){
 const {sum,count}=totals();
 const parts=tokenShares();
 let angle=0;
 const slices=parts.map(p=>{
  const start=angle;angle+=360*p.value/sum;
  return `${p.color} ${start}deg ${angle}deg`;
 });
 const ring=slices.length?`conic-gradient(${slices.join(',')})`:'var(--line)';
 const label=count?compact(sum):'—';
 const hint=count?'累计 '+num(sum)+(onWindows()?' Token。':' Token，含已接入会话的历史。')+
  parts.map(v=>v.name+' '+num(v.value)+' ('+percent(100*v.value/sum)+')').join(' · '):'尚无 Token 记录。查看成员用量';
 return btn('metricsDetail',`<span class="tokenRing" style="--ring:${ring}" aria-hidden="true">${ico('bars',16)}</span>
  <span class="tokenCopy"><small>累计 Token</small><b>${label}</b></span>`,'usage','instrument tokenInstrument',hint);
}
function contextInstrument(){
 const known=S.bees.map(b=>({b,value:pct(b.usage)})).filter(item=>Number.isFinite(item.value));
 const active=known.filter(x=>x.b.contextLive);
 const peak=(active.length?active:known).sort((a,b)=>b.value-a.value)[0];
 const label=peak?percent(peak.value):'—';
 const detail=peak?'最高 · '+peak.b.name:'暂无记录';
 const hint=peak?peak.b.name+' · '+contextInfo(peak.b).hint:
    '成员未上报上下文窗口。查看用量详情';
 return btn('metricsDetail',`<span class="signalTitle">${peak?active.length?'本轮':'上次':''}上下文 <b>${label}</b></span>
    <span class="signalMeter">${tinyGauge(peak?.value,true)}</span><small class="clip">${h(detail)}</small>`,peak?.b.id||'usage','instrument ctxInstrument',hint);
}
function tinyGauge(value,used=false){
 const known=Number.isFinite(value);
 const consumed=used?value:100-value;
 const level=!known?'missing':consumed>=90?'high':consumed>=75?'medium':used?'context':'';
 return `<span class="tinyGauge ${level}" aria-hidden="true"><i style="width:${known?clamp(value,0,100):0}%"></i></span>`;
}
function limitTitle(name){
 return name.replace('Claude / GPT','Claude/GPT').replace(/每周$/,'7 天')
  .replace(/(\d+) 小时$/,'$1h').replace(/(\d+) 天$/,'$1d');
}
function limitGroup(rows){
 const families=new Map();
 for(const l of rows){
  const parts=l.name.split(' · '),period=parts.pop(),family=parts.join(' · ');
  if(!families.has(family))families.set(family,[]);
  families.get(family).push({...l,period});
 }
 return Array.from(families,([name,members])=>({name,members}));
}
function lowLimit(list){
 return list.reduce((min,item)=>!min||item.percent>min.percent?item:min,null);
}
function limitLine(l,full=false){
 const caption=full?l.name:l.period;
 return `<span class="limitLine"><small class="clip">${h(limitTitle(caption))}</small>${tinyGauge(100-l.percent)}<b>${leftPercent(l.percent)}</b></span>`;
}
function quotaInstrument(p){
 const info=S.providers[p]||{},rows=validLimits(info),groups=limitGroup(rows);
 const busy=info.loading||info.refreshing||info.quotaLoading;
 const empty=busy?'更新中':info.authIssue?connectionLabel(info):info.limits?.length?'已过期':'未上报';
 const lowest=lowLimit(rows);
 const capacity=p==='gravity'?2:1;
 const overflow=groups.length>capacity||groups.some(g=>g.members.length>2);
 const offline=!!(S.root&&rows.length&&info.available===false&&!info.loading);
 const hint=aliases[p]+' · 账号剩余额度\n'+(offline?'当前工作间'+connectionLabel(info)+'，账号额度与工作间连接分开获取。\n':'')+(rows.length?
  rows.map(l=>l.name+'　'+leftPercent(l.percent).replace('&lt;','<').replace('&gt;','>')+
    (l.reset?'　'+at(l.reset*1000,true)+' 重置':'')).join('\n'):empty)+'\n点击查看额度详情';
 const heading=`<span class="limitName">${badge({provider:p},15)}${h(aliases[p])}${offline?dot('waiting'):busy&&lowest?dot('running'):''}</span>`;
 const brief=lowest?`<b>${leftPercent(lowest.percent)}</b>`:`<small>${empty}</small>`;
 const wide=!!(groups.length>1&&groups.length<=capacity&&!overflow);
 let body='';
 if(!lowest)body=`<span class="limitBlank">${empty}</span>`;
 else if(overflow)body=`<span class="limitMin">${limitLine(lowest,true)}</span>`;
 else body=groups.map(({name,members})=>`<span class="limitGroup">${name?`<span class="family clip">${h(limitTitle(name))}</span>`:''}
    <span class="limitRows">${members.map(l=>limitLine(l)).join('')}</span></span>`).join('');
 const min=lowest?`<small class="minWindow clip">${h(limitTitle(lowest.name))}</small>${tinyGauge(100-lowest.percent)}`:'';
 return btn('metricsDetail',`<span class="signalTitle">${heading}<small class="metricSense">${offline&&p==='gravity'?'账号剩余':overflow?'最低剩余':'剩余'}</small>
   <small class="narrowSense">最低剩余</small><span class="briefLimit">${brief}</span></span>
   <span class="limitGrid">${body}</span><span class="narrowLimit">${min}${brief}</span>`,
  p,'instrument quotaInstrument '+p+(wide?' wideLimits':''),hint);
}
// DeepSeek returns independent monetary balances. Preserve decimal strings,
// including trailing zeroes and debt. Never derive money from token counts.
function dshBalance(){
 const active=providerKeys().includes('dsh'),raw=active&&S.providers.dsh?.balance;
 const labels={missing:'未录入密钥',idle:'待查询',loading:'查询中',ready:'余额',error:'查询失败'};
 const valid=typeof raw?.status==='string'&&Object.hasOwn(labels,raw.status);
 const status=valid?raw.status:!active?'off':raw?'error':S.preferences?.credentials?.dsh?'idle':'missing';
 const amount=v=>typeof v==='string'&&/^-?(0|[1-9]\d{0,11})(\.\d{2,12})?$/.test(v)?
  (v.includes('.')?v:v+'.00'):'';
 const stamp=ms=>Number.isSafeInteger(ms)&&ms>0&&ms<8.64e15?ms:0;
 const items=[];
 if(valid&&['loading','ready','error'].includes(status)&&Array.isArray(raw.items)&&raw.items.length<=2){
  for(const row of raw.items){
   const currency=row?.currency;
   const total=amount(row?.total),granted=amount(row?.granted),toppedUp=amount(row?.toppedUp);
   if(!['CNY','USD'].includes(currency)||items.some(i=>i.currency===currency)||!total||!granted||!toppedUp){
    items.length=0;break;
   }
   items.push({currency,total,granted,toppedUp});
  }
 }
 const sampledAt=stamp(raw?.sampledAt),expiresAt=stamp(raw?.expiresAt);
 const expired=!!items.length&&(!sampledAt||!expiresAt||expiresAt<=Date.now());
 const previous=!!items.length&&(status!=='ready'||expired);
 const invalid=status==='ready'&&!items.length;
 const insufficient=!!items.length&&raw.available===false;
 const label=!active?'未启用':invalid?'金额无效':status!=='ready'?labels[status]:
  expired?'已过期':insufficient?'余额不足':labels.ready;
 const detail=!active?'启用并保存 dsh 后可查询余额。':invalid?'未收到有效金额，请重新查询。':
  status==='missing'?'请在设置中录入 DeepSeek API Key。':
  valid&&status==='error'&&typeof raw.detail==='string'?raw.detail.slice(0,180):'';
 const time=items.length?(sampledAt?at(sampledAt,true):'时间未知'):'';
 const tone=invalid||status==='error'||insufficient&&!previous?'balanceAlert':previous||status==='missing'?'balanceMuted':'';
 return {items,label,detail,time,previous,expired,insufficient,tone,status,
  canRefresh:active&&status!=='missing'&&status!=='loading'};
}
function balanceInstrument(){
 const b=dshBalance();
 const status=b.previous?'上次 · '+b.label:b.label;
 const flag=b.previous?'上次<span class="balanceExtra"> · '+h(b.label)+'</span>':
  b.insufficient?'<span class="balanceExtra">余额</span>不足':h(status);
 const summary=b.items.map(r=>r.currency+' '+r.total+'　赠金 '+r.granted+'　充值 '+r.toppedUp).join('\n');
 const hint=['dsh / DeepSeek Harness · '+status,summary,b.time&&'更新时间 '+b.time,b.detail,'点击查看余额详情'].filter(Boolean).join('\n');
 const totals=b.items.map(r=>`<span class="balanceFigure"><small>${r.currency}</small><b class="clip">${r.total}</b></span>`).join('');
 return btn('metricsDetail',`<span class="balanceHeading"><span class="limitName">${badge({provider:'dsh'},15)}dsh</span>
   <small class="balanceFlag">${flag}</small></span>
   ${totals?`<span class="balanceFigures">${totals}</span>`:''}`,
   'dsh','instrument quotaInstrument dsh balanceInstrument '+b.tone,hint);
}
// Drop a stale sample at its own deadline. This never queries a provider.
let expiresAt=0;
function scheduleLimitExpiry(){
 const now=Date.now();
 const deadlines=Object.values(S.providers).flatMap(info=>[info.limitUntil,...validLimits(info).map(l=>l.reset*1000)])
   .concat([S.providers.dsh?.balance?.expiresAt])
   .filter(ms=>Number.isFinite(ms)&&ms>now);
 const next=deadlines.length?Math.min(...deadlines):0;
 if(next===expiresAt)return;
 clearTimeout(expireLimits);expiresAt=next;
 if(next)expireLimits=setTimeout(()=>{expiresAt=0;syncLimitViews()},Math.min(2147483000,next-now+15));
}
function syncLimitViews(){
 instruments();
 if(ui.right==='quota')quotaPanel();
}
// A window can remain in front past a quota deadline. Only the next real
// interaction requests a recheck, never the expiry timer or a paint.
let lastExpiredReport='';
function recheckExpiredReport(send=post){
 if(!S.root||S.busy||document.hidden)return;
 const now=Date.now(),expired=barProviders.flatMap(key=>{
  if(!supportedSource(key))return [];
  const d=S.providers[key];
  if(!d?.limitUntil||d.loading||d.refreshing||d.quotaLoading||!d.limits?.length)return [];
  return d.limitUntil<=now||!validLimits(d).length?[key+':'+d.limitUntil]:[];
 });
 if(!expired.length)return;
 const signature=JSON.stringify([S.root,...expired]);
 if(signature===lastExpiredReport)return;
 lastExpiredReport=signature;
 send('activated');
}
for(const type of ['pointerdown','keydown']){
 document.addEventListener(type,e=>{if(e.isTrusted&&!e.repeat)recheckExpiredReport()},{passive:true});
}
function presenceStrip(usage){
 if(!S.root)return '';
 const desk=desktopState();
 const detail=desk.link==='本组未接入'&&['disabled','missing','unloaded'].includes(S.providers.cage?.bridge)?desk.plugin:desk.link;
 const desktop=btn('links',`${dot(desk.kind)}<span><span class="regionLead">Cage · </span>Claude Desktop</span>
   <b>${desk.title}</b><span class="presenceExtra">${detail}</span>`,'','presenceDesktop',desk.hint);
 const online=S.fs&&!S.fsPending,issue=S.fileAlert;
 const fileText=S.fsPending?'等待文件访问':!online?'监测未连接':issue?'文件同步提示':'文件监听中';
 const files=btn(!online&&!S.fsPending?'retryWatch':'feed',
   `${dot(online&&!issue?'done':'waiting')}<span>${fileText}</span>${online&&S.fsAt?`<time>${at(S.fsAt)}</time>`:''}`,
   'files','presenceFiles',issue||(fileText+(S.fsAt?' · 最近事件 '+at(S.fsAt,true):'')+' · 打开文件变更'));
 const agents=S.bees.map(b=>{
  const act=activityOf(b),awake=awakeLabel(b),ctx=contextInfo(b);
  const signal=act.kind==='sleep'?ico('sleep',12):dot(act.kind);
  const hint=`${b.name} · ${roles[b.role]} · ${provider(b)} · ${awake}${working(b)?'，工作中':''}\n${ctx.hint}`;
  return btn('metricsDetail',`<span class="clip">${h(b.name)}</span>
    <span class="presenceState ${act.kind}">${signal}${h(awake)}</span>
    ${usage?`<span class="presenceValue">${ctx.label}<span class="ctxLabel">上下文 </span>${ctx.brief}</span>`:''}`,b.id,'presenceMember',hint);
 }).join('');
 return `<div class="presenceStrip" role="group" aria-label="实时状态">
  ${providerKeys().includes('cage')?desktop:''}<div class="presenceMembers">${agents}</div>${files}</div>`;
}
window.addEventListener('focus',syncLimitViews);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)syncLimitViews()});
function instruments(){
 scheduleLimitExpiry();
 if($('prefBalance'))dom('prefBalance',balancePanel(true));
 const mode=S.metricsMode||'open',content=S.metricsContent||'all',bar=$('instruments');
 const collapsed=mode==='compact',visible=mode!=='hidden';
 dom('metricsSwitch',ico('bars',17));
 $('metricsSwitch').setAttribute('aria-expanded',String(visible));
 $('metricsSwitch').classList.toggle('on',visible);
 bar.hidden=!visible;
 if(!visible)return;
 bar.dataset.mode=mode;bar.dataset.content=content;
 const button=bar.contains(document.activeElement)?document.activeElement:null;
 const offset=bar.querySelector('.presenceMembers')?.scrollLeft||0;
 const keys=providerKeys();
 const measured=barProviders.filter(p=>keys.includes(p));
 if(keys.includes('dsh')&&S.providers.dsh?.balance)measured.push('dsh');
 const quota=content!=='usage'&&measured.length>0,usage=content!=='quota'||!measured.length;
 const actions=`<span class="metricTools">${ib('discover','retry','刷新连接与额度','','barRefresh',15)}
  ${ib('metricsMode',collapsed?'chevron':'fold',collapsed?'展开顶部栏':'收起顶部栏',collapsed?'open':'compact','barFold',15)}
  ${ib('metricsMode','close','隐藏顶部栏，可在顶栏柱形图按钮中恢复','hidden','barClose',14)}</span>`;
 dom('instruments',`<div class="instrumentRow">${usage?tokenInstrument():''}
   ${quota?`<div class="quotaGroup" data-count="${measured.length}">${measured.map(p=>p==='dsh'?balanceInstrument():quotaInstrument(p)).join('')}</div>`:''}
   ${usage?contextInstrument():''}${actions}</div>${collapsed?'':presenceStrip(usage)}`);
 const group=bar.querySelector('.presenceMembers');
 if(group&&offset&&group.scrollLeft!==offset)group.scrollLeft=offset;
 if(button&&!button.isConnected){
  const next=Array.from(bar.querySelectorAll('button')).find(b=>b.dataset.act===button.dataset.act&&
    (b.classList.contains('barFold')||b.dataset.id===button.dataset.id)&&b.className===button.className);
  next?.focus({preventScroll:true});
 }
}
