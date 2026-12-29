'use strict';
const $ = id => document.getElementById(id);
const dom = (id, html) => { const node=$(id); if(node._markup!==html){node.innerHTML=html;node._markup=html;} };
// Only the native host opts into Windows. Both hosts load the same offline bundle.
const onWindows=()=>window.__HIVEMIND_WINDOWS__===true;
const commandKey=e=>onWindows()?e.ctrlKey&&!e.altKey&&!e.metaKey:e.metaKey||e.ctrlKey;
const fileManager=()=>onWindows()?'文件资源管理器':'访达';
const quotaShortcut=()=>onWindows()?'Ctrl+Shift+U':'⌘⇧U';
const supportedSource=p=>!onWindows()||['codex','gravity','dsh','local'].includes(p);
function platformLabels(){
 if(!onWindows()||document.documentElement.dataset.platform==='windows')return;
 document.documentElement.dataset.platform='windows';
 $('folder').title='打开工作间 · Ctrl+O';
 $('preferences').title='个性化设置 · Ctrl+,';
 $('quotaFloat').title='显示或隐藏进度与额度悬浮窗 · '+quotaShortcut();
 $('add').title='添加蜜蜂 · 也可双击画布空白处或按 Ctrl+N';
 $('kbd').textContent='Ctrl+Enter 发送';
 $('send').title='发送 · Ctrl+Enter';
 $('view').setAttribute('aria-label','蜂群画布。双击空白处添加蜜蜂，左右拖动同级成员排序，拖动空白处平移，按住 Ctrl 滚动鼠标滚轮缩放。');
}
const h = text => String(text ?? '').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const roles = {king:"Supervisor", router:"Router", worker:"Worker", review:"Reviewer", liaison:"Liaison"};
const prefixes={king:'Supervisor',router:'Router',worker:'Bee',review:'Reviewer',liaison:'Liaison'};
function proposedName(role,id=''){
 const taken=new Set(S.bees.filter(b=>b.id!==id&&!(role==='king'&&b.role==='king'&&b.autoName)).map(b=>b.name.toLowerCase()));
 let n=1;
 while(taken.has((prefixes[role]+n).toLowerCase()))n++;
 return prefixes[role]+n;
}
const stages = {king:"规划分工",worker:"并行执行",review:"审查验收",liaison:"汇总交付",
                plan:"拆解目标",work:"执行分工",wrap:"汇总交付",approval:"逐级审批"};
const aliases={codex:"Codex",cage:"Claude Cage",gravity:"Antigravity",local:"本地模型",dsh:"DeepSeek Harness",peer:"外部接入"};
const textSource=p=>p==='local'||p==='dsh';
const providerKeys=()=>(S.preferences?.sources||['codex','gravity','cage',...['local','dsh'].filter(p=>S.preferences?.[p]?.enabled)]).filter(supportedSource);
const supervised=()=>S.preferences?.supervisorOnly!==false;
const liaisonTask=()=>supervised()?'起草':'起草或交付';
const privateRoom=()=>S.preferences?.privateMode===true;
const supervisor=()=>S.bees.find(b=>b.role==='king');
const states={idle:'待命',waiting:'等待中',running:'执行中',done:'已完成',error:'遇到问题',stopped:'已停止',paused:'暂停派工',skipped:'已跳过'};
const roleColors={king:'#d9830d',router:'#427aa8',worker:'#188664',review:'#8152d4',liaison:'#356bc4'};
const symbol={member:'person',link:'connect',chat:'message',change:'edit',activity:'pulse',status:'broadcast',error:'failed',stage:'layers',plan:'list',done:'check',stop:'stop',start:'start',child:'branch'};
let S={root:'',bees:[],children:[],events:[],messages:[],runs:[],files:[],approvals:[],providers:{},positions:{},transfers:[]};
const ui={target:'flow',selected:'',mode:'graph',feed:'events',right:'chat',scale:1,fit:true,x:0,y:0,folded:false,
          pop:'',dialog:'',progress:'',autoChat:true,unread:0,seen:false,opened:false,childClosed:new Set()};
