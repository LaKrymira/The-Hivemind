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
 <div class="bubble streaming"><span id="stream-${h(b.id)}">${h(b.stream||b.summary||'等待回复…')}</span><i></i></div></div></div>`;
}
function discussion(key,list,label='组内讨论'){
 if(!list.length)return '';
 const names=[...new Set(list.flatMap(m=>[m.from,m.to]).filter(id=>find(id)).map(title))];
 return foldSection('chat-'+key,`${ico('message',14)}<b>${h(label)}</b><span class="clip">${h(names.join('、'))}</span><small>${list.length} 条</small>`,
   ()=>list.map(m=>chatItem(m)).join(''),list.some(m=>m.pending||m.delivery==='等待确认'),'sideChat');
}
function recordedEdits(run,member,step){
 const edits=(S.transfers||[]).filter(t=>t.run===run.id&&t.actor&&t.path&&t.phase==='done'&&
  ['write','edit','create','move','delete'].includes(t.kind)&&(!member||t.actor===member)&&(!step||t.step===step));
 return [...new Set(edits.map(t=>t.path))];
}
function stepProof(run,s){
 const files=recordedEdits(run,s.member,s.id);
 return (s.deliverable?`<p class="stepGoal"><b>交付与验收</b> ${h(s.deliverable)}</p>`:'')+
   (files.length?`<p class="stepGoal"><b>工具报告改动</b> ${h(files.join('、'))}</p>`:
    s.write&&s.status==='done'?'<p class="fine">已收到回复，未收到本步成功修改文件的工具记录。</p>':'');
}
function taskEvidence(run,detail=false){
 if(run.blocker)return `<div class="taskProblem">受阻 · ${h(run.blocker)}</div>`;
 const people=run.participants||{},auto=run.mode==='auto';
 if(!Object.keys(people).length||auto&&run.stage==='plan'&&liveRun(run))return '';
 const started=auto?(run.steps||[]).filter(s=>s.start||['running','done'].includes(s.status)):
    Object.entries(people).filter(([,v])=>v.start||['running','done'].includes(v.status)).map(([member])=>({member}));
 const producers=started.filter(s=>s.deliverable);
 const workers=started.filter(s=>people[s.member]?.role==='worker');
 const names=steps=>[...new Set(steps.map(s=>people[s.member]?.name).filter(Boolean))].join('、');
 const review=started.filter(s=>people[s.member]?.role==='review');
 const handled=producers.length?'负责产物 · '+names(producers):workers.length?'Worker 接手 · '+names(workers):
    review.length?'评审 · '+names(review):auto&&!run.steps?.length&&run.status==='done'?'负责人直接答复':
    started.length&&auto?'接手 · '+names(started):'';
 const lines=handled?[handled]:[];
 if(detail&&review.length&&workers.length)lines.push('评审 · '+names(review));
 const edits=recordedEdits(run);
 if(edits.length){
  const authors=Object.keys(people).filter(id=>recordedEdits(run,id).length).map(id=>people[id].name);
  lines.push('工具报告改动 '+edits.length+' 个文件'+(authors.length?' · '+authors.join('、'):''));
 }else if(run.intent==='edit'&&run.status==='done')lines.push('已回复，文件改动待核实');
 if(detail&&run.changes?.length)lines.push('任务期间观察到 '+run.changes.length+' 个路径变化，单凭磁盘记录无法判断作者。');
 if(!lines.length)return '';
 return `<div class="taskEvidence${detail?' full':''}">${lines.map(text=>`<span title="${h(text)}">${h(text)}</span>`).join('')}</div>`;
}
function autoStep(run,s,i,notes){
 const p=run.participants[s.member],b=find(s.member);
 const deps=s.after.map(id=>run.steps.findIndex(v=>v.id===id)+1).join('、');
 const current=b&&b.flowId===run.id&&b.step===s.id&&b.status==='running';
 const part=notes.filter(m=>m.step===s.id);
 const details=()=>`<p class="stepTask">${h(s.task)}</p>${stepProof(run,s)}
   ${deps?'<div class="fine">依赖步骤 '+h(deps)+'</div>':''}
   ${part.map(m=>chatItem(m)).join('')||(!current&&s.note?`<p class="stepNote">${h(s.note)}</p>`:'')}
   ${current?streamItem(b):''}`;
 return foldSection('work-'+run.id+'-'+s.id,
  `<span class="stepNumber ${h(s.status)}">${s.status==='done'?ico('check',13):i+1}</span>
   <span class="stepLabel"><b class="clip">${h(p?.name||title(s.member))}</b><span class="clip">${h(s.task)}</span></span>
   <span class="stepState ${h(s.status)}">${dot(s.status)}${h(states[s.status]||'等待')}</span>`,
   details,s.status==='error'||current,'stepFold');
}
function runExchange(run,items,latest){
 const auto=run.mode==='auto',busy=liveRun(run),lead=run.participants?.[run.leader];
 const question=items.find(m=>m.id===run.message||m.stage==='goal')||items.find(m=>m.from==='user'&&m.to==='flow');
 let final=items.filter(m=>m!==question&&m.to==='user'&&(!auto||m.stage==='final'));
 let inner=items.filter(m=>m!==question&&!final.includes(m));
 // Older pipelines without a Liaison copied the last answer under “流水线”.
 // Keep all stored records intact, but display a single attributed delivery.
 if(!auto&&final.length===1&&final[0].from==='flow'){
  const author=inner.findLast(m=>m.to==='flow'&&m.from!=='user'&&m.text===final[0].text);
  if(author){
   inner=inner.filter(m=>m!==author);
   final=[{...author,to:'user'}];
  }
 }
 const children=S.children.filter(c=>c.run===run.id);
 const count=run.steps?.length||0;
 const hasWork=busy||count||inner.length||children.length||run.status!=='done';
 const active=busy&&S.bees.filter(b=>b.flowId===run.id&&b.status==='running');
 const work=()=>{
  const extras=auto?inner.filter(m=>!run.steps?.some(s=>m.step===s.id)):inner;
  return (run.plan?`<p class="planText">${h(run.plan)}</p>`:'')+
   (auto?(run.steps||[]).map((s,i)=>autoStep(run,s,i,inner)).join(''):'')+
   extras.map(m=>chatItem(m)).join('')+
   children.map(c=>btn('child',ico('branch',13)+`<span class="clip">${h(c.name)}</span>`+status(c),S.children.indexOf(c),'threadChild')).join('')+
   `<div class="threadNav">${btn('run',ico('list',13)+'任务详情',run.id,'textBtn')}${run.changes?.length?`<small>${run.changes.length} 个文件有变化</small>`:''}</div>`;
 };
 const heading=`<span class="foldIcon ${h(run.status)}">${ico(run.status==='done'?'check':run.status==='error'?'failed':'graph',14)}</span>
   <b class="clip">${h(busy?(run.status==='paused'?states.paused:stages[run.stage]):auto?(count?count+' 步分工':'任务记录'):'流水线讨论')}</b>
   <span class="clip">${busy&&active.length?h(active.map(b=>b.name).join('、')):auto?h((count&&run.status==='done'?'汇总 · ':'')+(lead?.name||'')):inner.length+' 条'}</span>
   <small>${busy?run.done+'/'+run.total:duration(run)}</small>`;
 const notice=['error','stopped'].includes(run.status)?
   `<div class="taskProblem">${h(run.summary||states[run.status])}</div>`:'';
 const answer=final.map(m=>chatItem(m)).join('')||
   (run.status==='done'&&run.summary?`<div class="oldSummary">${messageMarkdown(run.summary)}</div>`:'');
 return `<section class="exchange" data-run="${h(run.id)}"${run.status==='done'?' data-finished':''}>
    ${question?chatItem(question,auto||run.supervised?lead?.name:'整条流水线'):`<div class="oldGoal">${messageMarkdown(run.text)}</div>`}
    ${taskEvidence(run)}
    ${hasWork?foldSection('run-'+run.id,heading,work,(busy&&!run.supervised)||run.status==='error','runFold'):''}
    ${notice}${answer}
    ${!busy&&latest?`<div class="threadNav">${btn('follow',ico('chat',13)+'接着追问',run.id,'textBtn','把本次目标与交付作为下轮背景',S.busy)}${btn('run',ico('list',13)+'详情',run.id,'textBtn')}</div>`:''}
   </section>`;
}
function roomHistory(sel){
 if(sel)return S.messages.filter(m=>m.from===sel.id||m.to===sel.id||
   (m.from==='user'&&m.to==='flow'&&(!m.run||S.runs.find(r=>r.id===m.run)?.participants?.[sel.id])))
   .map(m=>chatItem(m)).join('');
 const byId=new Map(S.runs.map(r=>[r.id,{run:r,items:[]}]));
 const byMessage=new Map(S.runs.filter(r=>r.message).map(r=>[r.message,r.id]));
 const timeline=[],groups=new Map(),topics=new Map();
 let loose=null;
 // Old snapshots do not carry task IDs on the user's opening message.
 for(const m of S.messages){
  const rid=m.run||byMessage.get(m.id);
  let item=byId.get(rid);
  if(!item&&!rid&&m.from==='user'&&m.to==='flow'){
    item=[...byId.values()].find(({run,items})=>!run.message&&run.text===m.text&&!items.some(x=>x.from==='user'));
  }
  if(item){item.items.push(m);loose=null;continue}
  if(m.topic&&m.to!=='user'){
   if(!topics.has(m.topic))topics.set(m.topic,[]);
   topics.get(m.topic).push(m);continue;
  }
  if(m.from!=='user'&&m.to!=='user'&&m.to!=='flow'&&m.from!=='flow'){
   if(!loose){loose={at:m.at,sub:[]};timeline.push(loose)}
   loose.sub.push(m);continue;
  }
  loose=null;
  timeline.push({at:m.at,message:m});
 }
 for(const item of [...byId.values()].reverse()){
  const key=item.run.thread||item.run.id;
  if(!groups.has(key))groups.set(key,[]);
  groups.get(key).push(item);
 }
 for(const group of groups.values()){
  const item=group.at(-1);
  timeline.push({at:item.run.start||item.items[0]?.at,group});
 }
 for(const [topic,sub] of topics){
  const entry=timeline.findLast(e=>e.message?.replyTo===topic&&e.message?.to==='user')||
    timeline.find(e=>e.message?.id===topic);
  if(entry)entry.sub=sub;else timeline.push({at:sub[0].at,sub});
 }
 if(groups.size||topics.size)timeline.sort((x,y)=>(x.at||0)-(y.at||0));
 return timeline.map(entry=>{
   if(!entry.group)return (entry.message?chatItem(entry.message):'')+
     (entry.sub?discussion(entry.sub[0].id,entry.sub):'');
   const prior=entry.group.slice(0,-1),{run,items}=entry.group.at(-1);
   const past=prior.length?foldSection('past-'+run.id,
     `${ico('history',14)}<b>前文 · ${prior.length} 轮</b><span class="clip">${h(prior[0].run.text)}</span>`,
     ()=>prior.map(i=>runExchange(i.run,i.items,false)).join(''),false,'pastFold'):'';
   return `<article class="topic" data-thread="${h(run.thread||run.id)}">${past}${runExchange(run,items,true)}</article>`;
 }).join('');
}


function setDispatchMode(mode,leader='',follow=''){
 const from=ui.target;
 conversation.mode=mode;conversation.follow=follow;
 if(leader)conversation.leader=leader;
 selectMember();
 if(from!=='flow'&&from===leader&&drafts.get(from)&&!$('prompt').value){
  $('prompt').value=drafts.get(from);drafts.delete(from);
 }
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
 let choices,intent;
 confirmDo('交给 '+owner.name+' 自动派工？',`<p class="confirmGoal">${h($('prompt').value.trim().slice(0,420))}</p>
  ${follow?`<p class="fine">将把上次目标与交付摘录一并交给负责人。<br>${h(follow.text.slice(0,140))}</p>`:''}
  <div class="intentChoice" role="group" aria-label="交付方式">
   ${[['','自动判断'],['deliver','交付成果'],['edit','修改文件']].map(([key,label])=>
    `<label><input type="radio" name="intent" value="${key}" ${!key?'checked':''}><span>${label}</span></label>`).join('')}
  </div>
  <p class="intentHint" id="dispatchHint" aria-live="polite"></p>
  <div class="autoRoster">${participants.map(b=>`<label class="autoChoice" title="${h(issue(b)||b.duty||provider(b))}">
   <input type="checkbox" data-person="${h(b.id)}" ${!issue(b)?'checked':''} ${b===owner||issue(b)?'disabled':''}>
   ${art(b,false)}<span class="choiceBody"><b class="clip">${h(b.name)} ${b===owner?' · 负责人':''}</b>
   <small class="clip">${h(roles[b.role])} · ${h(provider(b))} · ${h(describe(b))}</small></span>
   <span class="choicePolicy">${issue(b)?'不派工':b.write?'可修改':'只读分工'}</span></label>`).join('')}</div>
  <p class="fine">勾选成员供负责人分派，最多 8 步、10 轮。临时执行不会另建常驻对话。只有实际调用才消耗额度。${onWindows()?'':'原会话与 Antigravity 沿用客户端权限。'}</p>`,
  ()=>{
   if(root!==S.root)return;
   const members=choices.filter(el=>el.checked).map(el=>el.dataset.person);
   dispatch({...scope,leader:owner.id,members,intent,temporary:participants.filter(b=>members.includes(b.id)&&temporary(b)).map(b=>b.id),
             follow:follow?.id||''});
  },'开始派工');
 choices=[...$('modalContent').querySelectorAll('[data-person]')];
 const checkScope=()=>{
  intent=$('modalContent').querySelector('input[name="intent"]:checked').value;
  const selected=choices.filter(el=>el.checked).map(el=>find(el.dataset.person));
  const workers=selected.filter(b=>b?.role==='worker'),writers=workers.filter(b=>b.write&&b.provider!=='peer');
  const need=intent==='edit'&&!writers.length?'请勾选一名允许修改文件的 Worker。可在成员设置中调整权限。':
    intent==='deliver'&&!workers.length?'请勾选一名 Worker 来制作成果。':
    supervised()&&!selected.some(b=>['worker','review'].includes(b?.role))?'请选一名 Worker 或 Reviewer。只需问答时可直接选主管。':'';
  const hint=intent==='edit'?'由可写 Worker 实际修改并验证项目文件，负责人汇总。':
   intent==='deliver'?'Worker 必须交付可用的报告、补丁或其他成果，本轮要求只读。':
   (supervised()?'主管拆解与验收，组员交付实际成果。':'咨询可直接答复，需要交付时由 Worker 制作。')+(!writers.length?'当前未选可写 Worker。':'');
  $('dispatchHint').textContent=need||hint;
  $('dispatchHint').classList.toggle('warning',!!need);
  $('overlay').querySelector('[data-act="confirmed"]').disabled=!!need;
  for(const el of choices){
    const b=find(el.dataset.person);
    if(b&&!issue(b))el.closest('label').querySelector('.choicePolicy').textContent=
      b.write&&intent!=='deliver'?'可修改':'只读分工';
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
function stepOutline(run,answers,open){
 const lead=run.participants[run.leader];
 const plan=`<div class="line"><strong>${h(lead.name)} · 负责人</strong>${roleTag(lead)}</div>
   <p class="fine">${h(run.plan||(run.status==='running'?'正在拆解任务':'尚未派工'))}</p>`;
 return plan+(run.steps||[]).map((s,i)=>{
  const who=run.participants[s.member];
  const deps=s.after.map(k=>run.steps.findIndex(d=>d.id===k)+1);
  const text=answers.filter(m=>m.from===s.member&&m.step===s.id).map(m=>m.text).join('\n');
  return `<details data-key="${h('step-'+s.id)}" ${open.has('step-'+s.id)?'open':''}>
   <summary><span class="runStep"><b class="clip">${i+1}. ${h(who.name)}</b>${roleTag(who)}<span class="spacer"></span>
   <small>${duration(s)}</small>${status(s)}</span></summary>
   <p class="fine">${h(aliases[who.provider])}${run.temporary?.includes(s.member)?' · 临时会话':''}${deps.length?' · 依赖步骤 '+deps.join('、'):''}</p>
   <pre class="assignment">${h(s.task)}</pre>
   ${stepProof(run,s)}
   ${messageMarkdown(text||s.note||(s.status==='running'?find(s.member)?.summary||'正在处理':states[s.status]))}</details>`;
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
 const active=liveRun(r),name=taskTitle(r);
 const hint=sel?'返回主对话':active?'定位当前任务':'查看任务开头';
 dom('taskContext',btn('jumpThread',dot(r.blocker?'waiting':r.status)+
   `<span class="clip">${h(name)}</span>`,r.id,'taskName',hint+' · '+name)+
   (sel?btn('jumpThread',ico('back',13)+'主对话',r.id,'textBtn'):
    btn('jumpResult',active?'进度':r.blocker?'受阻':r.status==='done'?'结果':'状态',r.id,'textBtn'))+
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
