'use strict';
// This is a view over the current room. Folding an exchange never changes the
// underlying messages, creates a client thread or starts a model.
const conversation={mode:'auto',leader:'',follow:'',folds:new Map()};
const helperChoices=[0,1,2,4,8,16];
const maxCalls=128;
function dispatchDefaults(preferences=S.preferences){
 const p=preferences?.dispatchDefaults;
 return {mode:p?.mode==='full'?'full':'auto',intent:['deliver','edit'].includes(p?.intent)?p.intent:'',
  teamwork:p?.teamwork==='shared'?'shared':'balanced',router:p?.router!==false,
  helperLimit:helperChoices.includes(p?.helperLimit)?p.helperLimit:null,
  callLimit:Number.isInteger(p?.callLimit)&&p.callLimit>=0&&p.callLimit<=maxCalls?p.callLimit:0};
}
function projectPlan(preferences=S.preferences){
 const p=preferences?.projectDispatch;
 return p?.valid&&p.revision&&Array.isArray(p.members)&&p.members.length&&p.defaults?p:null;
}
function roomDefaults(preferences=S.preferences){
 const plan=preferences?.projectDispatch;
 return plan?.defaults?dispatchDefaults({dispatchDefaults:plan.defaults}):dispatchDefaults(preferences);
}
function resetConversation(preferences=S.preferences){
 Object.assign(conversation,{mode:roomDefaults(preferences).mode,leader:projectPlan(preferences)?.leader||'',follow:''});conversation.folds.clear();
}
function restoreDispatchMode(fromSettings=false){
 const main=ui.target==='flow';
 if(conversation.follow||ui.progress)return;
 if(main?$('prompt').value||imageInput.has():drafts.get('flow'))return;
 const {mode}=roomDefaults();
 const leader=projectPlan()?.leader||'';
 if(conversation.mode===mode&&conversation.leader===leader)return;
 conversation.leader=leader;
 conversation.mode=mode;
 if(main){composeRecipient();if(fromSettings)sendState()}
}
const canLead=b=>!!b?.enabled&&b.provider!=='peer'&&(b.role==='king'||(!supervised()&&b.role==='worker'));
const currentLead=()=>canLead(find(conversation.leader))?find(conversation.leader):S.bees.find(b=>b.role==='king');
const isAuto=()=>ui.target==='flow'&&conversation.mode==='auto';
const liveRun=r=>['running','paused'].includes(r.status);
const foldedOpen=(key,initial)=>conversation.folds.get(key)??initial;
function foldSection(key,caption,content,initial=false,css='',action=''){
 const open=foldedOpen(key,initial);
 return `<div class="threadFold ${css}${open?' isOpen':''}">
  <button class="foldTrigger" aria-expanded="${open}" data-act="foldChat" data-id="${h(key)}">
   <span class="twisty">${ico('next',14)}</span>${caption}</button>
  ${action}${open?'<div class="threadInside">'+content()+'</div>':''}</div>`;
}
function toggleConversation(t,key){
 const box=$('inbox'),y=t.getBoundingClientRect().top;
 conversation.folds.set(key,t.getAttribute('aria-expanded')!=='true');
 rightPanel();
 const next=[...box.querySelectorAll('.foldTrigger')].find(el=>el.dataset.id===key);
 if(next){
  box.scrollTop+=next.getBoundingClientRect().top-y;
  next.focus({preventScroll:true});
  if(!matchMedia('(prefers-reduced-motion:reduce)').matches){
   next.parentElement.querySelector(':scope > .threadInside')?.animate([{opacity:0,transform:'translateY(-3px)'},{opacity:1,transform:'none'}],
     {duration:155,easing:'cubic-bezier(.2,.8,.25,1)'});
  }
 }
}
function chatItem(m,recipient=''){
 const b=find(m.from),mine=m.from==='user',text=m.text;
 const restore=mine&&find(m.to)?.provider==='codex'&&['异常','未发送','中断，未重发'].includes(m.delivery)?
   btn('restoreFailed','放回草稿',m.id,'textBtn','放回 '+title(m.to)+' 的输入框，不会立即发送'):'';
 return `<div class="chatItem ${mine?'mine':''}" data-message="${h(m.id)}">
  ${!mine?`<div class="chatAvatar">${b?art(b,false):ico('layers')}</div>`:''}
  <div class="chatBody">
  <div class="chatHead"><b class="clip">${h(m.name)}</b><span class="clip">${m.to!=='user'?'→ '+h(recipient||title(m.to)):''}</span><time>${at(m.at).slice(0,5)}</time></div>
  <div class="bubble">${mine&&Number.isInteger(m.imageCount)&&m.imageCount>0?
   `<div class="sentImages" title="只保留张数，后续如需看图请重新添加">${ico('image',14)}${m.imageCount} 张图片</div>`:''}${messageMarkdown(text.slice(0,1200))}${text.length>1200?btn('message','… 展开全文',m.id,'textBtn'):''}</div>
  <div class="msgActions">${m.pending&&find(m.to)?.replies?btn('resumeMail',find(m.to)?.returning?'回传中':'回传给 '+h(title(m.to)),m.to,'textBtn clip','可在下一轮自动传递',!!find(m.to)?.returning):m.delivery?h(m.delivery):m.passive?'来自原会话':m.to==='user'?'发给你':''}${restore}${ib('copyMsg','copy','复制消息',m.id,'',13)}${b&&b.role!=='router'?ib('select','chat','单独回复',b.id,'',13):''}</div>
  </div></div>`;
}
function streamItem(b){
 if(b.flowId&&S.runs.some(r=>r.id===b.flowId&&r.approval))return '';
 return `<div class="chatItem"><div class="chatAvatar">${art(b)}</div>
 <div class="chatBody"><div class="chatHead"><b>${h(b.name)}</b>${status(b)}</div>
 <div class="bubble streaming"><span id="stream-${h(b.id)}"></span><i></i></div></div></div>`;
}
function discussion(key,list,label='组内讨论'){
 if(!list.length)return '';
 const names=[...new Set(list.flatMap(m=>[m.from,m.to]).filter(id=>find(id)).map(title))];
 const attention=list.some(m=>m.pending||m.delivery==='等待确认');
 // A resolved receipt belongs to history, not the open action it replaced.
 if(attention)label=list.some(m=>m.pending)?'待回传':'等待确认';
 return foldSection((attention?'mail-':'chat-')+key,`${ico('message',14)}<b>${h(label)}</b><span class="clip">${h(names.join('、'))}</span><small>${list.length} 条</small>`,
   ()=>list.map(m=>chatItem(m)).join(''),attention,'sideChat');
}
function recordedEdits(run,member,step){
 if(!run.id)return [];
 const edits=(S.transfers||[]).filter(t=>t.run===run.id&&t.actor&&t.path&&t.phase==='done'&&
  ['write','edit','create','move','delete'].includes(t.kind)&&(!member||t.actor===member)&&(!step||t.step===step));
 return [...new Set(edits.map(t=>t.path))];
}
function compactNotice(run){
 if(!run.compacted||run.approval)return '';
 const n=run.retiredMessages;
 const message=Number.isSafeInteger(n)&&n>0?`已精简 ${n} 条内部消息，保留分工、回执和交付。`:'仅保留分工、回执和交付。';
 return `<p class="compactNotice">${message}</p>`;
}
const unverifiedEdit=run=>run.status==='done'&&run.verification==='unverified';
const retainedNote=(run,s)=>!run.compacted||['error','skipped','stopped'].includes(s.status)?s.note:'';
// A zero from the execution ledger is intentional. Only older runs need a
// count reconstructed from the shorter, rotating transfer history.
const receiptCount=value=>Number.isSafeInteger(value)&&value>=0?value:null;
function stepProof(run,s,fixedMember=''){
 if(run.approval)return '';
 const files=fixedMember?recordedEdits(run,fixedMember):s.member&&s.id?recordedEdits(run,s.member,s.id):[];
 const edits=receiptCount(fixedMember?s.work?.edits:s.edits)??files.length;
 const edit=run.intent==='edit',missing=s.status==='done'&&edit&&(s.write||s.deliverable);
 const outcome=edits?`<b>工具报告改动 ${edits} 个文件</b>${files.length<=edits?h(files.join('、')):''}${edit?' 回执记录了工具操作，结果仍需验收。':''}`:
   missing?'文件改动待核实。本步未收到成功写入的工具回执。':
   !fixedMember&&s.write&&s.status==='done'?'已收到回复，未收到本步成功修改文件的工具记录。':'';
 return (s.deliverable?`<p class="stepGoal"><b>交付与验收要求</b> ${h(s.deliverable)}</p>`:'')+
  (outcome?`<p class="stepGoal${!edits&&missing?' workNote waiting':''}">${outcome}</p>`:'');
}
// Read the run's own roster, never the current room. Older snapshots have
// individual steps but no counters. Only closed intervals contribute time.
function memberWork(run){
 const rows=[],auto=run.mode==='auto';
 const startedStep=s=>s.start>0||['running','done'].includes(s.status);
 for(const [id,p] of Object.entries(run.participants||{})){
  if(!p||!['worker','review','liaison'].includes(p.role))continue;
  const items=auto?(run.steps||[]).filter(s=>s.member===id):[p];
  const work=p.work||{},count=(key,fallback)=>Number.isSafeInteger(work[key])&&work[key]>=0?work[key]:fallback;
  const assigned=count('assigned',items.length);
  if(!assigned)continue;
  const total=state=>items.filter(s=>s.status===state).length;
  const elapsed=items.reduce((sum,s)=>sum+(s.start>0&&s.end>=s.start?s.end-s.start:0),0);
  const started=count('started',items.filter(startedStep).length);
  const edits=count('edits',null)??recordedEdits(run,id).length;
  const missing=items.filter(s=>s.status==='done'&&run.intent==='edit'&&(s.write||s.deliverable)&&
    !(receiptCount(s.edits)??(auto&&s.id?recordedEdits(run,id,s.id).length:edits))).length;
  rows.push({p,items,assigned,started,returned:count('returned',total('done')),failed:count('failed',total('error')),
    skipped:count('skipped',total('skipped')),stopped:total('stopped'),running:total('running'),
    elapsed:count('elapsedMs',elapsed),edits,missing,product:items.some(s=>s.deliverable&&startedStep(s))});
 }
 const team=rows.filter(r=>r.p.role!=='liaison'),started=team.filter(r=>r.started).length;
 return {rows,team,started,summary:`计划 ${team.length} 人 · 接手 ${started} 人`};
}
function workTime(row){
 if(!row.elapsed)return row.running?'进行中':'—';
 if(row.elapsed<1000)return '不足 1 秒';
 const seconds=Math.round(row.elapsed/1000);
 return seconds<60?seconds+' 秒':Math.floor(seconds/60)+' 分 '+seconds%60+' 秒';
}
function memberTable(run,work,detail=false,open){
 const {rows,team,summary}=work;
 if(!rows.length)return '';
 const mode=run.mode!=='auto'?'整条流水线':run.teamwork==='shared'?'多人协作':run.supervised&&run.teamwork==='balanced'?'按需分工':'自动派工';
 const spare=Object.entries(run.eligible||{}).filter(([id,p])=>id!==run.router&&p?.role!=='router'&&!run.participants?.[id]).map(([,p])=>p?.name).filter(Boolean);
 const head=detail?`<div class="workHead"><h3>组员分工</h3>${chip(mode)}
   <small>${rows.length!==team.length?'Worker 与 Reviewer · ':''}${summary}</small></div>`:'';
 const body=rows.map(row=>{
  const {p,items,assigned,started,returned,failed,skipped,stopped,edits,missing}=row;
  const notes=[failed&&`${failed} 步异常`,skipped&&`${skipped} 步跳过`,stopped&&`${stopped} 步停止`,
    row.running&&row.elapsed&&'仍在执行',edits&&`工具报告改动 ${edits} 个文件`,missing&&`文件改动待核实（${missing} 步）`].filter(Boolean);
  const subject=detail&&(items.map(s=>s.task).filter(Boolean).join(' · ')||p.assignment);
  const label=subject?`<small class="clip workSubject" title="${h(subject)}">${h(subject)}</small>`:'';
  const state=failed?'error':missing||stopped||skipped?'waiting':'';
  const note=`<span class="workNote ${state}">${notes.join(' · ')}</span>`;
  const reply=returned===assigned?'已回复':row.running?'执行中':liveRun(run)?'等待接手':'无回复记录';
  return `<tr><th scope="row" title="${h(p.name)} · ${roles[p.role]}"><span class="clip">${h(p.name)}</span>${detail?roleTag(p):''}${label}</th>
   <td>${assigned}</td><td>${started}</td><td>${returned}</td><td>${workTime(row)}</td>${detail?`<td>${notes.length?note:reply}</td>`:''}</tr>`+
   (!detail&&notes.length?`<tr class="workNoteRow"><td colspan="5">${note}</td></tr>`:'');
 }).join('');
 return `<section class="memberWork${detail?' full':''}">${head}
  <table aria-label="组员分工，按步骤统计"><thead><tr><th scope="col">组员</th>
    <th scope="col">计划</th><th scope="col">接手</th><th scope="col">回复</th>
    <th scope="col">${detail?'累计用时':'用时'}</th>${detail?'<th scope="col">执行记录</th>':''}</tr></thead>
   <tbody>${body}</tbody></table>
  ${detail?`<p>按步骤统计，累计用时只计已结束的步骤。收到回复不代表通过验收。</p>`:''}
  ${detail&&spare.length?`<details data-key="unassigned" ${open?.has('unassigned')?'open':''}><summary>未派工的候选人 · ${spare.length}</summary>
   <p>${h(spare.join('、'))}</p></details>`:''}</section>`;
}
// Historic names and status only. In particular, approval and compacted runs
// must never expose a helper's scratch work or a provisional answer.
function routingRecord(run,detail=false,open){
 const assistants=Array.isArray(run.assistants)?run.assistants:[];
 if(!run.router&&!run.helperLimit&&!assistants.length)return '';
 const name=id=>run.participants?.[id]?.name||run.eligible?.[id]?.name;
 const planner=run.router?name(run.router)||'独立 Router':name(run.leader)||'Supervisor';
 const total=assistants.length,limit=Number.isSafeInteger(run.helperLimit)?run.helperLimit:0;
 const summary=planner+' 分工'+(total||limit?' · 临时子智能体 '+total+(limit?' / '+limit:''):'');
 if(!detail)return `<div class="routingStatus">${h(summary)}</div>`;
 const verdicts={approved:'核验通过',rejected:'已驳回',pending:'待核验',blocked:'核验受阻'};
 const rows=assistants.map(a=>{
  const parent=name(a.owner)||'父级 Worker';
  const source=a.requestedBy==='worker'?'父级 '+parent+' 发起':(a.requestedBy==='router'?planner+' 发起 · ':'')+'父级 '+parent;
  const review=Object.hasOwn(verdicts,a.review)?verdicts[a.review]:'暂无核验记录';
  const tone=a.review==='approved'?'done':['blocked','rejected'].includes(a.review)?'error':'waiting';
  const progress=a.status==='done'?'':states[a.status]||'';
  const tokens=Number.isSafeInteger(a.usage?.total)?num(a.usage.total)+'\u00a0Token':'';
  return `<li class="helperMember">
    <b>${h(a.name||'临时子智能体')}</b><span class="state ${tone}">${dot(tone)}${review}</span>
    <span>${h([source,progress,tokens].filter(Boolean).join(' · '))}</span>
   </li>`;
 }).join('');
 const list=rows?`<ul>${rows}</ul>`:'';
 return `<section class="routingRecord" aria-label="本轮分工和父级核验">
   <b>${h(summary)}</b><span>受控临时会话 · 全员只读${total?' · 父级核验':''}</span>
   ${total>4?`<details data-key="assistants" ${open?.has('assistants')?'open':''}><summary>查看发起人和父级核验</summary>${list}</details>`:list}
  </section>`;
}
function dispatchRecord(run,detail=false){
 const b=run.budget,w=run.work;
 const calls=b&&[b.limit,b.used,b.remaining,b.required].every(value=>receiptCount(value)!==null);
 const ended=w&&!liveRun(run)&&[w.elapsedMs,w.activeMs,w.memberMs].every(value=>receiptCount(value)!==null);
 if(!calls&&!ended)return '';
 const timing=(name,ms)=>`<span title="${num(ms)} 毫秒">${name} ${ms===0?'0 秒':workTime({elapsed:ms})}</span>`;
 const explain='只统计已接手的分工。组员执行合并重叠时段，成员累计逐人相加。两项均不含主管规划与汇总、额外审批和独立助手。';
 return `<section class="dispatchRecord" aria-label="工作台调用与用时">
  ${calls?`<div><b>工作台调用 ${b.used} / ${b.limit} 轮</b><span>剩余 ${b.remaining} 轮</span>
   <span${b.required>b.limit?' class="overLimit"':''}>${run.stage==='plan'&&b.required===1&&liveRun(run)?'规划需':'计划需预留'} ${b.required} 轮${b.required>b.limit?' · 超限':''}</span></div>`:''}
  ${ended?`<div title="${explain}">${timing('任务总用时',w.elapsedMs)}${timing('组员执行',w.activeMs)}${timing('成员累计',w.memberMs)}</div>`:''}
  ${detail?`<p>${calls?'调用按工作台派出的适配器回合计，与 API 账单分开统计。':''}${ended?explain:''}</p>`:''}
 </section>`;
}
function taskEvidence(run,detail=false,open,work){
 const routing=(detail?dispatchRecord(run,true):'')+routingRecord(run,detail,open);
 if(run.approval)return detail?routing+approvalTrail(run,true):'';
 work??=memberWork(run);
 const {rows,team}=work,auto=run.mode==='auto',planning=liveRun(run)&&['plan','king'].includes(run.stage);
 const skill=run.skill==='hivemind-supervisor'&&run.supervised;
 if(run.blocker)return routing+(skill&&detail?supervisorBrief():'')+`<div class="taskProblem">本轮规划受阻 · 未派出子任务<br>${h(run.blocker)}</div>`;
 if(planning&&!detail)return routing||(skill?`<div class="taskEvidence"><span>主管技能 · 正在规划分工</span></div>`:'');
 const lines=[],names=group=>group.map(r=>r.p.name).join('、');
 const line=(text,warning=false)=>lines.push(`<span${warning?' class="workNote waiting"':''} title="${h(text)}">${h(text)}</span>`);
 if(!detail){
  const producers=team.filter(r=>r.product),workers=team.filter(r=>r.started&&r.p.role==='worker');
  const review=team.filter(r=>r.started&&r.p.role==='review');
  const handled=producers.length?'负责产物 · '+names(producers):workers.length?'Worker 接手 · '+names(workers):'';
  if(handled||review.length)line([handled,review.length?'复核 · '+names(review):''].filter(Boolean).join('　'));
  else if(auto&&!run.steps?.length&&run.status==='done'&&!run.supervised&&run.participants?.[run.leader])line('负责人直接答复');
  const writers=rows.filter(r=>r.edits);
  const evidence=writers.map(r=>`工具报告改动 ${r.edits} 个文件 · ${r.p.name}`);
  const pending=run.verification==='unverified'||rows.some(r=>r.missing)||(!writers.length&&run.intent==='edit'&&run.status==='done');
  if(pending)evidence.unshift('文件改动待核实');
  if(evidence.length)line(evidence.join('　'),pending);
 }else{
  if(run.verification==='unverified'&&!rows.some(r=>r.missing))line('部分写入步骤没有成功回执，请核对项目文件。',true);
  else if(run.intent==='edit'&&run.status==='done'&&!rows.some(r=>r.edits||r.missing))line('已收到回复，文件改动待核实。',true);
  if(run.changes?.length)line('任务期间观察到 '+run.changes.length+' 个路径变化，单凭磁盘记录无法判断作者。');
 }
 const extra=detail?(skill?supervisorBrief():'')+memberTable(run,work,true,open):'';
 return routing+extra+(lines.length?`<div class="taskEvidence${detail?' full':''}">${lines.join('')}</div>`:'');
}
function autoStep(run,s,i,notes){
 const p=run.participants?.[s.member],b=find(s.member);
 const deps=(s.after||[]).map(id=>run.steps.findIndex(v=>v.id===id)+1).filter(Boolean).join('、');
 const current=liveRun(run)&&b&&b.flowId===run.id&&b.step===s.id&&b.status==='running';
 const part=notes.filter(m=>m.step===s.id);
 const note=!current&&retainedNote(run,s);
 const details=()=>`${s.task?'<p class="stepTask">'+h(s.task)+'</p>':''}${stepProof(run,s)}
   ${deps?'<div class="fine">依赖步骤 '+h(deps)+'</div>':''}
   ${part.map(m=>chatItem(m)).join('')||(note?`<p class="stepNote">${h(note)}</p>`:'')}
   ${current?streamItem(b):''}`;
 const heading=`<span class="stepNumber ${h(s.status)}">${s.status==='done'?ico('check',13):i+1}</span>
   <span class="stepLabel"><b class="clip">${h(p?.name||'历史成员')}</b><span class="clip">${h(s.task)}</span></span>
   <span class="stepState ${h(s.status)}">${dot(h(s.status))}${h(states[s.status]||'等待')}</span>`;
 if(run.compacted&&!s.task&&!details().trim())return `<div class="retiredStep">${heading}</div>`;
 return foldSection((run.compacted?'record-':'work-')+run.id+'-'+s.id,heading,details,s.status==='error'||current,'stepFold');
}
// Only the server can publish changes. Neither a successful model call nor an
// approved proposal alone constitutes a project write.
function approvalState(run){
 const a=run.approval,text=a.textOnly===true;
 const current=a.edges?.find(e=>e.status==='reviewing'),target=current?.target;
 if(text&&a.status==='approved')return {title:'终审通过',state:'done',action:'结果'};
 if(!text&&a.status==='published')return {title:'已应用到项目',state:'done',action:'结果'};
 if(a.status==='rejected'||a.status==='blocked'){
  const title=a.status==='rejected'?'已驳回':'审批受阻';
  return {title:title+(text?'':'，未写入项目'),state:'error',action:a.status==='rejected'?'已驳回':'受阻'};
 }
 if(a.status==='approved')return {title:'已批准，待应用',state:'waiting',action:'待应用'};
 if(a.status==='reviewing')return {title:target==='folder'?'正在应用到项目':
  target&&target===a.supervisor?'主管终审中':current?.step==='独立复核'?'独立复核中':'逐级复核中',state:'running',action:'进度'};
 return {title:'等待审批',state:'waiting',action:'进度'};
}
function approvalOutcome(run){
 const {title,state}=approvalState(run);
 return `<span class="state ${state}">${dot(state)}${title}</span>`;
}
function publicApproval(a,m){
 return (a.textOnly===true?a.status==='approved':a.status==='published')&&m.from===a.supervisor&&
  m.stage==='final'&&m.to==='user'&&!m.internal&&m.text?.trim();
}
function approvalDelivery(run,items){
 return items.findLast(m=>publicApproval(run.approval,m))?.text||approvalState(run).title;
}
function returnableBatch(run){
 const a=run?.approval;
 return !!(S.swarming&&!S.stopping&&run?.id&&S.runs[0]?.id===run.id&&run.protected===true&&!run.dispatchBlocked&&liveRun(run)&&
   typeof a?.revision==='string'&&a.revision.trim()&&['pending','reviewing'].includes(a.status));
}
function batchReturnButton(run){
 if(!returnableBatch(run))return '';
 return `<button class="returnBatch" data-act="returnBatch" data-id="${h(run.id)}"
  data-revision="${h(run.approval.revision)}">退回本批</button>`;
}
function confirmBatchReturn(button,id){
 // Bind both the click and the confirmation to the originally rendered
 // revision. A later snapshot can replace either the job or just its version.
 const root=S.root,revision=button.dataset.revision;
 const valid=()=>{
  const run=S.runs[0];
  return root===S.root&&returnableBatch(run)&&run.id===id&&run.approval.revision===revision;
 };
 const stale=()=>toast('审批状态或版本已变化，未发送退回请求。',true);
 if(!valid())return stale();
 const run=S.runs[0];
 confirmDo('退回本批？',`<p class="confirmGoal">${h(taskTitle(run))}</p>
   <p>本次只退回下方版本。生效后，${run.approval.textOnly?'本批将停止交付':'本批提案不会写入项目'}。已派出的调用仍计入用量。</p>
   <p class="fine">审批版本 · ${h(revision)}</p>`,
  ()=>valid()?post('returnBatch',{run:id,revision}):stale(),'确认退回',true);
}
function approvalTrail(run,detail=false){
 const a=run.approval,edges=a.edges||[],files=a.textOnly?[]:a.files||[];
 const name=id=>id==='folder'?'项目':run.participants?.[id]?.name||run.eligible?.[id]?.name||find(id)?.name||'历史成员';
 const stopped=a.status==='rejected'||a.status==='blocked';
 const labels={pending:stopped?'未进行':'待处理',reviewing:'进行中',approved:'已批准',rejected:'已驳回',blocked:'受阻',published:'已应用'};
 const folder={pending:stopped?'未写入':'等待写入',reviewing:'正在写入',approved:'已批准，待写入',rejected:'已驳回',blocked:'写入受阻',published:'已写入'};
 let batch=0;
 const hops=edges.map((e,i)=>{
  const state=Object.hasOwn(labels,e.status)?e.status:'pending';
  const stage=e.target===a.supervisor?'终审':e.step==='独立复核'?'独立复核':'上级审批';
  const index=e.step?run.steps?.findIndex(s=>s.id===e.step):-1;
  const step=index>=0?'步骤 '+(index+1)+' · ':'';
  const caption=e.target==='folder'?folder[state]:step+stage+' · '+labels[state];
  // One gate can sign for many direct reports. List every real edge but
  // attach a shared decision to the batch only once.
  const next=edges[i+1];
  const grouped=e.reason&&next&&next.target===e.target&&next.status===e.status&&next.step===e.step&&next.reason===e.reason;
  batch++;
  const decision=e.reason&&!grouped?`<span>${batch>1?'以上 '+batch+' 项 · ':''}${h(e.reason)}</span>`:'';
  if(!grouped)batch=0;
  return `<li class="approvalEdge ${state}${grouped?' grouped':''}">
   <div><b><bdi>${h(name(e.source))}</bdi> → <bdi>${h(name(e.target))}</bdi></b><small>${caption}</small></div>${decision}</li>`;
 }).join('');
 const reason=a.reason&&!edges.some(e=>e.reason===a.reason)?`<div class="approvalReason">${h(a.reason)}</div>`:'';
 const checks=Number.isSafeInteger(a.checks)&&a.checks>0?`<small>已核验 ${a.checks} 轮</small>`:'';
 const revision=a.revision?`<small title="${h(a.revision)}">版本 ${h(a.revision.slice(0,12))}</small>`:'';
 return `<section class="approvalTrail${detail?' full':''}" aria-label="审批进度">
  <div class="approvalHead"><b>${a.textOnly?'交付审批':'文件审批'}</b>${checks}${revision}${detail?batchReturnButton(run):''}</div>
  ${hops?`<ol>${hops}</ol>`:''}${reason||(!hops?approvalOutcome(run):'')}
  ${files.length?`<div class="approvalFiles"><b>${a.status==='published'?'已应用的文件':'提案文件'} · ${files.length}</b>
   ${files.map(file=>`<bdi>${h(file)}</bdi>`).join('')}</div>`:''}
 </section>`;
}
function approvalProgress(run,items){
 const {state,title}=approvalState(run),a=run.approval,answer=items.findLast(m=>publicApproval(a,m));
 const checked=Number.isSafeInteger(a.checks)&&a.checks>0;
 const info=!a.textOnly&&a.files?.length?a.files.length+' 个文件':checked?'核验 '+a.checks+' 轮':'审批进度';
 const heading=`<span class="foldIcon ${state}">${ico(state==='done'?'check':state==='error'?'failed':'graph',14)}</span>
   <b class="clip">${title}</b><small>${info}</small>`;
 const trail=()=>dispatchRecord(run)+routingRecord(run)+approvalTrail(run)+`<div class="threadNav">${btn('run',ico('list',13)+'任务详情',run.id,'textBtn')}</div>`;
 return foldSection('approval-'+run.id,heading,trail,false,'runFold approvalFold',batchReturnButton(run))+(answer?chatItem(answer):'');
}
// Historical receipts keep the original reason. Never attribute an old failure
// to today's login, even if the same member is still disconnected.
function failedSteps(run){
 if(run.mode!=='auto'||run.status!=='error'||!run.summary?.startsWith('部分步骤未完成'))return '';
 const errors=run.steps?.filter(s=>s.status==='error');
 if(!errors?.length||errors.some(s=>!s.id||!s.note))return '';
 const groups=new Map();
 for(const s of errors){
  if(!groups.has(s.note))groups.set(s.note,[]);
  groups.get(s.note).push(s.id);
 }
 const done=run.steps.filter(s=>s.status==='done').length;
 const skipped=run.steps.filter(s=>s.status==='skipped').length;
 const counts=[done&&'已完成 '+done+' 步',errors.length+' 步失败',skipped&&skipped+' 步跳过'].filter(Boolean);
 const legacy=new Map([
  ['Claude 未返回有效完成结果，请核对模型、会话、工作区及账号状态。','当时未收到 Claude 的有效完成结果。'],
  ['Antigravity CLI 本轮未完成。请先在终端运行 agy 登录，并检查模型权限和网络。','当时未收到 Antigravity 命令行的完成结果。']
 ]);
 const lines=Array.from(groups,([note,ids])=>ids.join('、')+' · '+(legacy.get(note)||note));
 const issue=errors.some(s=>run.participants?.[s.member]?.provider==='cage')&&S.providers.cage?.authIssue;
 const hint=issue?'<div class="currentIssue">'+(groups.has(issue)?'当前仍需处理该账号问题。':'当前 · '+h(issue))+
   ' '+cageRepairButton()+' '+btn('links','查看连接','','textBtn')+'</div>':
   [...groups.keys()].some(note=>legacy.has(note))&&S.root?
   '<div class="currentIssue">查看当前接入状态　'+btn('testLinks','测试连接','','textBtn','',S.busy||S.configuring)+'</div>':'';
 return '<div class="taskProblem"><b>'+h(counts.join(' · '))+'</b>\n'+h(lines.join('\n'))+
   '<div class="problemOutcome">'+(done?'已保留完成的成果。':'')+'未自动重发。</div>'+hint+'</div>';
}
function runExchange(run,items,latest){
 const auto=run.mode==='auto',busy=liveRun(run),lead=run.participants?.[run.leader];
 if(run.compacted)items=items.filter(m=>(m.from==='user'||m.to==='user')&&m.text?.trim());
 const question=items.find(m=>m.id===run.message||m.stage==='goal')||items.find(m=>m.from==='user'&&m.to==='flow');
 const exchange=body=>`<section class="exchange" data-run="${h(run.id)}"${run.status==='done'?' data-finished':''}>
    ${question?chatItem(question,auto||run.supervised?lead?.name:'整条流水线'):`<div class="oldGoal">${messageMarkdown(run.text)}</div>`}
    ${body}
    ${!busy&&latest?`<div class="threadNav">${btn('follow',ico('chat',13)+'接着追问',run.id,'textBtn','把本次目标与交付作为下轮背景',S.busy)}${btn('run',ico('list',13)+'详情',run.id,'textBtn')}</div>`:''}
   </section>`;
 if(run.approval)return exchange(approvalProgress(run,items));
 let final=items.filter(m=>m!==question&&m.to==='user'&&(!auto||m.stage==='final'));
 let inner=run.compacted?[]:items.filter(m=>m!==question&&!final.includes(m));
 // Older pipelines without a Liaison copied the last answer under “流水线”.
 // Keep all stored records intact, but display a single attributed delivery.
 if(!auto&&final.length===1&&final[0].from==='flow'){
  const author=inner.findLast(m=>m.to==='flow'&&m.from!=='user'&&m.text===final[0].text);
  if(author){
   inner=inner.filter(m=>m!==author);
   final=[{...author,to:'user'}];
  }
 }
 const children=run.compacted?[]:S.children.filter(c=>c.run===run.id);
 const count=run.steps?.length||0,members=memberWork(run);
 const hasWork=busy||count||members.rows.length||inner.length||children.length||run.status!=='done';
 const active=busy&&S.bees.filter(b=>b.flowId===run.id&&b.status==='running');
 const work=()=>{
  const extras=auto?inner.filter(m=>!run.steps?.some(s=>m.step===s.id)):inner;
  const table=()=>memberTable(run,members);
  const roster=members.rows.length>4?foldSection('roster-'+run.id,
   `${ico('list',14)}<b>按组员查看</b><small>${members.rows.length} 位</small>`,table,false,'workFold'):table();
  const plan=()=>run.plan?`<p class="planText">${h(run.plan)}</p>`:'';
  const outline=run.plan?.length>120?foldSection('plan-'+run.id,`<b>分工说明</b><span class="clip">${h(run.plan)}</span>`,plan):plan();
  return dispatchRecord(run)+compactNotice(run)+roster+outline+
   (auto?(run.steps||[]).map((s,i)=>autoStep(run,s,i,inner)).join(''):'')+
   extras.map(m=>chatItem(m)).join('')+
   children.map(c=>btn('child',ico('branch',13)+`<span class="clip">${h(c.name)}</span>`+status(c),S.children.indexOf(c),'threadChild')).join('')+
   `<div class="threadNav">${btn('run',ico('list',13)+'任务详情',run.id,'textBtn')}${run.changes?.length?`<small>${run.changes.length} 个文件有变化</small>`:''}</div>`;
 };
 const title=busy?(run.status==='paused'?states.paused:stages[run.stage]):run.teamwork==='shared'?'多人协作':
   auto?(count?count+' 步分工':'任务记录'):run.compacted?'流水线分工':'流水线讨论';
 const scope=members.team.length?`<span class="clip" title="${members.summary} · 仅统计 Worker 和 Reviewer">${members.started}/${members.team.length} 人接手</span>`:
   `<span class="clip">${busy&&active.length?h(active.map(b=>b.name).join('、')):auto||run.compacted?h(lead?.name||''):inner.length+' 条'}</span>`;
 const pending=unverifiedEdit(run);
 const heading=`<span class="foldIcon ${pending?'waiting':h(run.status)}">${ico(pending?'info':run.status==='done'?'check':run.status==='error'?'failed':'graph',14)}</span>
   <b class="clip">${h(title)}</b>${scope}<small>${busy?h(run.done+'/'+run.total):run.end?duration(run):'—'}</small>`;
 const failed=failedSteps(run);
 const notice=failed||(['error','stopped'].includes(run.status)?
   `<div class="taskProblem">${h(run.summary||states[run.status])}</div>`:'');
 const answer=final.map(m=>chatItem(m)).join('')||
   (run.status==='done'&&run.summary?`<div class="oldSummary">${messageMarkdown(run.summary)}</div>`:'');
 return exchange(`${taskEvidence(run,false,null,members)}
    ${hasWork?foldSection((run.compacted?'archive-':'run-')+run.id,heading,work,!run.compacted&&((busy&&!run.supervised)||(!failed&&run.status==='error'&&members.rows.length<=4)),'runFold'):''}
    ${notice}${answer}`);
}
function roomHistory(sel){
 const byId=new Map(S.runs.map(r=>[r.id,{run:r,items:[]}]));
 const byMessage=new Map(S.runs.filter(r=>r.message).map(r=>[r.message,r.id]));
 const timeline=[],groups=new Map(),topics=new Map(),waiting=[];
 let loose=null;
 for(const source of S.messages){
  // Some older work notes used a user destination. Correct the view only.
  const m=source.from!=='user'&&source.to==='user'&&(source.internal||source.stage==='work')?
   {...source,to:'flow'}:source;
  const rid=m.run||byMessage.get(m.id)||byMessage.get(m.replyTo);
  if(rid)byMessage.set(m.id,rid);
  let item=byId.get(rid);
  // Gate private work before pending-mail, member, and legacy reply handlers.
  if(item?.run.approval&&m.from!=='user'&&!publicApproval(item.run.approval,m))continue;
  if(sel&&m.from!==sel.id&&m.to!==sel.id&&
    !(m.from==='user'&&m.to==='flow'&&(!rid||item?.run.participants?.[sel.id])))continue;
  const internal=m.from!=='user'&&m.to!=='user';
  if(internal&&(m.pending||m.delivery==='等待确认')){
   // Never bury a pending return in a closed step or a previous turn.
   // The approval card already shows the exact forwarding request.
   const shown=!m.pending&&S.approvals.some(a=>a.type==='forward'&&a.name===m.name&&a.to===title(m.to)&&a.text===m.text);
   if(!shown)waiting.push(m);
   loose=null;continue;
  }
  if(internal&&(item?.run.compacted||!m.text))continue;
  // Old snapshots do not carry task IDs on the user's opening message.
  if(!sel&&!item&&!rid&&m.from==='user'&&m.to==='flow'){
    item=[...byId.values()].find(({run,items})=>!run.message&&run.text===m.text&&!items.some(x=>x.from==='user'));
  }
  // An archived run renders only goal and result. User supplements stay visible.
  if(!sel&&item&&!(item.run.compacted&&m.from==='user'&&m.to!=='flow')){
   item.items.push(m.to==='user'&&!m.stage&&item.run.mode==='auto'?{...m,stage:'final'}:m);
   loose=null;continue;
  }
  if(internal){
   // Runs and messages have independent retention limits. A missing run must
   // never promote its assignments, work notes or peer replies to deliveries.
   if(rid||m.topic){
    const key=rid?'run/'+rid:'topic/'+m.topic;
    if(!topics.has(key))topics.set(key,[]);
    topics.get(key).push(m);loose=null;
   }else{
    if(!loose){loose={at:m.at,sub:[]};timeline.push(loose)}
    loose.sub.push(m);
   }
   continue;
  }
  loose=null;
  timeline.push({at:m.at,message:m,rid});
 }
 if(!sel)for(const item of [...byId.values()].reverse()){
  const key=item.run.thread||item.run.id;
  if(!groups.has(key))groups.set(key,[]);
  groups.get(key).push(item);
 }
 for(const group of groups.values()){
  const item=group.at(-1);
  timeline.push({at:item.run.start||item.items[0]?.at,group});
 }
 if(topics.size){
  const anchors=new Map();
  for(const entry of timeline){
   const {message:m,rid}=entry;
   if(!m)continue;
   if(rid)anchors.set('run/'+rid,entry);
   anchors.set('topic/'+m.id,entry);
   if(m.to==='user'&&m.replyTo)anchors.set('topic/'+m.replyTo,entry);
  }
  for(const [key,sub] of topics){
   const entry=anchors.get(key),final=entry?.message;
   // Older pipelines copied the last reply under “流水线”. Exclude only
   // that same-run mirror, keeping the actual delivery and original data.
   if(key.startsWith('run/')&&final?.from==='flow'&&final.to==='user'){
    const copy=sub.findLastIndex(m=>m.to==='flow'&&m.text===final.text);
    if(copy>=0)sub.splice(copy,1);
   }
   if(!sub.length)continue;
   if(entry)(entry.sub??=[]).push(...sub);else timeline.push({at:sub[0].at,sub});
  }
 }
 if(groups.size||topics.size)timeline.sort((x,y)=>(x.at||0)-(y.at||0));
 if(waiting.length)timeline.push({sub:waiting});
 // Keep a discussion beside its reply as two separate top-level rows.
 return timeline.flatMap(entry=>{
   if(!entry.group)return [entry.message&&chatItem(entry.message),
     entry.sub&&discussion((sel?sel.id+'/':'')+entry.sub[0].id,entry.sub)].filter(Boolean);
   const prior=entry.group.slice(0,-1),{run,items}=entry.group.at(-1);
   const past=prior.length?foldSection('past-'+run.id,
     `${ico('history',14)}<b>前文 · ${prior.length} 轮</b><span class="clip">${h(prior[0].run.text)}</span>`,
     ()=>prior.map(i=>runExchange(i.run,i.items,false)).join(''),false,'pastFold'):'';
   return `<article class="topic" data-thread="${h(run.thread||run.id)}">${past}${runExchange(run,items,true)}</article>`;
 });
}