const find = id=> S.bees.find(b=>b.id===id);
const title = id=> ({user:'你',flow:'流水线',system:'系统'})[id]||find(id)?.name||'已移除成员';
const provider = b => b.provider==='peer'?(aliases[b.client]||'外部接入'):aliases[b.provider];
const clocks=[false,true].map(day=>new Intl.DateTimeFormat('zh-CN',{...(day?{month:'2-digit',day:'2-digit'}:{}),hour12:false,hour:'2-digit',minute:'2-digit',second:'2-digit'}));
const at = (ms,day=false)=>ms&&Number.isFinite(ms)&&Math.abs(ms)<8.64e15 ? clocks[+day].format(ms) : '';
const duration = (run) => {if(!run?.start)return '—'; const n=Math.max(0,Math.round(((run.end||Date.now())-run.start)/1000)); return n<60 ? n+' 秒':Math.floor(n/60)+' 分 '+(n%60)+' 秒';};
const pct = u => u?.window && Number.isFinite(u.context) ? u.context*100/u.window : null;
const percent = x=> x==null?'—': x.toLocaleString('en-US',{maximumFractionDigits:1})+'%';
const leftPercent = used=>used>0&&used<.05?'&gt;99.9%':used>99.95&&used<100?'&lt;0.1%':percent(100-used);
const num = n=>Number.isFinite(n)?n.toLocaleString('en-US'):'—';
const compact=n=>n==null?'—':n>=1e6?(n/1e6).toFixed(2)+'M':n>=1000?(n/1000).toFixed(1)+'k':num(n);
function pathName(s){
 if(!onWindows())return s.split('/').pop();
 if(/^[a-z]:[\\/]$/i.test(s))return s;
 return s.split(/[\\/]/).filter(Boolean).pop()||s;
}
const dot=(s='')=>`<i class="dot ${s}"></i>`;
const chip=(text,cls='')=>`<span class="chip ${cls}">${h(text)}</span>`;
const connectionReady=info=>!!info?.available&&!info.loading&&(!info.configured||['responded','answered'].includes(info.probe?.status));
// A directory or network failure cannot tell us whether Code is signed in.
const codeState=info=>info?.codeStatus||(info?.codeLogin==='signed_in'?(info.authIssue?'conflict':'ready'):
 info?.codeLogin==='signed_out'?'signed_out':info?.codeLogin?'unknown':
 info?.authIssue?(info.authIssue.includes('未登录')?'signed_out':'unknown'):info?.available?'ready':'unknown');
const codeLabel=info=>({ready:'已登录',signed_out:'未登录',conflict:'账号待核对'})[codeState(info)]||'账号待确认';
const connectionLabel=info=>info?.authIssue?(info.desktopAccount==='ready'||info.codeStatus?'Code ':'')+codeLabel(info):
 info?.probe?.status==='failed'?'上次检查失败':
 info?.probe?.status==='answered'&&info.available?'上次调用成功':
 info?.probe?.status==='responded'&&info.available?'服务已响应':info?.configured?(info.available?'已配置':'待设置'):info?.loading?'检查中':info?.available?'已连接':
 info?.bound||info?.monitorBound?'等待启动':'待连接';
