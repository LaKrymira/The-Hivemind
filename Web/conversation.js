'use strict';
// This is a view over the current room. Folding an exchange never changes the
// underlying messages, creates a client thread or starts a model.
const conversation={mode:'auto',leader:'',follow:'',folds:new Map()};
function resetConversation(){
 Object.assign(conversation,{mode:'auto',leader:'',follow:''});conversation.folds.clear();
}
const canLead=b=>!!b?.enabled&&b.provider!=='peer'&&(b.role==='king'||(!supervised()&&b.role==='worker'));
const currentLead=()=>canLead(find(conversation.leader))?find(conversation.leader):S.bees.find(b=>b.role==='king');
const isAuto=()=>ui.target==='flow'&&conversation.mode==='auto';
const liveRun=r=>['running','paused'].includes(r.status);
const foldedOpen=(key,initial)=>conversation.folds.get(key)??initial;
function foldSection(key,caption,content,initial=false,css=''){
 const open=foldedOpen(key,initial);
 return `<div class="threadFold ${css}${open?' isOpen':''}">
  <button class="foldTrigger" aria-expanded="${open}" data-act="foldChat" data-id="${h(key)}">
   <span class="twisty">${ico('next',14)}</span>${caption}</button>
  ${open?'<div class="threadInside">'+content()+'</div>':''}</div>`;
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
   next.nextElementSibling?.animate([{opacity:0,transform:'translateY(-3px)'},{opacity:1,transform:'none'}],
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
  <div class="bubble">${messageMarkdown(text.slice(0,1200))}${text.length>1200?btn('message','… 展开全文',m.id,'textBtn'):''}</div>
  <div class="msgActions">${m.pending&&find(m.to)?.replies?btn('resumeMail',find(m.to)?.returning?'回传中':'回传给 '+h(title(m.to)),m.to,'textBtn clip','可在下一轮自动传递',!!find(m.to)?.returning):m.delivery?h(m.delivery):m.passive?'来自原会话':m.to==='user'?'发给你':''}${restore}${ib('copyMsg','copy','复制消息',m.id,'',13)}${b?ib('select','chat','单独回复',b.id,'',13):''}</div>
  </div></div>`;
}
function streamItem(b){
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
 if(!run.compacted)return '';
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
 const spare=Object.entries(run.eligible||{}).filter(([id])=>!run.participants?.[id]).map(([,p])=>p?.name).filter(Boolean);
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
function taskEvidence(run,detail=false,open,work=memberWork(run)){
 const {rows,team}=work,auto=run.mode==='auto',planning=liveRun(run)&&['plan','king'].includes(run.stage);
 const skill=run.skill==='hivemind-supervisor'&&run.supervised;
 if(run.blocker)return (skill&&detail?supervisorBrief():'')+`<div class="taskProblem">受阻 · ${h(run.blocker)}</div>`;
 if(planning&&!detail)return skill?`<div class="taskEvidence"><span>主管技能 · 正在规划分工</span></div>`:'';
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
 return extra+(lines.length?`<div class="taskEvidence${detail?' full':''}">${lines.join('')}</div>`:'');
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
function runExchange(run,items,latest){
 const auto=run.mode==='auto',busy=liveRun(run),lead=run.participants?.[run.leader];
 if(run.compacted)items=items.filter(m=>(m.from==='user'||m.to==='user')&&m.text?.trim());
 const question=items.find(m=>m.id===run.message||m.stage==='goal')||items.find(m=>m.from==='user'&&m.to==='flow');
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
  return compactNotice(run)+roster+outline+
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
 const notice=['error','stopped'].includes(run.status)?
   `<div class="taskProblem">${h(run.summary||states[run.status])}</div>`:'';
 const answer=final.map(m=>chatItem(m)).join('')||
   (run.status==='done'&&run.summary?`<div class="oldSummary">${messageMarkdown(run.summary)}</div>`:'');
 return `<section class="exchange" data-run="${h(run.id)}"${run.status==='done'?' data-finished':''}>
    ${question?chatItem(question,auto||run.supervised?lead?.name:'整条流水线'):`<div class="oldGoal">${messageMarkdown(run.text)}</div>`}
    ${taskEvidence(run,false,null,members)}
    ${hasWork?foldSection((run.compacted?'archive-':'run-')+run.id,heading,work,!run.compacted&&((busy&&!run.supervised)||(run.status==='error'&&members.rows.length<=4)),'runFold'):''}
    ${notice}${answer}
    ${!busy&&latest?`<div class="threadNav">${btn('follow',ico('chat',13)+'接着追问',run.id,'textBtn','把本次目标与交付作为下轮背景',S.busy)}${btn('run',ico('list',13)+'详情',run.id,'textBtn')}</div>`:''}
   </section>`;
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
 const auto=isAuto(),flow=ui.target==='flow';
 pop(t,`<div class="popTitle">主对话</div>`+
   btn('dispatchMode',ico('graph')+'自动派工'+(auto?ico('check',14):''),'auto')+
   btn('dispatchMode',ico('layers')+'整条流水线'+(flow&&!auto?ico('check',14):''),'full')+
   (supervised()?'<hr><div class="popTitle">主管问答</div>':'<hr><div class="popTitle">单独沟通</div>')+S.bees.filter(b=>!supervised()||b.role==='king').map(b=>btn('select',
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
    ${b.write?'<p class="fine">新主管将失去写入权限。需要修改文件时，请为其他 Worker 单独开启。</p>':''}
    ${onWindows()&&b.provider==='gravity'?'<p class="fine">Antigravity 将通过官方 CLI 独立执行每次任务。</p>':b.attached||b.provider==='gravity'?'<p class="fine">主控消息将发送到原客户端并沿用其权限。</p>':''}
    ${textSource(b.provider)?'<p class="fine">该主管只接收文字，读取和修改文件由有工具的成员负责。</p>':''}`,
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
 const auto=isAuto(),lead=currentLead(),previous=!dest&&S.runs.find(r=>r.id===conversation.follow);
 const main=btn('targets',(dest?art(dest,false):ico(auto?'graph':'layers',15))+
    `<b class="clip">${h(dest?dest.name:auto?'自动派工':'整条流水线')}</b>`+ico('chevron',13),'','targetBtn');
 dom('recipient',main+((auto||supervised())&&lead?btn('leaders',ico('crown',14)+`<span class="clip">${h(lead.name)}</span>`+
      ico('chevron',12),'','leadBtn',(supervised()?'切换主控 · ':'本次负责人 · ')+lead.name+' · '+provider(lead)+' · '+labelOf(lead)):
     dest?.status==='running'?chip('补充消息','active'):canLead(dest)?btn('leadDirect',ico('graph',14)+'让它分工',dest.id,'assignBtn','让 '+dest.name+' 负责拆解任务'):
     dest?chip(dest.write?'可修改':'单独消息'):chip('按角色依次执行')));
 $('followUp').hidden=!previous;
 dom('followUp',previous?`${ico('history',13)}<span class="clip" title="${h(previous.text)}">追问 · ${h(previous.text)}</span>${ib('endFollow','close','取消引用')}`:'');
 $('prompt').placeholder=!S.root?'打开工作间后开始…':dest?'发给 '+dest.name+'…':previous?'继续刚才的任务…':
   auto?(supervised()?'描述目标，主管会交给组员执行…':'描述目标，负责人会按需分工…'):'所有启用成员按角色依次处理…';
}
function sessionLabel(b,temporary){
 if(textSource(b.provider))return '临时文字推理';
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
  <b>主管技能</b><span>开局自动启用，主管只做规划、分工与验收。</span></div>`;
}
function dispatchOption(name,label,options,disabled=''){
 return `<div class="dispatchOption"><b id="${name}Label">${label}</b>
  <div class="intentChoice" role="radiogroup" aria-labelledby="${name}Label" aria-describedby="dispatchHint">
    ${options.map(([key,text],i)=>`<label><input type="radio" name="${name}" value="${key}" ${i?'':'checked'} ${disabled&&disabled===key?'disabled':''}><span>${text}</span></label>`).join('')}
  </div></div>`;
}
function confirmPipeline(nodes,dispatch){
 const scope={supervisorOnly:supervised(),privateMode:privateRoom(),members:nodes.map(b=>b.id)};
 const root=S.root,room=S.room,follow=S.runs.find(r=>r.id===conversation.follow);
 if(!room)return toast('工作间正在连接，请稍候。',true);
 if(conversation.follow&&!follow)return toast('此前任务已不在记录中，请重新选择。',true);
 const skipped=S.bees.filter(b=>b.enabled&&privateExclusion(b));
 const roster=nodes.map(b=>`<div class="autoChoice">${art(b,false)}
    <span class="choiceBody"><b class="clip">${h(b.name)}</b> ${roleTag(b)}
    <small class="clip">${h(provider(b))} · ${h(sessionLabel(b,room.temporary.includes(b.id)))}</small></span>
    <span class="choicePolicy">${b.write?'可修改':'只读分工'}</span></div>`).join('');
 confirmDo('启动这条流水线？',`<p class="confirmGoal">${h($('prompt').value.trim().slice(0,420))}</p>
   ${scope.supervisorOnly?supervisorBrief():''}
   ${follow?`<p class="fine">将把上次目标与交付摘录一并发给本轮成员。<br>${h(follow.text.slice(0,140))}</p>`:''}
   <p>${h(pathName(root))} · ${nodes.length} 位成员。所有步骤收进主对话，临时执行不会另建常驻对话。</p>
   ${skipped.length?`<p class="fine">本次将跳过未接入或不兼容的成员及下级 · ${h(skipped.map(b=>b.name).join('、'))}</p>`:''}
   <div class="autoRoster pipelineRoster">${roster}</div>
   <p class="fine">各成员使用自己的模型额度，下游会收到上游公开成果。${onWindows()?'只有获准的 Worker 可以修改项目文件。':'原会话与 Antigravity 沿用客户端权限。已配对成员需主动接收并回复。'}</p>`,
   ()=>{if(root===S.root)dispatch(null,{...room,...scope,follow:follow?.id||''})},'确认启动');
}
function confirmDispatch(dispatch){
 const owner=currentLead();
 if(!canLead(owner))return toast('请点输入框上方的负责人，选择 Supervisor 或 Worker。',true);
 const issue=b=>b.sourceDisabled?'来源未接入，请更换主控或从设置中接入':privateRoom()&&(b.provider==='gravity'||b.provider==='peer'||b.attached)?'不支持临时协作':!b.enabled?'未参与':b.provider==='peer'&&!b.listening?'等待接收':
   b.autoIssue||(b.provider!=='peer'&&!S.providers[b.provider]?.available?'待连接':'');
 if(issue(owner)){toast(owner.name+' · '+issue(owner),true);return}
 const participants=[owner,...S.bees.filter(b=>b.enabled&&b.id!==owner.id&&b.role!=='king')];
 const temporary=b=>textSource(b.provider)||(!b.attached&&['cage','codex'].includes(b.provider)&&(privateRoom()||b!==owner||b.temporaryLead||b.codexInUse));
 const describe=b=>issue(b)||sessionLabel(b,temporary(b));
 const follow=S.runs.find(r=>r.id===conversation.follow);
 if(conversation.follow&&!follow){toast('此前的任务已不在历史中，请重新选择。',true);return}
 const root=S.root,scope={supervisorOnly:supervised(),privateMode:privateRoom()};
 const isTeammate=b=>b&&b.id!==owner.id&&['worker','review'].includes(b.role)&&!issue(b);
 const canShare=new Set(participants.filter(isTeammate).map(b=>b.id)).size>=2;
 const canWrite=b=>b.role==='worker'&&b.write&&['codex','cage','gravity'].includes(b.provider);
 let intent,teamwork;
 confirmDo('交给 '+owner.name+' 自动派工？',`<p class="confirmGoal">${h($('prompt').value.trim().slice(0,420))}</p>
  ${follow?`<div class="followScope">
    <span class="clip" title="${h((follow.text||'').slice(0,140))}">上次目标 · ${h(taskTitle(follow))}</span>
    <label><input id="shareFollow" name="shareFollow" type="checkbox" aria-describedby="followScopeHint">将上轮摘录同步给本轮执行组员</label>
    <small id="followScopeHint" aria-live="polite"></small></div>`:''}
  ${scope.supervisorOnly?supervisorBrief():''}
  <div class="dispatchOptions">
   ${dispatchOption('intent','交付方式',[['','自动判断'],['deliver','交付成果'],['edit','修改文件']])}
   ${scope.supervisorOnly?dispatchOption('teamwork','组员分工',[['balanced','按需分工'],['shared','多人协作']],canShare?'':'shared'):''}
  </div>
  <p class="intentHint" id="dispatchHint" aria-live="polite"></p>
  <div class="autoRoster">${participants.map(b=>`<label class="autoChoice" title="${h(issue(b)||b.duty||provider(b))}">
   <input type="checkbox" data-person="${h(b.id)}" ${!issue(b)?'checked':''} ${b===owner||issue(b)?'disabled':''}>
   ${art(b,false)}<span class="choiceBody"><b class="clip">${h(b.name)} ${b===owner?' · 负责人':''}</b>
   <small class="clip">${h(roles[b.role])} · ${h(provider(b))} · ${h(describe(b))}</small></span>
   <span class="choicePolicy">${issue(b)?'不派工':b.write?'可修改':'只读分工'}</span></label>`).join('')}</div>
  <p class="fine"><span id="candidateCount"></span>每轮可派出 16 位组员，最多 16 步、3 步同时进行。仅实际调用消耗额度。临时执行不另建常驻对话。${onWindows()?'':'原会话与 Antigravity 沿用客户端权限。'}</p>`,
  ()=>{
   if(root!==S.root)return;
   const members=choices.filter(el=>el.checked).map(el=>el.dataset.person);
   dispatch({...scope,leader:owner.id,members,intent,teamwork,temporary:participants.filter(b=>members.includes(b.id)&&temporary(b)).map(b=>b.id),
             follow:follow?.id||'',...(follow&&shareFollow?.checked?{shareFollow:true}:{})});
  },'开始派工');
 const choices=[...$('modalContent').querySelectorAll('[data-person]')],shareFollow=$('shareFollow');
 const checkScope=()=>{
  intent=$('modalContent').querySelector('input[name="intent"]:checked').value;
  teamwork=$('modalContent').querySelector('input[name="teamwork"]:checked')?.value||'balanced';
  if(shareFollow)$('followScopeHint').textContent=shareFollow.checked?
    '上轮目标与交付摘录会发给负责人和本轮执行组员。':'默认只把上轮目标与交付摘录发给负责人。';
  const selected=choices.filter(el=>el.checked).map(el=>find(el.dataset.person));
  $('candidateCount').textContent=`已选 ${selected.filter(b=>b&&b.id!==owner.id).length} 位候选人。`;
  const workers=selected.filter(b=>b?.role==='worker'&&!issue(b)),writers=workers.filter(canWrite);
  const shared=teamwork==='shared',count=new Set(selected.filter(isTeammate).map(b=>b.id)).size;
  const need=intent==='edit'&&!writers.length?'请勾选一名允许修改文件的 Worker。可在成员设置中调整权限。':
    intent==='deliver'&&!workers.length?'请勾选一名 Worker 来制作成果。':
    shared&&count<2?'请勾选至少 2 位不同的 Worker 或 Reviewer。主管和 Liaison 不计入。':
    scope.supervisorOnly&&!count?'请选一名 Worker 或 Reviewer。只需问答时可直接选主管。':'';
  const hint=intent==='edit'?'由可写 Worker 修改并验证项目文件。':
   intent==='deliver'?'由 Worker 只读交付报告、补丁等可用成果。':
   (scope.supervisorOnly?'按目标安排组员执行或复核。':'咨询可直接答复，需要交付时由 Worker 制作。')+(!writers.length?'当前未选可写 Worker。':'');
  const rule=shared?'至少 2 位 Worker 或 Reviewer 接手。'+
    (intent==='edit'?'可写 Worker 修改并验证，另一人交付独立成果或复核改动。':
     intent==='deliver'?'Worker 只读交付，另一人交付独立成果或复核。':'需要交付时，由另一人分担制作或独立复核。'):
    hint+(scope.supervisorOnly&&!canShare?'多人协作需至少 2 位可用的 Worker 或 Reviewer。':'');
  $('dispatchHint').textContent=need||rule;
  $('dispatchHint').classList.toggle('warning',!!need);
  $('overlay').querySelector('[data-act="confirmed"]').disabled=!!need;
  for(const el of choices){
    const b=find(el.dataset.person);
    if(b&&!issue(b))el.closest('label').querySelector('.choicePolicy').textContent=
      canWrite(b)&&intent!=='deliver'?'可修改':'只读分工';
  }
 };
 $('modalContent').addEventListener('change',checkScope);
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
 dom('taskContext',btn('jumpThread',dot(r.blocker||unverified?'waiting':h(r.status))+
   `<span class="clip">${h(name)}</span>`,r.id,'taskName',hint+' · '+name)+
   (sel?btn('jumpThread',ico('back',13)+'主对话',r.id,'textBtn'):
    btn('jumpResult',active?'进度':r.blocker?'受阻':unverified?'待核实':r.status==='done'?'结果':'状态',r.id,'textBtn'))+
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