function setDispatchMode(mode,leader='',follow='',handoff=false){
 const from=ui.target;
 conversation.mode=mode;conversation.follow=follow;
 if(leader)conversation.leader=leader;
 selectMember();
 if(handoff&&from===leader&&canLead(find(from))&&!ui.progress&&!$('prompt').value)drafts.take(from);
 sendState();$('prompt').focus();
}
function followGoal(id){
 const run=S.runs.find(r=>r.id===id);
 if(!run||liveRun(run)||S.busy)return;
 const lead=canLead(find(run.leader))?run.leader:S.bees.find(b=>b.role==='king')?.id;
 dismiss();setDispatchMode(run.mode==='auto'?'auto':'full',lead,id);
}
function recipientMenu(t){
 const auto=isAuto(),flow=ui.target==='flow',defaultMode=roomDefaults().mode;
 pop(t,`<div class="popTitle">主对话</div>`+
   btn('dispatchMode',ico('graph')+'自动派工'+(defaultMode==='auto'?' · 默认':'')+(auto?ico('check',14):''),'auto')+
   btn('dispatchMode',ico('layers')+'整条流水线'+(defaultMode==='full'?' · 默认':'')+(flow&&!auto?ico('check',14):''),'full')+
   (flow&&S.root?btn('reviewDispatch',ico('list',15)+(dispatchGoal()?'查看或调整本次分配':'项目分配设置'),'','','核对成员和分配方式',S.busy||S.configuring):'')+
   (S.preferences?.projectDispatch?btn('clearProjectDefault',ico('retry',15)+'恢复每次确认','','','只取消本项目的默认分配',S.busy||S.configuring):'')+
   btn('preferences',ico('sliders',15)+'默认分配设置…','general')+
   (supervised()?'<hr><div class="popTitle">主管问答</div>':'<hr><div class="popTitle">单独沟通</div>')+S.bees.filter(b=>b.role!=='router'&&(!supervised()||b.role==='king')).map(b=>btn('select',
   art(b,false)+`<span class="clip">${h(b.name)}</span>`+roleTag(b)+(ui.target===b.id?ico('check',14):''),b.id)).join(''),'targets');
}
function controlIssue(b){
 if(b.sourceDisabled)return '未接入';
 if(!b.enabled)return '未参与';
 if(b.provider==='peer')return '外部成员无法主动派工';
 if(privateRoom()&&(b.provider==='gravity'||b.attached))return '不支持临时协作';
 return b.autoIssue||(!S.providers[b.provider]?.available?'待连接':'');
}
function privateExclusion(b){
 if(!b||b.role==='king'||!b.enabled)return false;
 if(b.role==='router')return true; // A fixed pipeline never waits for its Router.
 return b.sourceDisabled||(privateRoom()&&(b.attached||['gravity','peer'].includes(b.provider)))||!!(b.parent&&privateExclusion(find(b.parent)));
}
function changeSupervisor(id){
 const b=find(id),prior=supervisor(),root=S.root;
 if(!b||!prior||b===prior||S.busy||S.configuring)return;
 const issue=controlIssue(b);
 if(issue)return toast(issue,true);
 confirmDo('更换主管？',`<div class="controlTransfer">${art(b,false)}<span><b>${h(b.name)} · ${h(provider(b))}</b>
    <small>${h(labelOf(b))}</small></span>${chip('Supervisor','active')}</div>
    <p>由这位成员负责拆分任务和汇总，${h(prior.name)} 改为只读 Worker。各自保留模型和会话，不交换历史。</p>
    ${b.role==='router'?'<p class="fine">更换后，这位成员将不再担任独立 Router。</p>':''}
    ${b.write?'<p class="fine">新主管将失去文件提案权限。需要修改文件时，请为其他 Worker 单独开启。</p>':''}
    ${onWindows()&&b.provider==='gravity'?'<p class="fine">Antigravity 将通过官方 CLI 独立执行每次任务。</p>':b.attached||b.provider==='gravity'?'<p class="fine">主控消息将发送到原客户端并沿用其权限。</p>':''}
    ${textSource(b.provider)?'<p class="fine">该主管只接收文字。由有工具的成员读取文件、提交提案。</p>':''}`,
    ()=>{if(S.root===root)post('promote',{id,previous:prior.id})},'设为主管');
}
function leaderMenu(t){
 if(supervised()){
  const rows=S.bees.map(b=>{
   const current=b===supervisor(),issue=controlIssue(b);
   const info=[b.provider==='dsh'?'dsh':provider(b),issue||labelOf(b)].join(' · ');
   return btn('promote',art(b,false)+`<span class="controlText"><b class="clip">${h(b.name)}</b><small class="clip">${h(info)}</small></span>`+
     (current?ico('check',15):roleTag(b)),b.id,'controlRow'+(current?' selectedControl':''),provider(b)+' · '+(issue||labelOf(b)),!!issue||S.busy||S.configuring||current);
  }).join('');
  pop(t,`<div class="controlList"><div class="popTitle">选择主控成员${privateRoom()?' · 临时协作':''}</div>${rows}<hr>`+
      btn('edit',ico('sliders',15)+'更换当前主管的模型',supervisor()?.id,'','',S.busy||S.configuring)+
      btn('sources',ico('connect',15)+'选择接入的 Agent','','','',S.busy||S.configuring)+
      btn('preferences',ico('gear',15)+'协作与模型设置')+'</div>','leaders');return;
 }
 pop(t,'<div class="popTitle">选择本次负责人</div>'+S.bees.filter(canLead).map(b=>
  btn('lead',art(b,false)+`<span class="clip">${h(b.name)}</span>`+roleTag(b)+(currentLead()?.id===b.id?ico('check',14):''),b.id)).join(''),'leaders');
}
function composeRecipient(dest){
 // A dispatch preflight can publish its diagnostic just after the failure notice.
 if(ui.dialog==='confirm')$('dispatchIsolation')?.refresh?.();
 const auto=isAuto(),lead=currentLead(),previous=!dest&&S.runs.find(r=>r.id===conversation.follow);
 const saved=!dest&&directProjectPlan(auto?'auto':'full',auto?lead:supervisor());
 const ready=saved&&(!previous||auto);
 const main=btn('targets',(dest?art(dest,false):ico(auto?'graph':'layers',15))+
    `<b class="clip">${h(dest?dest.name:auto?'自动派工':'整条流水线')}</b>`+
    (ready?'<small class="defaultTag">默认</small>':'')+ico('chevron',13),'','targetBtn',
    ready?(auto?'自动派工':'整条流水线')+' · 项目默认 · '+saved.members.length+' 位成员，点此调整':'');
 dom('recipient',main+((auto||supervised())&&lead?btn('leaders',ico('crown',14)+`<span class="clip">${h(lead.name)}</span>`+
      ico('chevron',12),'','leadBtn',(supervised()?'切换主控 · ':'本次负责人 · ')+lead.name+' · '+provider(lead)+' · '+labelOf(lead)):
     dest?.status==='running'?chip('补充消息','active'):canLead(dest)?btn('leadDirect',ico('graph',14)+'让它分工',dest.id,'assignBtn','让 '+dest.name+' 负责拆解任务'):
     dest?chip('单独消息'):chip('按角色依次执行')));
 $('followUp').hidden=!previous;
 dom('followUp',previous?`${ico('history',13)}<span class="clip" title="${h(previous.text)}">追问 · ${h(previous.text)}</span>${ib('endFollow','close','取消引用')}`:'');
 $('prompt').placeholder=!S.root?'打开工作间后开始…':dest?'发给 '+dest.name+'…':previous?'继续刚才的任务…':
   auto?(supervised()?'描述目标，主管会交给组员执行…':'描述目标，负责人会按需分工…'):'参与流水线的成员按角色依次处理…';
}
function sessionLabel(b,temporary,isolated=false){
 if(textSource(b.provider))return '临时文字推理';
 if(isolated&&!b.attached&&b.provider!=='peer'){
  if(b.provider==='gravity')return onWindows()?'独立 CLI（只读）':'只读 CLI';
  return '临时执行 · 只读';
 }
 if(onWindows()){
  if(b.provider==='gravity')return '独立 CLI';
  return temporary?'临时执行':b.session?'沿用专属会话':'新专属会话';
 }
 if(b.attached||b.provider==='peer')return '已接入的原会话';
 if(b.provider==='gravity')return b.session?'沿用项目会话':'首次建立项目会话';
 if(temporary)return b.codexInUse?'临时执行 · 原窗口已打开':'临时执行';
 return b.session?'沿用主会话':'主会话';
}
function supervisorBrief(){
 return `<div class="supervisorBrief" title="hivemind-supervisor">${ico('crown',15)}
  <b>主管技能</b><span>开局自动启用，主管把关任务范围与成果验收。</span></div>`;
}
function dispatchOption(name,label,options,selected=options[0][0],disabled='',description='dispatchHint'){
 return `<div class="dispatchOption"><b id="${name}Label">${label}</b>
  <div class="intentChoice" role="radiogroup" aria-labelledby="${name}Label" aria-describedby="${description}">
    ${options.map(([key,text])=>`<label><input type="radio" name="${name}" value="${key}" ${key===selected?'checked':''} ${disabled&&disabled===key?'disabled':''}><span>${text}</span></label>`).join('')}
  </div></div>`;
}
const canPropose=b=>b.role==='worker'&&b.write===true&&['codex','cage','gravity'].includes(b.provider);
function proposalBrief(members){
 const review=members.some(b=>b?.role==='review'&&!b.attached&&b.provider!=='peer');
 return `<b>只读提案 → 上级逐级复核 → Supervisor 终审 → 应用到项目</b>
  <span>写入权限仅允许提交提案。${review?'入选的 Reviewer 将独立核验同一版本。':''}额外调用按上级合批。</span>`;
}
function proposalIssue(members,pipeline=false){
 if(members.some(b=>!b||!b.enabled))return '成员已变更，请重新选择。';
 if(pipeline?!members.some(b=>b.role==='king'):members[0]?.role!=='king')return '修改文件需要 Supervisor 负责终审，请先切换负责人。';
 const external=members.find(b=>b.attached||b.provider==='peer');
 if(external)return external.name+' 已接入外部会话，不能参与文件提案。'+(pipeline?'请停用该成员，或关闭所有写入权限。':
    external===members[0]?'请切换负责人或改选“交付成果”。':'请取消勾选或改选“交付成果”。');
 const selected=new Set(members.map(b=>b.id));
 // Every selected parent is checked in turn, including intermediate managers.
 const child=members.find(b=>b.parent&&!selected.has(b.parent));
 if(child){
  const parent=find(child.parent);
  return '请'+(!pipeline&&parent?.enabled?'勾选':'先在成员设置中启用')+child.name+' 的上级'+(parent?' '+parent.name:'')+(pipeline?'，或停用该成员。':'，或取消勾选该成员。');
 }
 return '';
}
// A room preset pins the selected recipients. It never stores an input,
// the previous conversation, one-time sharing consent, or a provider's secret.
function rememberDispatchButton(read,selection){
 const button=document.createElement('button');
 const root=S.root,dispatchScope=S.preferences?.dispatchScope;
 button.type='button';button.id='rememberDispatch';button.className='soft';
 button.title='按当前成员和选项保存到此项目。下次点击派工即可发送，仍按原流程审批文件。';
 $('overlay').querySelector('.modalFoot').prepend(button);
 let pending=false;
 const refresh=()=>{
  const preset=read(),saved=projectPlan(),scope=selection();
  const same=preset&&JSON.stringify(preset)===JSON.stringify(roomDefaults())&&
    (dispatchScope?!!saved&&scope.leader===saved.leader&&JSON.stringify(scope.members)===JSON.stringify(saved.members):true);
  button.disabled=pending||same||!preset||root!==S.root||dispatchScope!==S.preferences?.dispatchScope;
  button.textContent=pending?'保存中…':same?'已是默认':dispatchScope?'记为项目默认':'记为默认';
 };
 button.addEventListener('click',()=>{
  const preset=read(),selected=selection();
  if(pending||button.disabled||!preset||root!==S.root)return;
  pending=true;refresh();
  saveDispatchDefaults(preset,packet=>{
   if(!button.isConnected)return;
   pending=false;refresh();toast(packet.detail,!packet.ok);
  },dispatchScope?{projectDefault:true,dispatchScope,...selected}:null);
 });
 return refresh;
}
function clearProjectDefault(){
 if(!S.root||S.busy||S.configuring||!S.preferences?.projectDispatch)return;
 saveDispatchDefaults(null,packet=>{
  if(packet.ok){restoreDispatchMode(true);composeRecipient(ui.target==='flow'?null:find(ui.target));sendState()}
  toast(packet.detail,!packet.ok);
 },{projectDefault:true});
}
function directProjectPlan(mode,leader){
 const plan=projectPlan();
 if(!plan||plan.defaults.mode!==mode||plan.leader!==leader?.id)return null;
 if(conversation.follow){
  const prior=S.runs.find(r=>r.id===conversation.follow);
  if(mode!=='auto'||!prior?.end||prior.leader!==leader.id||
     prior.participants?.[leader.id]?.provider!==leader.provider)return null;
 }
 const members=plan.members.map(find);
 return members.every(b=>b?.enabled&&!b.attached&&b.provider!=='peer'&&!b.sourceDisabled)?plan:null;
}
function projectNotice(){
 if(!S.preferences?.dispatchScope)return '';
 const saved=S.preferences.projectDispatch;
 return '<div class="projectPlanHint">'+(saved&&!saved.valid?'成员、模型或权限有变化，请核对并重新保存。':
   '记为项目默认后，普通任务直接派工。'+(onWindows()?'成员或权限变化时会重新核对。':'绑定的原会话和外部成员仍需确认。'))+'</div>';
}
function dispatchGoal(){
 return $('prompt').value.trim()||(imageInput.has()?'请分析所附图片并说明主要内容。':'');
}
function dispatchImageScope(planner){
 if(!imageInput.has())return null;
 const blocked=!planner||!imageCapable(planner);
 const name=planner?planner.name+'（'+provider(planner)+'）':'当前规划者';
 const supported=onWindows()?'Codex':'Codex 或 Claude Cage';
 return {blocked,message:blocked?name+' 无法接收图片。请改由工作台管理的 '+supported+' 负责分工，或移除图片。':
  '图片仅发送给 '+name+'，其余成员只接收文字说明。'};
}
function confirmPipeline(nodes,dispatch,review=false){
 nodes=nodes.filter(b=>b.role!=='router');
 const scope={supervisorOnly:supervised(),privateMode:privateRoom(),members:nodes.map(b=>b.id)};
 const root=S.root,room=S.room,follow=S.runs.find(r=>r.id===conversation.follow);
 if(!room)return toast('工作间正在连接，请稍候。',true);
 if(conversation.follow&&!follow)return toast('此前任务已不在记录中，请重新选择。',true);
 const skipped=S.bees.filter(b=>b.enabled&&b.role!=='router'&&privateExclusion(b));
 const write=nodes.some(canPropose),warning=write&&proposalIssue(nodes,true);
 const image=dispatchImageScope(nodes.find(b=>b.role==='king'));
 const {callLimit}=roomDefaults();
 const direct=!review&&!follow&&directProjectPlan('full',nodes.find(b=>b.role==='king'));
 if(direct&&!warning&&!image?.blocked&&!nodes.some(b=>b.autoIssue)&&
     JSON.stringify(direct.members)===JSON.stringify(scope.members)){
  return dispatch(null,{...room,...scope,follow:''},direct.revision);
 }
 const supervisedFlow=scope.supervisorOnly||write;
 const roster=nodes.map(b=>`<div class="autoChoice">${art(b,false)}
    <span class="choiceBody"><b class="clip">${h(b.name)}</b> ${roleTag(b)}
    <small class="clip">${h(provider(b))} · ${h(sessionLabel(b,room.temporary.includes(b.id),write))}</small></span>
    <span class="choicePolicy">${canPropose(b)?'可提案':'只读分工'}</span></div>`).join('');
 confirmDo('启动这条流水线？',`<p class="confirmGoal">${h(dispatchGoal().slice(0,420))}</p>
   ${image?`<p class="intentHint${image.blocked?' warning':''}" id="dispatchImageScope">${h(image.message)}</p>`:''}
   ${supervisedFlow?supervisorBrief():''}
   ${follow?`<p class="fine">将把上次目标与交付摘录一并发给本轮成员。<br>${h(follow.text.slice(0,140))}</p>`:''}
   <p>${h(pathName(root))} · ${nodes.length} 位成员。${supervisedFlow?'成员按层级提交，Supervisor 终审后交付。':'按角色依次执行，最后一组交付成果。'}</p>
   ${callLimit?`<p class="fine">已设置的 ${callLimit} 轮调用上限仅用于自动派工。整条流水线会依次调用参与成员。</p>`:''}
   ${S.bees.some(b=>b.role==='router')?'<p class="fine">Router 仅在自动派工时分配人员，不参与固定流水线。</p>':''}
   ${warning?`<p class="intentHint warning">${h(warning)}</p>`:''}
   ${write?`<div class="proposalBrief">${proposalBrief(nodes)}</div>`:''}
   ${skipped.length?`<p class="fine">本次将跳过未接入或不兼容的成员及下级 · ${h(skipped.map(b=>b.name).join('、'))}</p>`:''}
   ${projectNotice()}
   <div class="autoRoster pipelineRoster">${roster}</div>
   <p class="fine">各成员使用自己的模型额度，下游会收到上游公开成果。临时执行不会另建常驻对话。${onWindows()||write?'':'原会话与 Antigravity 沿用客户端权限。已配对成员需主动接收并回复。'}</p>`,
   ()=>{
    if(root!==S.root)return;
    const selected=scope.members.map(id=>find(id));
    const changed=selected.some((b,i)=>!b||b.role!==nodes[i].role||b.provider!==nodes[i].provider||
     b.model!==nodes[i].model||!!b.write!==!!nodes[i].write);
    const issue=changed?'成员或权限已更改，请重新确认。':write&&proposalIssue(selected,true);
    if(issue)return toast(issue,true);
    const images=dispatchImageScope(selected.find(b=>b.role==='king'));
    if(images?.blocked)return toast(images.message,true);
    dispatch(null,{...room,...scope,follow:follow?.id||''});
   },'确认启动');
 const updateDefault=rememberDispatchButton(()=>warning?null:{...roomDefaults(),mode:'full'},
   ()=>({leader:nodes.find(b=>b.role==='king')?.id,members:scope.members}));
 updateDefault();
 if(warning||image?.blocked)$('overlay').querySelector('[data-act="confirmed"]').disabled=true;
}
function readCallLimit(input){
 const value=Number(input.value);
 return /^\d+$/.test(input.value)&&Number.isSafeInteger(value)&&value<=maxCalls?value:null;
}
function routingIssue(members){
 if(members[0]?.role!=='king')return '请选择 Supervisor 负责本轮。';
 const external=members.find(b=>b?.attached||b?.provider==='peer');
 return external?external.name+' 使用原会话或外部接入。请取消勾选或更换负责人。':'';
}
function routingOptions(router,problem,preset){
 return `<section class="routingSheet" aria-label="本轮分工与临时子智能体">
   <div class="routeChoice">
    ${router?`<label title="${h([router.name,provider(router),labelOf(router),problem].filter(Boolean).join(' · '))}">
     <input type="checkbox" id="dispatchRouter" data-person="${h(router.id)}" aria-describedby="routingSummary"
      ${problem?'disabled':preset.router?'checked':''}>独立 Router</label>`:ico('graph',15)}
    <span id="routingSummary" aria-live="polite"></span>
   </div>
   ${dispatchOption('helperLimit','本轮临时子智能体上限',helperChoices.map(n=>[n,n||'关闭']),0,'','helperHint')}
   <div id="helperHint" aria-live="polite"></div>
   <div class="dispatchLimit">
    <label for="callLimit">工作台调用上限</label>
    <input type="number" id="callLimit" name="callLimit" min="0" max="${maxCalls}" step="1" value="${preset.callLimit}" required
     inputmode="numeric" aria-describedby="callLimitStatus callLimitHint">
    <span>轮</span><span id="callLimitStatus" aria-live="polite"></span>
   </div>
   <div id="callLimitHint">规划、执行、助手、核验、审批和汇总按工作台派出的适配器回合计，与 API 账单分开统计。计划超限时仅调用一次规划，停止派工。</div>
  </section>`;
}
function gravityRouteNotice(){
 return `<section id="dispatchIsolation" hidden aria-label="本轮成员与 Antigravity 执行方式">
   <div aria-live="polite">
    <strong id="dispatchRouteTitle"></strong>
    <div id="dispatchRoles"></div>
    <p id="dispatchRouteCheck"></p>
   </div>
   <div class="dispatchAction" id="dispatchSkipRow" hidden>
    <button type="button" class="soft" id="dispatchSkipOnce" aria-describedby="dispatchSkipHint"></button>
    <span id="dispatchSkipHint"></span>
   </div>
   <div class="dispatchAction" id="dispatchDesktopRow">
    <button type="button" class="soft" id="dispatchDesktopOnce" aria-describedby="dispatchRouteScope" hidden></button>
    <span id="dispatchRouteScope"></span>
   </div>
  </section>`;
}
function dispatchIsolationReason(selected,intent,helperLimit){
 if(selected[0]?.role!=='king'||selected.some(b=>!b||b.attached||b.provider==='peer'))return '';
 return intent!=='deliver'&&selected.some(canPropose)?'文件提案':
  selected.some(b=>b.parent&&b.parent!==selected[0].id)?'多级审批':
  selected.some(b=>b.role==='router')?'独立 Router':helperLimit?'临时助手':'';
}
function dispatchIsolationCheck(probe,now){
 const age=now-probe?.at;
 const recent=Number.isSafeInteger(probe?.at)&&age>=0&&age<60000;
 const failed=recent&&probe.available===false;
 return {failed,login:failed&&probe.reason==='isolated_login',passed:recent&&probe.available===true};
}
// A single action can remove only unrelated, read-only leaves. Fail closed if
// even one of the selected Antigravity members is essential to this workflow.
function gravitySkipCandidates(selected,bees,children){
 const omitted=selected.filter(b=>b.provider==='gravity');
 if(!omitted.length||omitted.some(b=>!['liaison','worker'].includes(b.role)||b.write!==false||b.parent!==''||
   bees.some(c=>c.parent===b.id)||children.some(c=>c.owner===b.id||c.parent===b.id)))return null;
 const kept=selected.filter(b=>b.provider!=='gravity');
 if(!kept.some(b=>b.role==='worker'&&['codex','cage'].includes(b.provider))||kept[0].parent)return null;
 const parents=new Map(kept.map(b=>[b.id,b]));
 for(const b of kept){
  let node=b,depth=0;
  while(node.parent){
   node=parents.get(node.parent);
   if(!node||++depth>4||node.role==='router')return null;
  }
 }
 return {omitted,kept};
}
function dispatchRoles(selected){
 const labels={king:supervised()?'主管答复':'主管',router:'分工',worker:'执行',review:'复核',liaison:liaisonTask()};
 const groups=new Map();
 for(const b of selected){
  const name=b.provider==='cage'?'Claude Code':provider(b);
  if(!groups.has(name))groups.set(name,new Set());
  groups.get(name).add(labels[b.role]);
 }
 return [...groups].map(([name,roles])=>name+' '+[...roles].join('、')).join(' · ');
}
function confirmDispatch(dispatch,review=false){
 const owner=currentLead();
 if(!canLead(owner))return toast('请点输入框上方的负责人，选择 Supervisor 或 Worker。',true);
 const router=S.bees.find(b=>b.enabled&&b.role==='router');
 const issue=b=>b.role==='router'&&(b.write||b.parent||S.bees.some(child=>child.parent===b.id))?'仅可只读分工，不参与上下级审批':
   b.role==='router'&&(b.attached||b.provider==='peer')?'需要未绑定的本机成员':
   b.sourceDisabled?'来源未接入，请更换主控或从设置中接入':privateRoom()&&(b.provider==='gravity'||b.provider==='peer'||b.attached)?'不支持临时协作':!b.enabled?'未参与':b.provider==='peer'&&!b.listening?'等待接收':
   b.autoIssue||(b.provider!=='peer'&&!S.providers[b.provider]?.available?'待连接':'');
 if(issue(owner)){toast(owner.name+' · '+issue(owner),true);return}
 const participants=[owner,...S.bees.filter(b=>b.enabled&&b.id!==owner.id&&b.role!=='king'&&(b.role!=='router'||b===router))];
 const temporary=b=>textSource(b.provider)||(!b.attached&&['cage','codex'].includes(b.provider)&&(privateRoom()||b.id!==owner.id||b.temporaryLead||b.codexInUse));
 const follow=S.runs.find(r=>r.id===conversation.follow);
 if(conversation.follow&&!follow){toast('此前的任务已不在历史中，请重新选择。',true);return}
 const root=S.root,scope={supervisorOnly:supervised(),privateMode:privateRoom()};
 const isTeammate=b=>b&&b.id!==owner.id&&['worker','review'].includes(b.role)&&!issue(b);
 const canShare=new Set(participants.filter(isTeammate).map(b=>b.id)).size>=2;
 const preset=roomDefaults();
 const saved=directProjectPlan('auto',owner);
 // A change of permissions may require confirmation. Keep the previously
 // excluded people unchecked even when one-click sending is unavailable.
 const previous=S.preferences?.projectDispatch;
 const remembered=previous?.defaults?.mode==='auto'&&Array.isArray(previous.members)?previous.members:null;
 const selectedByDefault=b=>b===owner||(!issue(b)&&(!remembered||remembered.includes(b.id)));
 const unavailableShared=preset.teamwork==='shared'&&(!scope.supervisorOnly||!canShare);
 let intent,teamwork,helperLimit=0,requestedLimit=preset.helperLimit,desktopOnce=null,skipOnce=null;
 const usableWorker=b=>b?.role==='worker'&&!issue(b);
 // Use the same admission rules on input and again at the moment of sending.
 const checkTeam=(selected,managed)=>{
  const workers=selected.filter(usableWorker),writers=workers.filter(canPropose);
  const count=new Set(selected.filter(isTeammate).map(b=>b.id)).size;
  const blocked=intent==='deliver'&&!managed?'':proposalIssue(selected);
  const need=(intent==='edit'||managed)&&blocked?blocked:
    intent==='edit'&&!writers.length?'请勾选一名允许修改文件的 Worker。可在成员设置中调整权限。':
    intent==='deliver'&&!workers.length?'请勾选一名 Worker 来制作成果。':
    teamwork==='shared'&&count<2?'请勾选至少 2 位不同的 Worker 或 Reviewer。主管和 Liaison 不计入。':
    (scope.supervisorOnly||managed)&&!count?'请选一名 Worker 或 Reviewer。只需问答时可直接选主管。':'';
  return {writers,blocked,need};
 };
 // Ordinary sends reuse the exact set, budget and mode that passed the
 // last review. Rebuild session ownership now, never reuse a stale ticket.
 if(saved&&!review){
  const selected=saved.members.map(find),independent=selected.find(b=>b.role==='router');
  const active=selected.every(b=>participants.some(p=>p.id===b.id)&&!issue(b));
  const helpers=owner.role==='king'&&selected.some(usableWorker)?requestedLimit??(independent?2:0):0;
  const managed=!!independent||helpers>0;
  intent=preset.intent;teamwork=preset.teamwork;
  if(active&&(!managed||!routingIssue(selected))&&(!independent||preset.router)&&
     !checkTeam(selected,managed).need&&!dispatchImageScope(independent||owner)?.blocked){
   return dispatch({...scope,leader:owner.id,members:saved.members,intent,teamwork,helperLimit:helpers,
    ...(preset.callLimit?{callLimit:preset.callLimit}:{}),temporary:selected.filter(temporary).map(b=>b.id),
    follow:follow?.id||''},null,saved.revision);
  }
 }
 confirmDo('交给 '+owner.name+' 自动派工？',`<p class="confirmGoal">${h(dispatchGoal().slice(0,420))}</p>
  ${imageInput.has()?'<p class="intentHint" id="dispatchImageScope" aria-live="polite"></p>':''}
  ${!onWindows()&&participants.some(b=>b.provider==='gravity')?gravityRouteNotice():''}
  ${follow?`<div class="followScope">
    <span class="clip" title="${h((follow.text||'').slice(0,140))}">上次目标 · ${h(taskTitle(follow))}</span>
    <label><input id="shareFollow" name="shareFollow" type="checkbox" aria-describedby="followScopeHint">将上轮摘录同步给本轮执行组员</label>
    <small id="followScopeHint" aria-live="polite"></small></div>`:''}
  ${scope.supervisorOnly?supervisorBrief():''}
  <div class="dispatchOptions">
   ${dispatchOption('intent','交付方式',[['','自动判断'],['deliver','交付成果'],['edit','修改文件']],preset.intent)}
   ${scope.supervisorOnly?dispatchOption('teamwork','组员分工',[['balanced','按需分工'],['shared','多人协作']],canShare?preset.teamwork:'balanced',canShare?'':'shared'):''}
  </div>
  ${unavailableShared?`<p class="fine">默认多人协作需要${scope.supervisorOnly?'至少两位可用的 Worker 或 Reviewer':'开启“仅主管对接”'}，本轮按需分工。</p>`:''}
  <p class="intentHint" id="dispatchHint" aria-live="polite"></p>
  <div class="proposalBrief" id="proposalBrief" aria-live="polite" hidden></div>
  ${projectNotice()}
  ${routingOptions(router,router&&issue(router),remembered?{...preset,router:!!router&&remembered.includes(router.id)}:preset)}
  <div class="autoRoster">${participants.filter(b=>b!==router).map(b=>`<label class="autoChoice" title="${h(issue(b)||b.duty||provider(b))}">
   <input type="checkbox" data-person="${h(b.id)}" ${selectedByDefault(b)?'checked':''} ${b===owner||issue(b)?'disabled':''}>
   ${art(b,false)}<span class="choiceBody"><b class="clip">${h(b.name)} ${b===owner?' · 负责人':''}</b>
   <small class="clip">${h(roles[b.role])} · ${h(provider(b))} · <span class="choiceSession">${h(issue(b))}</span></small></span>
   <span class="choicePolicy">${issue(b)?'不派工':canPropose(b)?'可提案':'只读分工'}</span></label>`).join('')}</div>
  <p class="fine"><span id="candidateCount"></span>每轮可派出 16 位组员，最多 16 步、3 步同时进行。仅实际调用消耗额度。临时执行不另建常驻对话。<span id="sessionBoundary"></span></p>`,
  ()=>{
   if(root!==S.root)return;
   const callLimit=readCallLimit(callInput);
   if(callLimit===null)return toast('调用上限无效，请重新确认。',true);
   const members=choices.filter(el=>el.checked).map(el=>el.dataset.person);
   const selected=members.map(id=>find(id));
   // A fresh snapshot can arrive after the last change event. Do not silently
   // enlarge the model budget or switch to an external session at confirmation.
   const managed=helperLimit>0||selected.some(b=>b?.role==='router');
   if(skipOnce&&!validSkip())return toast('检查结果或分工已变化，请重新确认本次派工。',true);
   if(changedTeam(selected)||desktopOnce!==null&&!desktopAllowed(selected)||
      !helperChoices.includes(helperLimit)||managed&&routingIssue(selected)||helperLimit&&!selected.some(usableWorker))
    return toast('可用成员或会话已变更，请重新确认派工。',true);
   const images=dispatchImageScope(selected.find(b=>b.role==='router')||selected[0]);
   if(images?.blocked)return toast(images.message,true);
   const {need}=checkTeam(selected,managed);
   if(need)return toast(need,true);
   dispatch({...scope,leader:owner.id,members,intent,teamwork,helperLimit,...(callLimit?{callLimit}:{}),
             temporary:participants.filter(b=>members.includes(b.id)&&temporary(b)).map(b=>b.id),
             follow:follow?.id||'',...(follow&&shareFollow?.checked?{shareFollow:true}:{})});
  },'开始派工');
 const controls=new Map([...$('modalContent').querySelectorAll('[data-person]')].map(el=>[el.dataset.person,el]));
 const choices=participants.map(b=>controls.get(b.id)),shareFollow=$('shareFollow'),routerChoice=$('dispatchRouter');
 const limits=[...$('modalContent').querySelectorAll('input[name="helperLimit"]')];
 const callInput=$('callLimit');
 const picked=()=>choices.filter(el=>el.checked).map(el=>find(el.dataset.person));
 const changedTeam=selected=>selected.some(b=>{
  if(!b||issue(b))return true;
  const original=participants.find(p=>p.id===b.id);
  return !original||['role','provider','model','parent','attached','write'].some(field=>b[field]!==original[field]);
 });
 const route=$('dispatchIsolation'),switchRoute=$('dispatchDesktopOnce'),dispatchScope=S.preferences?.dispatchScope;
 const skip=$('dispatchSkipOnce'),accept=$('overlay').querySelector('[data-act="confirmed"]');
 const goal=dispatchGoal(),address=drafts.address(),version=imageInput.version(),revision=previous?.revision;
 const currentCheck=()=>dispatchIsolationCheck(S.providers.gravity?.readonly,Date.now());
 const currentTeam=team=>!onWindows()&&isAuto()&&currentLead()?.id===owner.id&&root===S.root&&!privateRoom()&&
  !scope.privateMode&&scope.supervisorOnly===supervised()&&dispatchScope&&dispatchScope===S.preferences?.dispatchScope&&
  revision===S.preferences?.projectDispatch?.revision&&!S.busy&&!S.swarming&&!S.configuring&&!S.stopping&&!ui.progress&&
  !S.approvals?.length&&!S.runs.some(liveRun)&&!conversation.follow&&!follow&&
  goal&&goal===dispatchGoal()&&address===drafts.address()&&version===imageInput.version()&&!imageInput.busy()&&
  !changedTeam(team);
 const skipOption=(team,undo=false)=>{
  if(desktopOnce!==null||!undo&&!currentCheck().login||!currentTeam(team)||
     !dispatchIsolationReason(team,intent,helperLimit)||readCallLimit(callInput)===null)return null;
  const sources=providerKeys();
  if(team.some(b=>{
   const info=S.providers[b.provider];
   return b.enabled!==true||b.attached!==false||!sources.includes(b.provider)||info?.available!==true||
    !connectionReady(info)||info.refreshing||info.authIssue||
    b.provider==='cage'&&codeState(info)!=='ready'||b.model&&!info.models?.some(m=>m.id===b.model);
  }))return null;
  const option=gravitySkipCandidates(team,S.bees,S.children);
  if(!option||proposalIssue(option.kept)||!dispatchIsolationReason(option.kept,intent,helperLimit))return null;
  const planner=option.kept.find(b=>b.role==='router');
  if(checkTeam(option.kept,!!(helperLimit||planner)).need||dispatchImageScope(planner||owner)?.blocked)return null;
  return option;
 };
 const validSkip=(undo=false)=>{
  const team=skipOnce.people.map(b=>find(b.id));
  return (undo||skipOnce.at===S.providers.gravity?.readonly?.at)&&
   skipOnce.people.every((b,i)=>team[i]?.parent===b.parent&&team[i]?.name===b.name)&&
   skipOnce.inputs.every(x=>x.el.value===x.value&&x.el.checked===(x.checked&&!x.omit))&&!!skipOption(team,undo);
 };
 const desktopAllowed=selected=>{
  const info=S.providers.gravity,prior=S.runs.find(r=>r.id===conversation.follow);
  return !onWindows()&&root===S.root&&!privateRoom()&&!scope.privateMode&&scope.supervisorOnly===supervised()&&
   S.preferences?.dispatchScope===dispatchScope&&!S.busy&&!S.configuring&&!S.stopping&&!ui.progress&&
   ![prior,follow].some(r=>r&&(r.protected||r.approval||r.intent==='edit'||r.requestedIntent==='edit'))&&
   !S.runs.some(r=>liveRun(r)&&(r.protected||r.approval))&&
   intent!=='edit'&&!routingIssue(selected)&&!changedTeam(selected)&&selected.some(usableWorker)&&
   !selected.some(b=>b.write||b.role==='router'||b.parent)&&
   info?.available===true&&selected.some(b=>b.provider==='gravity')&&
   selected.every(b=>b.provider!=='gravity'||!b.model||!info.models?.length||info.models.some(m=>m.id===b.model));
 };
 let isolationReason='';
 const refreshRoute=()=>{
  if(!route)return;
  const selected=picked(),{failed,login,passed}=currentCheck();
  const isolated=!!isolationReason;
  if(!skipOnce&&(!selected.some(b=>b?.provider==='gravity')||changedTeam(selected)||privateRoom()||onWindows()||
     isolated&&passed)){route.hidden=true;return}
  const update=(id,text)=>{if($(id).textContent!==text)$(id).textContent=text};
  const option=skipOnce||skipOption(selected);
  $('dispatchSkipRow').hidden=skip.hidden=!option;
  route.classList.toggle('skipOnce',!!skipOnce);
  if(option){
   const names=option.omitted.map(b=>b.name).join('、');
   update('dispatchSkipOnce',skipOnce?'撤销跳过':'本次跳过 Antigravity');
   update('dispatchSkipHint',skipOnce?'仅本次调整，项目默认不变。撤销后可修改分工。':
    (helperLimit?'保留隔离、助手和预算。':'保留隔离和预算。')+'本次不派给 '+names+'。');
   skip.disabled=!!skipOnce&&!validSkip(true);
   if(skipOnce){
    accept.disabled=!validSkip();
    route.classList.toggle('attention',accept.disabled);
    $('dispatchDesktopRow').hidden=switchRoute.hidden=true;
    update('dispatchRouteCheck',accept.disabled?
      (skip.disabled?'成员或权限已变化，请关闭后重新核对分工。':'检查结果已变化，请撤销跳过后重新核对。'):
      '本次已跳过 '+names+'。保留隔离和调用上限，点「开始派工」才会发送。');
    if(accept.disabled)return;
   }
  }
  const change=desktopOnce!==null;
  const offer=isolated&&helperLimit&&login&&desktopAllowed(selected)&&!!dispatchGoal();
  const risk='Antigravity 桌面会话沿用项目权限并保留对话历史。只读要求由提示词传达，无法强制隔离。';
  const detail=login?'Antigravity 桌面已连接，但隔离环境无法沿用本机登录。无需单独申请只读授权。':
   failed?'Antigravity 上次隔离检查未通过。派工前会重新检查。':'派工前会先检查 Antigravity 的隔离环境，通过后才会调用规划模型。';
  // State packets can arrive while this dialog is open. Announce only changes.
  update('dispatchRouteTitle','已选 '+selected.length+' 位成员 · '+(helperLimit?'临时助手上限 '+helperLimit:'本轮临时助手已关闭'));
  update('dispatchRoles',dispatchRoles(selected));
  $('dispatchRoles').title=selected.map(b=>b.name+' · '+provider(b)).join('、');
  if(skipOnce)return;
  update('dispatchRouteCheck',isolated?isolationReason+'需要隔离执行。'+detail:
   change?'仅本次改用桌面端，成员和默认设置不变。点「开始派工」后才会发送。':'');
  update('dispatchRouteScope',!isolated?risk:offer?'保留成员，仅本次关闭助手。'+risk:
   failed?'请改选已通过隔离检查的成员，或保留当前选择重新检查。':'');
  $('dispatchDesktopRow').hidden=isolated&&!failed;
  switchRoute.hidden=!offer&&!change;
  update('dispatchDesktopOnce',change?'撤销切换':'本次改用桌面端');
  route.classList.toggle('attention',!!(isolated&&failed));
  route.classList.toggle('desktopOnce',change);
  route.hidden=false;
 };
 const updateDefault=rememberDispatchButton(()=>{
  const callLimit=readCallLimit(callInput);
  if(skipOnce||desktopOnce!==null||callLimit===null||accept.disabled)return null;
  return {mode:'auto',intent,teamwork,
   router:!routerChoice||routerChoice.disabled?preset.router:routerChoice.checked,
   helperLimit:requestedLimit,callLimit};
 },()=>({leader:owner.id,members:choices.filter(el=>el.checked).map(el=>el.dataset.person)}));
 const checkScope=event=>{
  if(skipOnce&&event)return refreshRoute();
  intent=$('modalContent').querySelector('input[name="intent"]:checked').value;
  teamwork=$('modalContent').querySelector('input[name="teamwork"]:checked')?.value||'balanced';
  const restriction=routingIssue(picked());
  if(routerChoice){
   routerChoice.disabled=!!(restriction||issue(router));
   if(routerChoice.disabled)routerChoice.checked=false;
  }
  const selected=picked();
  const independent=!!routerChoice?.checked;
  const images=dispatchImageScope(independent?router:owner);
  if(images){
   $('dispatchImageScope').textContent=images.message;
   $('dispatchImageScope').classList.toggle('warning',images.blocked);
  }
  if(shareFollow)$('followScopeHint').textContent=shareFollow.checked?
    (independent?'上轮目标与交付摘录会发给负责人、独立 Router 和本轮执行组员。':'上轮目标与交付摘录会发给负责人和本轮执行组员。'):
    '默认只把上轮目标与交付摘录发给本轮负责人 '+owner.name+'（'+provider(owner)+'）。';
  $('candidateCount').textContent=`已选 ${selected.filter(b=>b&&b.id!==owner.id&&b.role!=='router').length} 位候选人。`;
  const helperIssue=restriction||(!selected.some(usableWorker)?'请勾选一名可用的 Worker，再启用临时子智能体。':'');
  if(desktopOnce!==null&&(event?.target?.dataset.person||intent==='edit'||limits.includes(event?.target))){
   requestedLimit=desktopOnce;desktopOnce=null;
  }
  if(limits.includes(event?.target))requestedLimit=Number(event.target.value);
  helperLimit=helperIssue?0:requestedLimit??(independent?2:0);
  for(const el of limits){
   el.checked=Number(el.value)===helperLimit;
   el.disabled=!!helperIssue;
  }
  const managed=independent||helperLimit>0;
  const {writers,blocked,need}=checkTeam(selected,managed);
  const unavailable=router&&issue(router)?' · '+router.name+' '+issue(router):
    !router&&preset.router?' · 无可用的独立 Router':'';
  $('routingSummary').textContent=independent?router.name+' 决定人员分工 · '+provider(router):
    owner.role==='king'?'Supervisor 兼任 Router'+unavailable:owner.name+' 负责本轮分工';
  const charges=helperLimit?'子智能体按需额外调用执行者的同款模型，全组最多并发 3 次。父级核验，任务结束后释放。':
    helperIssue?'':'开启后，子智能体会额外调用执行者的模型。';
  $('helperHint').textContent=(managed?'全员使用受控只读临时会话，仅主管交付。':'')+
    (independent?'独立 Router 消耗模型额度。':'')+charges+(helperIssue&&requestedLimit?'本轮已关闭临时子智能体。':'')+helperIssue;
  // The payload confirms the original room sessions. The engine then isolates
  // protected turns, including text work with an intermediate parent.
  isolationReason=dispatchIsolationReason(selected,intent,helperLimit);
  const isolated=!!isolationReason;
  $('sessionBoundary').textContent=onWindows()||isolated?'':
    selected.some(b=>b?.provider==='gravity')?'Antigravity 桌面会话沿用项目权限，只读要求由提示词传达。':'原会话沿用客户端权限。';
  const hint=intent==='edit'?'由 Worker 只读检查项目，提交文件提案。':
   intent==='deliver'?'由 Worker 只读交付报告、补丁等可用成果。':
   (scope.supervisorOnly||managed?'按目标安排组员执行或复核。':'咨询可直接答复，需要交付时由 Worker 制作。')+(!writers.length?'当前未选可提交文件提案的 Worker。':'');
  const rule=teamwork==='shared'?'至少 2 位 Worker 或 Reviewer 接手。'+
    (intent==='edit'?'Worker 提交提案，另一人交付独立成果或复核改动。':
     intent==='deliver'?'Worker 只读交付，另一人交付独立成果或复核。':'需要交付时，由另一人分担制作或独立复核。'):
    hint+(scope.supervisorOnly&&!canShare&&!unavailableShared?'多人协作需至少 2 位可用的 Worker 或 Reviewer。':'');
  $('dispatchHint').textContent=need||rule+(!intent&&writers.length&&blocked?' 本轮无法修改文件。'+blocked:'');
  $('dispatchHint').classList.toggle('warning',!!need);
  const brief=$('proposalBrief');
  brief.hidden=intent==='deliver'||(!intent&&!writers.length);
  brief.innerHTML=brief.hidden?'':proposalBrief(selected);
  const invalid=readCallLimit(callInput)===null;
  callInput.setAttribute('aria-invalid',String(invalid));
  $('callLimitStatus').textContent=invalid?`请输入 0 至 ${maxCalls} 的整数。`:`填 0 沿用 ${maxCalls} 轮安全上限`;
  accept.disabled=!!need||invalid||!!images?.blocked;
  refreshRoute();
  updateDefault();
  for(const el of choices){
    const b=find(el.dataset.person);
    if(!b||issue(b)||el===routerChoice)continue;
    const label=el.closest('label');
    label.querySelector('.choiceSession').textContent=sessionLabel(b,temporary(b),el.checked&&isolated);
    label.querySelector('.choicePolicy').textContent=canPropose(b)&&intent!=='deliver'?'可提案':'只读分工';
  }
 };
 callInput.addEventListener('input',checkScope);
 $('modalContent').addEventListener('change',checkScope);
 if(route){
  route.refresh=refreshRoute;
  skip.addEventListener('click',()=>{
   if(skipOnce){
    if(!validSkip(true))return refreshRoute();
    for(const x of skipOnce.inputs){x.el.checked=x.checked;x.el.disabled=x.disabled}
    skipOnce=null;
   }else{
    const team=picked(),option=skipOption(team);
    if(!option)return refreshRoute();
    const inputs=[...$('modalContent').querySelectorAll('input')].map(el=>({
     el,value:el.value,disabled:el.disabled,checked:el.checked,omit:option.omitted.some(b=>b.id===el.dataset.person)
    }));
    const people=team.map(({id,parent,name})=>({id,parent,name}));
    skipOnce={people,omitted:option.omitted,at:S.providers.gravity.readonly.at,inputs};
    for(const x of inputs)if(x.omit)x.el.checked=false;
   }
   checkScope();
   if(skipOnce)for(const x of skipOnce.inputs)x.el.disabled=true;
  });
  switchRoute.addEventListener('click',()=>{
   if(skipOnce)return;
   if(desktopOnce!==null){
    requestedLimit=desktopOnce;desktopOnce=null;
   }else{
    refreshRoute();
    if(route.hidden||switchRoute.hidden||!helperLimit)return;
    desktopOnce=helperLimit;requestedLimit=0;
   }
   checkScope();
  });
 }
 checkScope();
}