const btn=(action,body,id='',css='',hint='',disabled=false)=>`<button data-act="${action}" data-id="${h(id)}" class="${css}"${hint?' title="'+h(hint)+'" aria-label="'+h(hint)+'"':''}${disabled?' disabled':''}>${body}</button>`;
const ib=(a,icon,label,id='',extra='',size=16)=>btn(a,ico(icon,size),id,'icon '+extra,label);
const badge=(b,size=15)=>`<span class="brandGlyph ${h(b.provider)}" style="--g:${size}px" title="${h(provider(b))}">${({codex:ico("terminal",size-1),cage:ico("hex",size-1),gravity:ico("layers",size-1),local:ico("terminal",size-1),dsh:ico("layers",size-1),peer:ico("connect",size-1)})[b.provider]}</span>`;
const art=(b,motion=true)=>bee(b.role==='king'?-1:b.style, motion?activityOf(b).kind:'');
const empty=(icon,txt,desc='')=>`<div class="empty">${ico(icon,22)}<strong>${h(txt)}</strong>${desc?'<span>'+h(desc)+'</span>':''}</div>`;
const workspaceLocked=()=>!!(S.busy||S.configuring||S.preferences?.needsSetup);
function workspaceOptions(){
 const option=(action,icon,label,detail)=>btn(action,ico(icon,18)+
   `<span>${label}…<small>${detail}</small></span>`,'','workspaceOption','',workspaceLocked());
 return option('newWorkspace','folderadd','新建工作间','新建空文件夹，使用新团队')+
   (S.root?option('reuse','branch','沿用当前蜂群','保留角色和模型，从只读新会话开始'):'')+
   option('choose','folder','打开已有文件夹','已有工作间会保留原配置和对话');
}
function firstTaskSetup(lead){
 const recover=(heading,reason,action,label,id='')=>`<div class="welcome onboardingHelp">
   <div class="combArt">${art(lead||{role:'king'},false)}</div>
   <h3>${h(heading)}</h3><p title="${h(reason)}">${h(reason)}</p>
   <div class="starters">${btn(action,ico('sliders',15)+label,id,'soft','',workspaceLocked())}</div></div>`;
 if(!lead||!lead.enabled)return recover('先启用一位主管','在蜂群设置中选择或添加 Supervisor。','team','蜂群设置');
 const p=lead.provider,data=S.providers[p];
 if(data?.loading)return recover('正在检查 '+provider(lead),'可以先填写任务目标。连接状态会自动更新。','links','查看连接');
 if(lead.sourceDisabled)return recover('主管来源尚未接入','选择所需来源，也可以使用输入框上方的皇冠更换主管。','sources','选择接入的 Agent');
 if(textSource(p)&&(!data?.available||lead.autoIssue||data?.probe?.status==='failed')){
   const reason=data?.probe?.status==='failed'?'上次检索模型列表失败。检查本地服务和地址后重试，也可手动填写模型 ID。':
     lead.autoIssue||data?.detail||'设置模型后即可派工。';
   return recover('检查'+provider(lead),reason,'preferences','打开模型设置',p);
 }
 if(controlIssue(lead))return recover('连接主管 · '+provider(lead),lead.autoIssue||data?.detail||'选择来源，完成登录或绑定。','links','查看连接');
 const crew=S.bees.filter(b=>['worker','review'].includes(b.role)&&b.enabled&&!b.sourceDisabled);
 if(!crew.length)return recover('添加执行者或审查员','主管会拆分目标、核对成果并答复。至少需要一位 Worker 或 Reviewer 接手。','team','蜂群设置');
 if(!crew.some(b=>!b.autoIssue&&(b.provider==='peer'?b.listening:S.providers[b.provider]?.available)))
   return recover('组员尚未就绪','请先接通一位 Worker 或 Reviewer。简单问题也可以切到主管问答。','links','检查组员连接');
 return '';
}
function workspaceWelcome(member){
 const sel=S.root&&member;
 if(S.root&&!sel&&supervised()&&isAuto()){
   const setup=firstTaskSetup(currentLead());
   if(setup)return setup;
 }
 const textOnly=S.root&&(sel?textSource(sel.provider):S.bees.filter(b=>b.enabled&&!b.sourceDisabled).every(b=>textSource(b.provider)));
 const avatar=sel?art(sel):art(supervisor()||{role:'king'},false);
 const title=!S.root?'从一个文件夹开始':sel?'与'+h(sel.name)+'单独沟通':'蜂群主对话';
 const hint=!S.root?'在系统窗口中点“新建文件夹”，命名后选中它。也可以打开已有项目。':
   textOnly?'当前成员只处理文字。请粘贴材料或描述目标，无法直接读取项目文件。':
   sel?'下方消息只交给这位成员。组内转发会保留来源。':
   supervised()?'在下方写出想做的项目和交付物，主管会分工并向你汇报。':
   '工作间已打开，尚未发起任务。输入目标，或选择下方草稿开始。';
 const actions=!S.root?
   btn('newWorkspace',ico('folderadd')+'新建工作间','','primary','',workspaceLocked())+
   btn('choose',ico('folder')+'打开已有文件夹','','soft','',workspaceLocked()):
   (sel?'':btn('draft',ico('list',15)+'规划新项目','我想做一个新项目。请先帮我明确目标、交付物和验收标准，再列出第一版的实施步骤。暂不修改文件。','starter'))+
   (textOnly?btn('draft',ico('file',15)+'分析材料','请阅读下方材料，提炼关键结论、证据和需要复核的部分。\n\n','starter'):
   btn('draft',ico('file',15)+'梳理项目结构','请只读梳理当前项目的结构、主要入口和运行方式，标明需要核实的部分。','starter')+
   btn('draft',ico('checkfile',15)+'审查本次变更','请审查当前工作区的变更，列出影响、风险和验证建议。不要改动文件。','starter'));
 return `<div class="welcome">
   <div class="combArt">${avatar}</div>
   <h3>${title}</h3><p>${hint}</p>
   <div class="starters${S.root?'':' workspaceStart'}">${actions}</div>
 </div>`;
}
// A job's outcome and a member's current activity are different. Every live
// surface, including the small portraits, uses the same snapshot projection.
function activityOf(b){
 if(b.sourceDisabled)return {kind:'off',text:'未接入'};
 if(b.managed&&b.owner&&b.status==='done'){
  if(b.review==='pending')return {kind:'waiting',text:'待核验'};
  if(b.review!=='approved')return {kind:'error',text:b.review==='rejected'?'已退回':'已中断'};
  return {kind:'sleep',text:'已核验'};
 }
 const watched=b.tracking||b.observing;
 const remote=watched&&b.remoteStatus;
 if(remote==='waiting')return {kind:'waiting',text:'等待中'};
 if(b.status==='running'||remote==='running')return {kind:'running',text:'工作中'};
 if(b.enabled!==false&&!b.owner&&b.provider==='cage'&&S.providers.cage?.authIssue)
   return {kind:'waiting',text:connectionLabel(S.providers.cage)};
 if(b.status==='error'||remote==='error')return {kind:'error',text:'异常'};
 const run=S.swarming&&S.runs[0];
 const pending=run?.mode==='auto'&&run.stage==='work'&&!b.owner&&(
   run.leader===b.id||run.steps?.some(s=>s.member===b.id&&s.status==='waiting'));
 if(b.status==='waiting'||b.queued||pending){
   const paused=S.paused&&b.provider!=='peer'&&(pending||run?.participants?.[b.id]);
   return {kind:'waiting',text:paused?'已暂停':b.queued?'排队中':'等待中'};
 }
 if(b.provider==='peer'&&b.unread)return {kind:'waiting',text:'未读 '+b.unread};
 if(b.provider==='peer'&&b.client==='cage'&&S.cageDesktop==='asleep')
   return {kind:'off',text:'未唤醒'};
 if(b.provider==='peer'&&b.desktopAuto&&!S.preferences?.cageDesktopAuto)
   return {kind:'off',text:'接入已关闭'};
 if(b.provider==='peer')return {kind:'off',text:b.listening?'接收中':'已配对'};
 if(b.enabled===false)return {kind:'off',text:'未参与'};
 const engine=S.providers[b.provider];
 if(S.root&&(engine?.available===false||engine?.probe?.status==='failed'))return {kind:'waiting',text:connectionLabel(engine)};
 if(!b.owner&&S.root&&b.session&&!remote&&(!engine||engine.loading&&!engine.available))
   return {kind:'unknown',text:'确认中'};
 // A closed status stream explicitly reports unknown after tracking is off.
 if(b.remoteStatus==='unknown'||((watched||b.attached||b.codexInUse)&&!remote&&b.status==='idle'))
   return {kind:'unknown',text:'状态未知'};
 return {kind:'sleep',text:'休眠'};
}
const working=b=>activityOf(b).kind==='running';
function awakeLabel(b){
 if(b.sourceDisabled)return '未接入';
 const s=activityOf(b);
 if(s.kind==='running')return '已唤醒';
 if(s.kind==='sleep'&&b.status==='idle'&&!b.session&&!b.usage&&!b.start&&!b.owner)return '未唤醒';
 if(s.kind==='waiting'&&b.remoteStatus==='waiting')return '等待输入';
 if(b.provider==='peer'&&!b.listening&&s.text==='已配对')return '未监听';
 return s.text;
}
function desktopState(){
 const info=S.providers.cage||{},state=info.cageDesktop==='awake'&&!S.cageDesktop?'awake':S.cageDesktop;
 const peers=S.bees.filter(b=>b.provider==='peer'&&b.client==='cage'&&!b.sourceDisabled);
 const title=state==='awake'?'已唤醒':state==='asleep'?'未唤醒':'状态未知';
 const signed=info.desktopAccount==='ready',account=signed?'已登录':info.desktopAccount==='signed_out'?'未登录':'登录待确认';
 const project=info.desktopProject,p=project?.project;
 const matched=project?.state==='ready'&&typeof p==='string'&&p.length<=1024&&
   (!p||(!/^(?:~|[a-z]:)/i.test(p)&&!/[\\\x00-\x1f]/.test(p)&&p.split('/').every(v=>v&&v!=='.'&&v!=='..')));
 const plugin=({unloaded:'插件未加载',disabled:'插件未启用',missing:'插件未安装',loaded:'插件已加载'})[info.bridge]||'插件状态未知';
 const auto=S.preferences?.cageDesktopAuto===true,kind=info.desktopLink;
 const usable=!!(matched&&S.root&&S.relay&&!privateRoom()&&info.shared&&info.mounted!==false&&!info.mountPending&&
   info.bridge==='loaded'&&state==='awake'&&signed&&!onWindows());
 const paired=kind==='paired'||peers.some(b=>!b.desktopAuto);
 const suspended=!paired&&peers.some(b=>b.desktopAuto);
 const listening=usable&&paired&&peers.some(b=>b.listening&&(!b.desktopAuto||kind==='paired'&&auto));
 const prepared=usable&&auto&&kind==='ready'&&info.bridgeVerified===true;
 const connected=usable&&(prepared||paired);
 const link=privateRoom()?'临时协作已暂停接入':project?.state==='switch'?'项目待切换':
  info.mounted===false?'目录待确认':listening?'接收中':paired?'已配对，未监听':
  prepared?'自动接入已就绪':kind==='revoked'?'已撤销配对':kind==='conflict'?'配对待核对':
  suspended&&!auto?'自动接入已关闭':suspended?'自动配对已暂停':
  usable?'待配对':'桌面对话未接入';
 return {title,link,plugin,account,signed,usable,auto,prepared,connected,paired,listening,suspended,relative:p,
   kind:state==='awake'?'done':state==='asleep'?'idle':'unknown',
   hint:'Cage 内的 Claude Desktop '+account+' · '+title+' · '+plugin+' · '+link+'。Claude Code 的授权单独检测。'};
}
function contextInfo(b){
 const u=b.usage||{},value=pct(u),has=Number.isFinite(u.context);
 const label=has?(b.contextLive?'本轮':'上次'):'';
 const time=at(u.contextAt||u.at,true);
 const brief=has?(value===null?compact(u.context):percent(value)):'未上报';
 const size=has?(num(u.context)+(u.window?' / '+num(u.window):'')+' Token'):'未上报';
 const hint=has?label+'上下文 '+size+(value==null?' · 上限未知':' · '+brief)+(time?' · '+time:''):'上下文未上报';
 return {label,time,brief,size,hint,value,has};
}
const activityKey=b=>b.owner?'child/'+b.owner+'/'+b.id:'member/'+b.id;
const lastOutcome=b=>b.status==='done'?'上一轮已完成':b.status==='stopped'?'上一轮已停止':
 b.status==='idle'&&b.lastOutcome==='error'?'上一轮异常':'';
