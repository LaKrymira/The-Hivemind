// Synthetic rooms deliberately share the same folder name and member IDs.
// Only explicit sends may leave the browser and this test intercepts those too.
const assert=(ok,why)=>{if(!ok)throw new Error(why)};
const bridge=window.webkit.messageHandlers.swarm,original=bridge.postMessage,out=[];
const doc=structuredClone(S),[boss,worker,other]=doc.bees,box=$('prompt');
const A='/offline/甲/同名',B='/offline/乙/同名',C='D:\\离线\\同名';
const visit=(root,changes={})=>receive(structuredClone({...doc,root,...changes}));
const type=value=>{box.value=value;box.dispatchEvent(new Event('input',{bubbles:true}))};
const done=token=>receive({type:'submitted',token});
const fail=token=>receive({type:'notice',request:'send',token,error:true,text:'模拟失败'});
const submit=()=>{
 const n=out.length;
 $('send').click();
 assert(out.length===n+1&&out.at(-1).root===S.root&&out.at(-1).target===ui.target&&ui.progress,'wrong send');
 return ui.progress;
};
const restricted={preferences:{...doc.preferences,supervisorOnly:true}};
const temporary={preferences:{...doc.preferences,privateMode:true}};
doc.theme=innerWidth<1000?'dark':'light';
bridge.postMessage=packet=>out.push(packet);
try{
 visit(A);setDispatchMode('auto',worker.id);
 type('主对话目标');$('send').click();
 assert(ui.dialog==='confirm','missing confirmation');
 dismiss();
 assert(box.value==='主对话目标'&&!out.length,'cancel lost goal or posted it');
 selectMember(other.id);type('单独草稿\n第二行');box.setSelectionRange(1,4,'backward');
 visit(B);assert(!box.value&&ui.target==='flow'&&!out.length,'leaked direct draft');
 selectMember(other.id);assert(!box.value,'same ID in another folder');
 type('乙的草稿');visit(A);
 assert(ui.target===other.id&&ui.selected===other.id&&box.value==='单独草稿\n第二行','wrong returning chat');
 assert(box.selectionStart===1&&box.selectionEnd===4&&box.selectionDirection==='backward','selection');
 assert(!$('toast').hidden&&$('toast').textContent.includes('恢复')&&!$('toast').textContent.includes('单独草稿'),'recovery notice');
 assert($('toast').scrollWidth<=$('toast').clientWidth+1,'notice overflow');
 taskActions.draft(null,'入门示例');
 assert(box.value==='单独草稿\n第二行','starter replaced a draft');
 selectMember();assert(box.value==='主对话目标'&&currentLead().id===worker.id,'wrong returning lead');
 visit(B);assert(box.value==='乙的草稿'&&ui.target===other.id,'lost other room');
 type('');visit(A);assert(box.value==='主对话目标','main goal');
 visit(B);selectMember(other.id);assert(!box.value,'resurrected cleared draft');

 // A follow-up or retry must never promote a private message into a group goal.
 visit(C);selectMember(worker.id);type('只有这个成员可见');
 setDispatchMode('auto',worker.id,'prior');
 assert(!box.value&&drafts.get(worker.id)==='只有这个成员可见','private message copied on follow');
 selectMember(worker.id);setDispatchMode('auto',worker.id);
 assert(!box.value,'private message copied on retry');
 selectMember(worker.id);taskActions.leadDirect(null,worker.id);
 assert(isAuto()&&box.value==='只有这个成员可见'&&!drafts.get(worker.id),'explicit handoff lost');
 type('');selectMember(worker.id);type('等待回执');
 const first=submit();visit(B);selectMember(worker.id);type('等待回执');
 const second=submit();
 assert(first!==second&&$('send').disabled,'ambiguous token or duplicate allowed');
 receive({type:'submitted',root:C,token:second});
 fail('stale');done(first);
 assert(ui.progress===second&&box.value==='等待回执'&&$('send').disabled,'foreign receipt changed the composer');
 type('继续编辑');type('等待回执');done(second);
 assert(!ui.progress&&box.value==='等待回执','matching text lost a newer edit');
 visit(C);selectMember(worker.id);assert(!box.value,'restored successfully sent message');
 type('交付失败保留');const failed=submit();
 visit(B);const later=submit();fail(failed);
 assert(ui.progress===later&&$('toast').textContent!=='模拟失败','late error surfaced in another room');
 visit(C);
 assert(ui.target===worker.id&&!ui.progress&&box.value==='交付失败保留','failure erased draft');
 const retry=submit();
 visit(B);assert(ui.progress===later&&$('send').disabled,'return allowed duplicate');
 done(later);assert(!box.value&&!ui.progress,'matched delivery not cleared');
 visit(C);assert(ui.progress===retry&&$('send').disabled,'lost pending ticket');
 $('send').click();assert(out.length===5,'resubmitted while waiting');
 selectMember(boss.id);type('另一位收件人');
 done(retry);assert(box.value==='另一位收件人'&&!ui.progress,'wrong local draft cleared');
 selectMember(worker.id);assert(!box.value,'restored a sent direct message');

 type('私人问题');visit(C,restricted);
 assert(ui.target==='flow'&&!box.value,'restricted direct draft became the supervisor goal');
 const failedMessage={id:'failed',from:'user',name:'你',to:worker.id,text:'旧的私人问题',delivery:'异常',at:1};
 visit(C,{...restricted,messages:[failedMessage]});
 restoreFailed(failedMessage.id);assert(!box.value,'restored failed message to supervisor');
 visit(C);selectMember(worker.id);assert(box.value==='私人问题','temporarily restricted draft lost');
 visit(C,temporary);assert(!box.value,'mixed collaboration scopes');
 type('仅限临时协作');visit(C);
 assert(box.value==='私人问题','private material left temporary mode');
 visit(C,temporary);assert(box.value==='仅限临时协作','private material lost');
 visit(C,{bees:doc.bees.filter(b=>b.id!==worker.id)});
 assert(ui.target==='flow'&&!box.value,'removed person draft exposed');
 visit(C);selectMember(worker.id);assert(!box.value,'removed ID inherited draft');
 const bound=session=>({bees:doc.bees.map(b=>b===worker?{...b,attached:true,session}:b)});
 visit(C,bound('first'));type('已绑定会话内容');$('send').click();
 assert(ui.dialog==='confirm','missing original-session confirmation');
 visit(C,bound('second'));taskActions.confirmed();
 assert(!box.value&&out.length===5&&!ui.progress,'sent to changed binding');
 visit(A,restricted);assert(!box.value,'restored worker-led goal to supervisor');
 visit(A);setDispatchMode('auto',worker.id);
 assert(box.value==='主对话目标','worker-led goal unavailable after re-enable');
 visit(A,{bees:doc.bees.filter(b=>b.id!==worker.id)});
 assert(!box.value,'removed lead goal transferred');

 // Checking the old confirmation after a scope change cannot send to new peers.
 visit('/offline/flow');setDispatchMode('full');type('整条流水线');$('send').click();
 visit('/offline/flow',{bees:doc.bees.map(b=>b===other?{...b,enabled:false}:b)});
 taskActions.confirmed();assert(out.length===5&&box.value==='整条流水线','stale team confirmation');
 visit('/offline/elsewhere');visit('/offline/flow');
 assert(!isAuto()&&ui.target==='flow'&&box.value==='整条流水线','pipeline mode lost');
 $('send').click();visit('/offline/elsewhere');taskActions.confirmed();
 assert(!box.value&&!ui.dialog&&out.length===5,'stale cross-room confirmation');
 selectMember(worker.id);type('模拟通信失败');
 const working=bridge.postMessage;
 bridge.postMessage=()=>{throw new Error('offline')};
 $('send').click();bridge.postMessage=working;
 assert(box.value==='模拟通信失败'&&!ui.progress&&!$('send').disabled,'bridge error lost draft');
 visit('/offline/elsewhere',{files:[{path:'任务.md',kind:'文本'}]});
 const withPath=submit();box.setSelectionRange(0,0);taskActions.filePath(null,'任务.md');done(withPath);
 assert(box.value==='“任务.md” 模拟通信失败','late receipt erased path edit');

 // Maximal UTF-16 text, exact root keys and a finite least-recently-used window.
 const long='甲😀'.repeat(4000);
 visit('/offline/long');type(long);visit('/offline/other');visit('/offline/long');
 assert(box.value===long&&box.value.length===box.maxLength,'truncated long input');
 const room=i=>'/offline/cache/'+i;
 for(let i=0;i<24;i++){visit(room(i));type('草稿 '+i)}
 visit(room(0));assert(box.value==='草稿 0','too early eviction');
 visit(room(24));type('最新草稿');
 visit(room(1));assert(!box.value,'oldest item still present');
 visit(room(0));assert(box.value==='草稿 0','recently used item evicted');
 visit(room(24));assert(box.value==='最新草稿','latest item missing');
 assert(out.length===6&&out.every(m=>m.action==='send'&&m.target===worker.id),'draft or extra request reached the host');
}finally{bridge.postMessage=original}
return {width:innerWidth,restoration:true,privacy:true,lateReplies:true,limit:24};