function groupedRuns(){
 const map=new Map();
 for(const r of S.runs){
  const key=r.thread||r.id;
  if(!map.has(key))map.set(key,[]);
  map.get(key).push(r);
 }
 return map;
}
function stepTiming(item){
 const start=at(item.start),end=at(item.end),live=item.status==='running';
 if(!start||(!end&&!live)||end&&item.end<item.start)return '<small>—</small>';
 return `<small title="${start} – ${end||'执行中'}">${duration(item)}</small>`;
}
function stepReply(run,id,item,reply){
 if(run.approval)return '';
 if(run.compacted)return retainedNote(run,item)?`<p class="fine">${h(item.note)}</p>`:'';
 const live=find(id);
 const current=liveRun(run)&&live?.flowId===run.id&&(run.mode!=='auto'||live.step===item.id);
 const text=reply||item.note||(current&&item.status==='running'?live.summary||'正在处理':states[item.status]);
 return text?messageMarkdown(text):'';
}
function runStepCard(key,open,heading,content){
 const row=`<span class="runStep">${heading}</span>`;
 if(!content.trim())return `<div class="retiredStep">${row}</div>`;
 return `<details data-key="${h(key)}" ${open.has(key)?'open':''}><summary>${row}</summary>${content}</details>`;
}
function stepOutline(run,answers,open){
 if(run.approval)return '';
 const lead=run.participants?.[run.leader];
 const description=run.plan||(liveRun(run)&&run.stage==='plan'?'正在拆解任务':'');
 const plan=`<div class="line"><strong class="clip">${h(lead?.name||'历史成员')} · 负责人</strong>${lead&&Object.hasOwn(roles,lead.role)?roleTag(lead):''}</div>
   ${description?'<p class="fine">'+h(description)+'</p>':''}`;
 return plan+(run.steps||[]).map((s,i)=>{
  const who=run.participants?.[s.member];
  const deps=(s.after||[]).map(k=>run.steps.findIndex(d=>d.id===k)+1).filter(Boolean);
  const text=answers.filter(m=>m.from===s.member&&m.step===s.id).map(m=>m.text).join('\n');
  const meta=[aliases[who?.provider],run.temporary?.includes(s.member)&&'临时会话',deps.length&&'依赖步骤 '+deps.join('、')].filter(Boolean);
  const content=(s.task?`<pre class="assignment">${h(s.task)}</pre>`:'')+stepProof(run,s)+stepReply(run,s.member,s,text);
  return runStepCard('step-'+s.id,open,
   `<b class="clip">${i+1}. ${h(who?.name||'历史成员')}</b>${who&&Object.hasOwn(roles,who.role)?roleTag(who):''}<span class="clip stepPreview">${h(s.task)}</span>
   ${stepTiming(s)}${status(s)}`,
   (meta.length&&content?`<p class="fine">${h(meta.join(' · '))}</p>`:'')+content);
 }).join('');
}