function modelLabel(name,p='codex'){
 const native=S.providers[p]?.models?.find(m=>m.id===name)?.label;
 if(native&&name)return native;
 return String(name||'').replace(/^claude-(opus|sonnet|haiku|fable)-(\d+)-(\d+)$/i,
   (_,kind,major,minor)=>'Claude '+kind[0].toUpperCase()+kind.slice(1)+' '+major+'.'+minor);
}
function labelOf(b){
 if(b.provider==='peer')return '事件通道';
 const choice=S.providers[b.provider]?.models?.find(m=>m.id===(b.model||''));
 if(choice?.resolved)return modelLabel(choice.resolved,b.provider)+' · '+(b.model?'自动':'账号默认');
 if(b.model)return modelLabel(b.model,b.provider);
 if(textSource(b.provider))return S.preferences?.[b.provider]?.model||(b.provider==='dsh'?'deepseek-flash':'待选模型');
 if(b.provider==='cage')return '账号默认';
 return b.usage?.model?modelLabel(b.usage.model,b.provider):'账号默认';
}
function activityBadge(b,{kind,text}){
 const outcome=kind==='sleep'&&lastOutcome(b);
 const icon=kind==='sleep'?ico('sleep',12):dot(kind);
 return `${icon}${h(text)}${b.queued?' · +'+h(b.queued):''}${outcome?'<small class="lastOutcome">'+outcome+'</small>':''}`;
}
function status(b){
 if(b.blocker)return '<span class="state waiting" title="该轮规划没有派出任务，当前账号状态请看测试连接">'+dot('waiting')+'规划受阻</span>';
 // A history row can contain a copy of the same member, even with the same ID.
 if(!S.bees.includes(b)&&!S.children.includes(b))
   return `<span class="state ${h(b.status)}">${dot(h(b.status))}${h(states[b.status]||states.idle)}</span>`;
 const state=activityOf(b);
 return `<span class="state ${state.kind}" data-live="${h(activityKey(b))}">${activityBadge(b,state)}</span>`;
}
function refreshDetailActivity(){
 // The modal stays open while new state packets arrive. Only touch its badges
 // so text selection, keyboard focus and scroll position survive a change.
 if(ui.dialog!=='detail'&&ui.dialog!=='child')return;
 const live=new Map([...S.bees,...S.children].map(b=>[activityKey(b),b]));
 for(const el of $('modalContent').querySelectorAll('.state[data-live]')){
   const b=live.get(el.dataset.live);
   if(!b){dismiss();return}
   const state=activityOf(b),markup=activityBadge(b,state);
   if(el._markup!==markup){
     el.className='state '+state.kind;
     el.innerHTML=markup;el._markup=markup;
   }
 }
 const usage=$('detailUsage');
 if(usage){
  const b=find(usage.dataset.member);
  if(b)dom('detailUsage',usageRow(b));
 }
}
const roleTag=b=>`<span class="role ${b.role}">${h(roles[b.role])}</span>`;
function repairButtonState(){
 const el=$('repairConnections');
 const blocked=!S.root||S.preferences?.needsSetup?'请先选择 Agent 并打开工作间。':
  S.approvals?.length?'请先处理待确认的请求。':
  S.busy||S.stopping||S.configuring||ui.progress?'当前任务完成后可检查并修复。':'';
 el.disabled=!!blocked;
 el.title=blocked||'检查已接入的来源，修复已授权的连接。更改项目分工前会征求同意，不会发送任务。';
}
function header(){
 platformLabels();
 const ps=providerKeys().map(p=>S.providers[p]).filter(Boolean);
 const ready=ps.filter(p=>connectionReady(p)||p===S.providers.cage&&!p.loading&&desktopState().connected).length;
 const staged=ps.filter(p=>p.available&&p.configured&&!p.probe).length;
 const checking=ps.some(p=>p.loading);
 dom('folder',ico('folder',18)+`<span class="clip">${h(S.root?pathName(S.root):'选择工作间')}</span>`+ico('chevron',14));
 $('folder').title=onWindows()?(S.root||'打开文件夹')+' · Ctrl+O':S.root||'打开文件夹 · ⌘O';
 const restricted=!checking&&desktopSetup.blockedDefault();
 const count=ready+' / '+providerKeys().length;
 const status=checking?'检查连接':restricted?count+' · 隔离受限':providerKeys().length?(staged?ready+' 就绪 · '+staged+' 已配置':count+' 已就绪'):'选择 Agent';
 dom('links',dot(checking?'running':restricted?'waiting':ready?'done':'idle')+'<span>'+h(status)+'</span>'+ico('chevron',14));
 $('links').title=restricted?'本项目默认分工需要隔离执行，Antigravity 上次未通过隔离检查。点击展开详情，或在旁边一键检查并修复。':
  '点击展开连接详情，查看各 Agent 的状态与接入方法。';
 $('links').setAttribute('aria-label',status+'，展开连接详情');
 dom('repairConnections',ico('tool',15)+'<span>一键检查并修复</span>');
 repairButtonState();
 dom('pin',ico('pin',17));
 $('pin').classList.toggle('on',!!S.pinned);
 dom('preferences',ico('gear',17));
 $('preferences').classList.toggle('on',privateRoom());
 $('preferences').title='个性化设置 · '+(onWindows()?'Ctrl+,':'⌘,')+(privateRoom()?' · 临时协作已开启':'');
 dom('theme',ico(S.theme==='system'?'contrast':S.theme==='dark'?'moon':'sun',17));
 dom('quotaFloat',ico('float',17)+'<span>项目悬浮窗</span>');
 $('quotaFloat').classList.toggle('on',!!S.quotaVisible);
 $('quotaFloat').setAttribute('aria-pressed',String(!!S.quotaVisible));
 dom('sidebar',ico('panel',17));
 $('sidebar').setAttribute('aria-expanded',String(!ui.hidePanel));
 $('layout').classList.toggle('noPanel',!!ui.hidePanel);
 dom('team',ico('sliders',17));
 dom('add',ico('plus',17)+'添加蜜蜂');
 $('add').disabled=!!(S.busy||S.configuring);
 $('add').hidden=!!S.busy||!!flights.replay;
 $('pipelineControls').hidden=!!flights.replay;
 const groups=Object.create(null);
 for(const b of [...S.bees,...S.children]){
   const s=activityOf(b);
   (groups[s.kind]??=[]).push(b.owner?title(b.owner)+' / '+b.name:b.name);
 }
 const flow=S.runs[0];
 const micro=(key,caption,empty=false)=>{
   const members=groups[key]||[];
   if(!members.length&&!empty)return '';
   const tip=[caption,...members.slice(0,12),...(members.length>12?['…']:[])].join('\n');
   return `<span class="count ${key}" title="${h(tip)}">${key==='sleep'?ico('sleep',12):dot(members.length?key:'idle')}<b>${members.length}</b>${caption}</span>`;
 };
 const live=S.swarming&&flow;
 dom('headline',`<div class="heading"><h1>${ui.mode==='graph'?'蜂群画布':'蜂群成员'}</h1><span class="counts">
 ${micro('running','工作中',true)}${micro('sleep','休眠',true)}${micro('waiting','等待')}${micro('error','异常')}${micro('unknown','未知')}${micro('off','其他')}</span></div>`);
 dom('switch',btn('mode',ico('graph',15)+'画布','graph',ui.mode==='graph'?'active':'')+btn('mode',ico('list',15)+'成员','members',ui.mode==='members'?'active':''));
 for(const id of ['view','zoom','arrange'])$(id).hidden=ui.mode!=='graph';
 $('members').hidden=ui.mode==='graph';
 const boardHint=onWindows()?
  (S.root?'双击空白处添加 · Ctrl+滚轮缩放':'按 Ctrl+O 选择项目文件夹'):
  (S.root?'双击空白处添加 · 左右拖动同级成员排序':'选择或拖入项目文件夹');
 dom('pipelineControls',S.busy?
  (live?btn('run',`<b>${flow.done}/${flow.total}</b><span class="stageText">${h(S.paused?'已暂停':stages[flow.stage]||'派工中')}</span><span class="barMeter"><i style="width:${100*flow.done/flow.total}%"></i></span>`,flow.id,'progress','查看任务和文件进度')+btn('pause',ico(S.paused?'start':'pause',14)+(S.paused?'继续':'暂停'),'','soft'):'')+
  btn('stop',ico('stop',14)+(S.stopping?'停止中':'停止'),'','soft warning','停止派工和本机等待',S.stopping)
  :(ui.mode==='graph'?`<span class="boardHint">${boardHint}</span>`:''));
}
function branchRows(root,forGraph=false){
 let result=[],visited=new Set();
 function walk(b,depth){
  if(visited.has(b.id))return;
  visited.add(b.id);
  result.push({b,depth,native:false});
  const native=S.children.filter(c=>c.owner===b.id);
  const used=new Set();
  function add(c,level){
   if(used.has(c.id))return;
   used.add(c.id);result.push({b:c,depth:level,native:true});
   native.filter(n=>n.parent===c.id).forEach(n=>add(n,level+1));
  }
  native.filter(c=>!native.some(n=>n.id===c.parent)).forEach(c=>add(c,depth+1));
  native.forEach(c=>add(c,depth+1));
  if(!forGraph||b.role!=='king')S.bees.filter(m=>m.parent===b.id).forEach(c=>walk(c,depth+1));
 }
 walk(root,0);return result;
}
const columns=(forGraph=false)=>Object.keys(roles).map(role=>({role,rows:S.bees.filter(b=>b.role===role&&
 (!b.parent||(forGraph&&find(b.parent)?.role==='king')))})).filter(r=>r.rows.length);
