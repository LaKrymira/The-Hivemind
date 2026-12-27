// Offline WKWebView regression. Gate on row removals and report timing separately.
const check=(ok,msg)=>{if(!ok)throw new Error(msg)};
const doc=structuredClone(S),[lead,worker,peer]=doc.bees;
const when=Date.now();
const run={id:'live',leader:lead.id,mode:'auto',stage:'work',message:'goal',
 participants:{[lead.id]:{...lead},[worker.id]:{...worker}},start:when-40000,
 status:'running',text:'复查界面',total:3,done:1,plan:'离线检查',
 steps:[{id:'step',member:worker.id,task:'复核已完成的工作',after:[],status:'running'}]};
doc.runs=[run];doc.busy=doc.swarming=true;doc.approvals=[];doc.transfers=[];
Object.assign(worker,{status:'running',flowId:run.id,phase:'work',step:'step',turn:'test',stream:'进行中'});
Object.assign(peer,{tracking:true,remoteStatus:'idle'});
const history=Array.from({length:150},(_,i)=>({id:'old-'+i,from:lead.id,to:'user',name:lead.name,
 at:when-70000+i*100,text:'## 复核记录 '+i+'\n已检查 **键盘操作**、`Search.tsx` 和转场。\n'+
 '支持 Tab、Shift + Tab 以及 Esc，保留消息、草稿和显示顺序。'.repeat(6)+'\n- 切换工作间\n- 重新打开面板\n- 检查耗时 $t_1$'}));
doc.messages=[...history,{id:'goal',from:'user',to:'flow',name:'你',run:run.id,text:run.text,stage:'goal',at:run.start}];
const apply=()=>window.receive(structuredClone(doc));
const box=$('inbox'),historyRoot=$('chatHistory'),input=$('prompt');
window.setMotionEnvironment({active:true,lowPower:true});
apply();
const tip=()=>$('stream-'+worker.id);
check(tip()?.textContent===worker.stream,'no step stream');
const first=historyRoot.firstElementChild;
check(first.dataset.message===history[0].id,'first');
box.scrollTop=120;
input.value='待确认的草稿';input.focus();input.setSelectionRange(2,4);
const times=[],counts=[],updates=12;
const observe=new MutationObserver(()=>{});
observe.observe(historyRoot,{childList:true});
for(const kind of ['status','stream','append']){
 const start=performance.now();
 for(let i=1;i<=(kind==='append'?9:updates);i++){
  peer.remoteStatus=i%2?'running':'idle';
  if(kind==='stream'){
   worker.stream='进度 '+i+' <b>代码</b>';
   window.receive({type:'stream',root:doc.root,pieces:[{id:worker.id,turn:worker.turn,text:worker.stream}]});
   doc.paused=i%2===1; run.status=doc.paused?'paused':'running';
  }
  if(kind==='append')doc.messages.push({...history[i],id:'new-'+i,at:when+i});
  apply();
  check(tip()?.textContent===worker.stream&&!tip().querySelector('b'),'live progress');
  const pause=$('pipelineControls').querySelector('[data-act="pause"]');
  check(pause?.textContent.trim()===(doc.paused?'继续':'暂停'),'pause');
  check(board.nodes.get(peer.id).el.classList.contains(i%2?'running':'sleep'),'member activity');
 }
 times.push(Math.round(performance.now()-start));
 counts.push(observe.takeRecords().reduce((n,r)=>n+r.removedNodes.length,0));
}
observe.disconnect();
check(box.scrollTop===120,'scroll');
check(input.value==='待确认的草稿'&&document.activeElement===input&&input.selectionStart===2&&input.selectionEnd===4,'input');

check(counts[0]===0&&counts[1]<=updates&&counts[2]===0,'unrelated history rebuilt '+counts);
check(historyRoot.firstElementChild===first,'old message lost');
const anchor=historyRoot.children[21],focus=anchor.querySelector('[data-act="copyMsg"]');
box.scrollTop+=anchor.getBoundingClientRect().top-box.getBoundingClientRect().top+10;
focus.focus({preventScroll:true});
const y=anchor.getBoundingClientRect().top;
doc.messages.shift();
doc.messages.push({...history[0],id:'latest',at:when+99});
apply();
check(!first.isConnected&&historyRoot.childElementCount===160,'history window did not roll forward');
check(document.activeElement===focus&&Math.abs(anchor.getBoundingClientRect().top-y)<=1,'lost reading position or focus');
const sameTip=tip(),stream=text=>window.receive({type:'stream',root:doc.root,pieces:[{id:worker.id,turn:worker.turn,text}]});
stream('最新片段');
check(sameTip.textContent==='最新片段','stream lost');
apply();
check(tip()===sameTip&&sameTip.textContent===worker.stream,'snapshot did not replace live text in place');
const before=sameTip.firstChild;
stream(worker.stream);
check(sameTip.firstChild===before,'identical stream caused a DOM write');
const parked=box.scrollTop;
taskActions.right(null,'usage');
check(!sameTip.isConnected&&anchor.isConnected,'hidden chat retained the stream or dropped public history');
worker.stream='切换面板时的进度';stream(worker.stream);
taskActions.right(null,'chat');
check(tip()?.textContent===worker.stream&&Math.abs(box.scrollTop-parked)<=1,'chat failed to restore the newest stream or scroll');
check(input.value==='待确认的草稿'&&input.selectionStart===2&&input.selectionEnd===4,'draft lost on panel switch');
const fold=()=>historyRoot.querySelector('.stepFold>.foldTrigger');
fold().focus({preventScroll:true});
doc.paused=true;run.status='paused';apply();
check(document.activeElement===fold(),'keyboard focus lost on pause');
doc.paused=false;run.status='running';apply();
check(document.activeElement===fold(),'keyboard focus lost on resume');
fold().click();check(!tip(),'did not fold');
stream('折叠时的片段');
worker.stream='折叠时的片段';apply();
check(!tip(),'state forced folded step open');
fold().click();
check(tip()?.textContent===worker.stream,'missing latest stream on expand');
doc.messages[0].text='**修正后的消息**';apply();
check(historyRoot.firstElementChild.querySelector('strong')?.textContent==='修正后的消息','same id masked a correction');
doc.root='/offline/other-room';apply();
check(!anchor.isConnected&&!input.value,'history or draft leaked across workspaces');