// Keep the latest goal discoverable even when a reply is taller than the panel.
function taskTitle(r){
 const text=(r.text||'').trim();
 const heading=text.match(/^【([^】\n]{1,100})】/);
 const value=heading?heading[1].replace(/^[^｜|]{1,40}转交[｜|]\s*/,''):text.split('\n',1)[0];
 return value.replace(/^#{1,6}\s+/,'').replace(/^\*\*(.*?)\*\*$/,'$1').trim()||'本次任务';
}
function taskContext(chat,sel){
 const r=S.runs[0],bar=$('taskContext');
 bar.hidden=!chat||!r;
 if(bar.hidden){dom('taskContext','');return}
 const active=liveRun(r),name=taskTitle(r),unverified=unverifiedEdit(r);
 const hint=sel?'返回主对话':active?'定位当前任务':'查看任务开头';
 const review=r.approval&&approvalState(r);
 const outcome=review?.action||(active?'进度':r.blocker?'规划受阻':unverified?'待核实':r.status==='done'?'结果':'状态');
 dom('taskContext',btn('jumpThread',dot(review?.state||(r.blocker||unverified?'waiting':h(r.status)))+
   `<span class="clip">${h(name)}</span>`,r.id,'taskName',hint+' · '+name)+
   (sel?btn('jumpThread',ico('back',13)+'主对话',r.id,'textBtn'):
    btn('jumpResult',outcome,r.id,'textBtn'))+
   ib('run','list','任务详情 · '+name,r.id,'',15));
}
function locateExchange(id,result=false){
 if(!S.runs.some(r=>r.id===id))return;
 if(ui.selected||ui.right!=='chat')selectMember();
 const box=$('inbox'),r=S.runs.find(v=>v.id===id);
 const section=[...box.querySelectorAll('.exchange')].find(el=>el.dataset.run===id);
 if(!section)return;
 const anchor=result?section.querySelector(':scope > .taskProblem,:scope > .chatItem:not(.mine),:scope > .oldSummary')||
  section.querySelector(':scope > .runFold')||section:section;
 if(result&&liveRun(r)){box.scrollTop=box.scrollHeight;return}
 box.scrollTop+=anchor.getBoundingClientRect().top-box.getBoundingClientRect().top-12;
}