function memberList(){
 dom('members',columns().flatMap(col=>col.rows.flatMap(root=>branchRows(root).map(({b,depth,native})=>{
 const label=native?(b.managed?'工作台子智能体':'Native Subagent'):(depth?'Subagent · ':'')+roles[b.role];
 const who=native?S.children.indexOf(b):b.id;
 return `<div class="memberRow" style="padding-left:${12+Math.min(depth,5)*22}px">${btn(native?'child':'select',
   `<div class="miniBee">${native?ico('branch'):art(b)}</div><div class="memberName"><b class="clip">${h(b.name)}</b><small>${h(label)}</small></div><div class="memberDesc"><b class="clip">${h(native?b.text:provider(b)+' · '+labelOf(b))}</b><small class="clip">${h(native?'':b.duty||b.summary||'未设置额外分工')}</small></div>${status(b)}`,who,'memberMain')}${native?'':ib('beeMenu','dots','成员操作',b.id)}</div>`;
 }))).join(''));
}
// Keep monetary decimals as strings. Never round a small charge to zero or
// count a cache read twice. The provider owns the reported token total.
const activityCount=n=>Number.isSafeInteger(n)&&n>=0;
const activityPrice=v=>typeof v==='string'&&/^\d+(?:\.\d+)?$/.test(v);
const activityNumber=new Intl.NumberFormat('en-US');
const activityScale=new Intl.NumberFormat('zh-CN',{notation:'compact',maximumFractionDigits:2});
const activityAuthor=e=>e.actorName||(e.bee?title(e.bee):'工作间');
function briefAmount(raw){
 if(raw.length<=11)return raw;
 const [whole,part='']=raw.split('.'),digits=whole+part,start=digits.search(/[1-9]/);
 if(start===-1)return '0';
 const significant=digits.slice(start).replace(/0+$/,'');
 const head=significant.slice(0,4);
 return (significant.length>4?'≈':'')+head[0]+(head.length>1?'.'+head.slice(1):'')+'e'+(whole.length-start-1);
}
function activityMeasure(m){
 if(!m)return {label:'无独立计量',hint:'本地动作或旧版记录，无独立计量。'};
 const running=m.status==='running',owner=m.owner===true,label=running?'本轮计量中':owner?'本轮结算':'同轮引用';
 const total=activityCount(m.total)?activityNumber.format(m.total):'';
 const value=total?m.total:activityCount(m.input)?m.input:m.output;
 const prefix=(m.partial?'已知':'')+(total?'':activityCount(m.input)?'输入':'输出');
 const count=n=>[prefix,n,'Token'].filter(Boolean).join(' ');
 const exact=total||(activityCount(value)?activityNumber.format(value):'');
 const token=exact?count(exact.length>12?'约 '+activityScale.format(value):exact):running?'Token 待回传':'Token 未提供';
 const currency={USD:'$',CNY:'¥',EUR:'€'}[m.currency];
 const basis=({reported:'上报',estimate:'估算',custom:'自订'})[m.basis]||'参考';
 const valid=typeof currency==='string'&&activityPrice(m.cost)&&(m.costMax==null||activityPrice(m.costMax));
 const range=valid&&m.costMax!=null;
 const amount=valid?m.currency+' '+m.cost+(range?' – '+m.costMax:''):'';
 const low=valid&&briefAmount(m.cost),high=range&&briefAmount(m.costMax);
 const price=valid?basis+' '+currency+low+(range?low===high?'（区间）':'–'+high:''):running?'费用待回传':'费用未知';
 const hint=[label,exact?count(exact):token,amount?basis+' '+amount:price,owner?'仅本条计入本轮':'同轮用量，不要累加'].join(' · ');
 return {label,token,price,hint,amount,range,total,owner};
}
function activityRow(e){
 const b=find(e.bee),name=activityAuthor(e),time=at(e.at);
 const info=activityMeasure(e.meter);
 const usage=`<span class="activityMeter"><span>${info.label}</span>${e.meter?
  `<b>${h(info.token)}</b><span>${h(info.price)}</span>`:''}</span>`;
 return btn('event',`<time>${time}</time><span class="activityOwner">${e.actorName?ico('branch',16):b?art(b,false):ico('hex',16)}<span class="clip">${h(name)}</span></span>
   <span class="noteIcon ${h(e.kind)}">${ico(symbol[e.kind]||'pulse',15)}</span>
   <span class="activityText clip">${h(e.text)}</span>${usage}${ico('next',14)}`,e.id,
   'entry activityEntry'+(e.meter?' measured':''),[time,name,e.text,info.hint].join(' · '));
}
function headerFeed(){
 const eventRows=S.events.filter(x=>!ui.selected||x.bee===ui.selected||x.owner===ui.selected||!x.bee);
 const transfers=(S.transfers||[]).filter(x=>!ui.selected||x.source===ui.selected||x.target===ui.selected);
 const groups=groupedRuns();
 const folders=[['events','pulse','动态',eventRows.length],['flow','flow','流转',transfers.length],['files','folder','文件变更',S.files.length],['runs','history','任务记录',groups.size]];
 dom('feedTabs',folders.map(([key,icon,text,n])=>btn('feed',ico(icon,15)+text+(n?`<small>${n}</small>`:''),key,ui.feed===key?'active':'')).join(''));
 const latest=transfers.at(-1)?.run;
 const playback=ui.feed==='flow'&&latest&&!S.busy&&!ui.selected&&!flights.replay?
   btn('playRun',ico('start',13)+'<span>回放本次</span>',latest,'mini playLatest','按发生顺序回放最近一次流水线'):'';
 dom('feedInfo', playback+(ui.selected?btn('unselect',`<span class="clip">${h(title(ui.selected))}</span>`+ico('close',12),'','clearFilter','取消成员筛选'):'')+(ui.feed==='files'&&S.root?ib('reveal','folder','在'+fileManager()+'中打开'):'')+ib('fold',ui.folded?'fold':'chevron',ui.folded?'展开':'收起'));
 $('layout').classList.toggle('folded',ui.folded);
 if(ui.folded)return;
 const items=ui.feed==='events'?eventRows.reverse().map(activityRow):ui.feed==='flow'?transferRows(transfers):null;
 if(items?.length){
  // New activity arrives at the top. Reuse unchanged rows and keep the
  // first visible receipt in place while the user reads older entries.
  const box=$('rows');
  const anchor=box.scrollTop>0?readingAnchor(box,box):null,top=anchor?.getBoundingClientRect().top;
  box._markup=null; // dom() still owns empty states and the other tabs.
  patchChat('rows',items);
  const shift=anchor?.isConnected?anchor.getBoundingClientRect().top-top:0;
  if(shift)box.scrollTop+=shift;
  return;
 }
 let rows='';
 if(ui.feed==='events'){
  if(S.root){
   rows=Object.entries(aliases).filter(([k])=>providerKeys().includes(k)).map(([p,name])=>{
    const info=S.providers[p]||{},wait=info.loading;
    const desktop=p==='cage'&&!onWindows()&&!wait&&!info.available&&desktopState();
    const linked=desktop?.connected;
    return btn('links',`<span class="activityOwner">${badge({provider:p},17)}${name}</span>
      <span class="activityText clip">${h(wait?'正在检查连接…':desktop?.signed?desktop.hint:info.detail||'等待检查')}</span>
      <small>${dot(wait?'running':linked||connectionReady(info)?'done':'waiting')}${linked?'Desktop 就绪':connectionReady(info)&&!wait&&!info.configured?'可派工':desktop?.signed?desktop.link:connectionLabel(info)}</small>`,'','entry providerEntry');
   }).join('');
  }
  if(!rows)rows=empty('pulse','尚无活动','打开工作间后会自动检查可用的 Agent。');
 }else if(ui.feed==='flow'){
  rows=empty('trace','还没有流转记录','派工、文件操作和交接会显示在这里。');
 }else if(ui.feed==='files'){
  rows=S.files.map((f,i)=>btn(f.kind?.startsWith('目录')?'reveal':'preview',`<time>${at(f.at,!!f.historical)||'已有'}</time>${ico(f.kind?.startsWith('目录')?'folder':'file',15)}<span class="activityText clip">${h(f.path)}</span>${f.source&&find(f.source)?chip(title(f.source)):''}${chip(f.git||f.kind)}${ico('next',14)}`,f.kind?.startsWith('目录')?'':i,'entry',
   f.historical?'历史任务曾观察到变更，点此查看当前文件或差异 · '+f.path:
    [f.git||f.kind,f.path,f.source&&find(f.source)?title(f.source):'',at(f.at)].filter(Boolean).join(' · '))).join('')||
   empty('checkfile','暂无可见文件变更',S.fileAlert||(S.fsPending?'正在等待系统允许文件访问。':S.fs?'正在接收项目文件事件。':'文件监测未连接。'));
  if(S.files.length&&S.fileAlert)rows='<div class="fileWarning">'+h(S.fileAlert)+'</div>'+rows;
 }else{
  rows=[...groups.values()].map(chain=>{
   const r=chain[0];
   const origin=chain.at(-1),label=taskTitle(origin);
   return btn('run',`<time>${at(r.start,true)}</time><span class="activityText runTitle">${h(label)}</span>
    ${chain.length>1?chip(chain.length+' 轮对话'):''}<small>${r.done}/${r.total} · ${duration(r)}</small>${status(r)}${ico('next',14)}`,r.id,'entry taskEntry',origin.text.slice(0,240));
  }).join('')||empty('history','还没有任务','任务和追问会一起保留在当前工作间。');
 }
 dom('rows',rows);
}