// The engine keeps more messages than runs. Old work notes, peer prompts and
// mirrored handoffs must never become standalone deliveries as runs age out.
Object.assign(worker,{status:'done',flowId:'',stream:''});
doc.runs=[];doc.busy=doc.swarming=false;
const message=(id,from,to,text,meta={})=>({id,from,to,text,at:when,
 name:from==='user'?'你':from==='flow'?'流水线':doc.bees.find(b=>b.id===from).name,...meta});
const retired={run:'retired'};
doc.messages=[
 message('old-goal','user','flow','最初的用户目标',{...retired,stage:'goal'}),
 message('assign','flow',worker.id,'内部派工',retired),
 message('work',worker.id,'flow','内部进度',{...retired,stage:'work'}),
 message('legacy-work',worker.id,'user','旧步骤',{...retired,stage:'work'}),
 message('internal',worker.id,'user','自动交接',{...retired,internal:true}),
 message('mirror',worker.id,'flow','用户收到的交付',retired),
 message('old-final','flow','user','用户收到的交付',{...retired,stage:'final'}),
 message('loose',peer.id,'flow','无任务号的交接'),
 message('question','user',lead.id,'请继续核对'),
 message('answer',lead.id,'user','已核对',{replyTo:'question'}),
 message('returned',worker.id,lead.id,'过往回执',{topic:'question',delivery:'已回传'})
];
const rows=sel=>[...historyRoot.querySelectorAll(sel)];
const directIds=()=>rows(':scope>.chatItem').map(el=>el.dataset.message).join();
const original=JSON.stringify(doc.messages);
apply();
check(directIds()==='old-goal,old-final,question,answer','orphaned task leaked into the conversation');
check(rows('.sideChat').length===3&&!rows('.sideChat .chatItem').length,'unrelated discussions merged or opened');
historyRoot.querySelector('.sideChat>.foldTrigger').click();
check(rows('.sideChat .chatItem').length===4&&rows('[data-message="work"]').length===1,'historical handoff inaccessible');
check(!rows('[data-message="mirror"]').length&&rows('[data-message="old-final"]').length===1,'mirrored delivery duplicated');
check(JSON.stringify(S.messages)===original,'presentation edited stored messages');
selectMember(worker.id);
check(!directIds()&&!rows('.sideChat .chatItem').length,'member filter exposed private history');
selectMember();

// Pending returns remain reachable even when the task is archived. The
// approval card owns the request once it arrives, without an extra bubble.
const archived={...run,id:'archive',message:'goal-2',status:'done',done:3,end:when,compacted:true,
 text:'交付目标',summary:'截断的摘要',steps:[]};
doc.runs=[archived];
const archivedRef={run:archived.id};
lead.replies=1;
const pending=message('mail',worker.id,lead.id,'需要回传的答复',{...archivedRef,pending:true});
const request=message('request',lead.id,peer.id,'核对转发内容',{...archivedRef,delivery:'等待确认'});
doc.messages=[
 message('goal-2','user','flow',archived.text,{...archivedRef,stage:'goal'}),
 message('extra','user',lead.id,'用户补充',{...archivedRef,delivery:'本轮补充'}),
 message('result',lead.id,'user','完整交付',archivedRef),pending,request
];
apply();
check(rows('[data-message="request"]').length===1,'approval not yet in snapshot became unreachable');
doc.approvals=[{type:'forward',id:'approve',name:lead.name,to:peer.name,text:request.text}];apply();
check(!rows('[data-message="request"]').length&&$('approvals').querySelector('[data-act="allow"]')&&
 $('approvals').textContent.includes(request.text),'missing or duplicated approval');
const resume=historyRoot.querySelector('[data-act="resumeMail"]');
check(resume&&!resume.disabled&&resume.dataset.id===lead.id,'pending reply hidden in compacted task');
resume.click();check(ui.dialog==='confirm','return skipped confirmation');dismiss();
taskActions.right(null,'quota');
check(!resume.isConnected&&!historyRoot.textContent.includes(pending.text),'hidden chat retained a pending receipt');
delete pending.pending;pending.delivery='已回传';lead.replies=0;
request.delivery='已回复';doc.approvals=[];apply();
taskActions.right(null,'chat');
check(!rows('[data-act="resumeMail"],[data-message="mail"],[data-message="request"]').length&&
 $('approvals').hidden,'settled receipts remained on screen');
check(rows('[data-message="goal-2"]').length===1&&rows('[data-message="extra"]').length===1&&
 rows('[data-message="result"]').length===1&&!historyRoot.textContent.includes(archived.summary),'lost user message or duplicated summary');
doc.runs=[];apply();
check(rows('.sideChat').length===1&&!rows('.sideChat.isOpen').length&&
 directIds()==='goal-2,extra,result','expired task reopened finished receipts');
return {receipts:true,history:true,width:innerWidth,statusMs:times[0],progressMs:times[1],appendMs:times[2],removed:counts,anchor:true,fold:true};
