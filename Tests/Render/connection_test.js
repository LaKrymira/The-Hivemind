// Exercise the actual composer button and native message boundary without opening any client.
const check=(ok,label)=>{if(!ok)throw new Error(label)};
const q=selector=>document.querySelector(selector),click=selector=>{
 const node=q(selector);check(node&&!node.disabled&&node.getClientRects().length,'inaccessible '+selector);
 node.click();
};
const sent=[],bridge=window.webkit.messageHandlers.swarm,original=bridge.postMessage;
const room=structuredClone(S),prompt=$('prompt'),draft='保留这份原稿';
const detail=()=>$('modalContent').querySelector('[role="tabpanel"]').textContent;
const tab=p=>'#modalContent [data-source-test="'+p+'"]',retry='.modalFoot [data-act="testLinks"]';
const repair='.modalFoot [data-act="repairLinks"]';
const request=()=>{
 const msg=sent.shift();
 check(msg?.action==='testConnections'&&msg.root===S.root&&msg.token&&
   Object.keys(msg).sort().join()==='action,root,token'&&!sent.length,'test leaked draft or launched task');
 return msg;
};
const result=(msg,reports,done=false)=>receive({type:'connectionResult',root:msg.root,at:Date.now(),token:msg.token,reports,done});
const cage={provider:'cage',status:'fail',detail:'Desktop 可用，Claude Code 尚未登录。',
 checks:[{label:'Claude Desktop',status:'ok',detail:'已唤醒 · 桌面账号已登录'},
         {label:'Claude Code',status:'fail',detail:'尚未登录'},
         {label:'工作间',status:'ok',detail:'已共享给 Cage'}],
 members:[{id:'demo',name:'Reviewer1',role:'review',status:'fail',detail:'需要 Claude Code 登录'}],
 steps:['在 Mac 终端执行 cage login，按 Cage 浏览器提示完成 Claude Code 登录。','回到 The Hivemind，点「测试连接」复查。']};
const gravity={provider:'gravity',status:'warn',detail:'有一项需要检查',
 checks:[{label:'桌面通道',status:'ok',detail:'已连接'},{label:'只读 CLI',status:'warn',detail:'模型不可用'}],
 members:[],steps:['选择可用模型。']};
const codex={provider:'codex',status:'ok',detail:'本机服务可用',checks:[],members:[],steps:[]};
bridge.postMessage=p=>sent.push(p);
try{
 room.theme=innerWidth>1200?'dark':'light';
 room.relay=true;room.providers.cage.bridge='loaded';
 room.cageDesktop='awake';
 Object.assign(room.providers.cage,{desktopAccount:'ready',shared:true,mounted:true,
   desktopLink:'off',desktopProject:{state:'ready',project:'两级 路径/子目录'}});
 receive(structuredClone(room));
 prompt.value=draft;prompt.dispatchEvent(new Event('input'));
 click('#testLinks');
 const msg=request();
 check(ui.dialog==='connectionTest'&&q(retry).disabled&&q(repair)?.disabled&&q(tab('cage')).textContent.includes('检查中'),'missing pending state');
 receive({type:'connectionResult',root:msg.root,token:msg.token,repair:true,reports:[cage],done:true});
 check(q(retry).disabled&&q(repair).disabled,'repair response ended a read-only check');
 result(msg,[codex]);check(q(tab('codex')).textContent.includes('通过')&&q(retry).disabled,'incremental report');
 result({...msg,root:'/not-this-room'},[cage],true);
 check(q(retry).disabled&&!detail().includes('cage login'),'wrong root accepted');
 result(msg,[codex,gravity,cage],true);
 check(!q(retry).disabled&&!q(repair).disabled&&detail().includes('Claude Code')&&detail().includes('桌面账号已登录')&&
       detail().includes('cage login')&&detail().includes('Reviewer1'),'actionable sign-in steps missing');
 click('#modalContent [data-test-command]');
 check(sent.length===1&&sent[0].action==='copy'&&sent.shift().text==='cage login','command was not a literal copy');
 check(q('.testChat')?.textContent.includes('swarm_join')&&!sent.length,'No Desktop conversation setup guide');
 click('.testChat summary');click('.desktopAccess [data-act="copyJoin"]');
 const instruction=sent.shift();
 check(instruction.action==='copy'&&instruction.text.includes('swarm_receive')&&!instruction.text.includes(draft)&&
   !sent.length,'Guide started a job or included the draft');
 check(instruction.text.includes('两级 路径/子目录')&&!instruction.text.includes(room.root),
   'Pairing omitted a parent directory or exposed the host path');
 const approval={type:'join',name:'Bee24',client:'cage',id:'pairing'};
 receive({...structuredClone(room),approvals:[approval]});
 check(!ui.dialog&&!$('approvals').hidden&&q('#approvals [data-act="allow"]')?.getClientRects().length&&
  !sent.length&&prompt.value===draft,'Connection test obscured approval, accepted a peer or lost the draft');
 receive(structuredClone(room));
 click('#testLinks');const livePair=request();
 result(livePair,[codex,gravity,cage],true);
 click(tab('gravity'));
 check(detail().includes('桌面通道')&&detail().includes('只读 CLI')&&detail().includes('选择可用模型'),'wrong dispatch channel');
 q(tab('gravity')).dispatchEvent(new KeyboardEvent('keydown',{key:'Home',bubbles:true,cancelable:true}));
 check(document.activeElement===q(tab('codex'))&&detail().includes('本机服务可用'),'keyboard navigation');
 click(retry);const next=request();
 check(next.token!==msg.token,'retry token reused');
 result(msg,[cage],true);check(q(retry).disabled&&!detail().includes('cage login'),'stale result');
 click(tab('gravity'));
 result(next,[gravity]);result(next,[gravity,codex,cage],true);
 check(detail().includes('只读 CLI'),'fresh receipt stole selected agent');
 result(next,[codex],true);check(detail().includes('只读 CLI'),'duplicate receipt replaced result');
 click(retry);const failed=request();
 receive({type:'notice',request:'testConnections',token:msg.token,error:true,text:'旧提示'});
 check(q(retry).disabled,'stale error ended request');
 receive({type:'notice',request:'testConnections',token:failed.token,error:true,text:'连接检查超时'});
 check(!q(retry).disabled&&!q(repair).disabled&&$('modalContent').textContent.includes('连接检查超时'),
   'failed test did not allow retry or explicit repair');
 click(retry);const closed=request();dismiss();result(closed,[cage],true);
 check(!ui.dialog&&prompt.value===draft&&!sent.length,'closed check changed draft');
 connections();click(retry);const prior=request();
 receive({...structuredClone(room),root:'/simulated/second'});
 result(prior,[cage],true);
 check(!ui.dialog&&!sent.length,'stale panel reopened in a new project');
 // No implicit permissions, unknown operations, or untrusted terminal commands.
 const current=structuredClone(S);
 current.providers.cage.actions=[{id:'share',label:'共享给 Cage',warning:'此目录将持久共享。'}];
 current.providers.gravity.actions=[{id:'unbind',label:'解除绑定'}];
 receive(current);
 click('#testLinks');const setup=request();
 result(setup,[{...cage,actions:current.providers.cage.actions,steps:['不要执行 cage login --reset。']},
    {...gravity,actions:current.providers.gravity.actions},codex],true);
 check(!q('[data-test-command]'),'unknown login option offered as a command');
 click(tab('gravity'));
 check(!q('#testResult [data-act="configure"]'),'destructive operation offered');
 click(tab('cage'));click('#testResult [data-act="configure"]');
 check(ui.dialog==='confirm'&&!sent.length&&$('modalContent').textContent.includes('持久共享'),'configuration skipped confirmation');
 dismiss();
 // A partial final response must not be mistaken for success.
 click('#testLinks');const partial=request();result(partial,[codex],true);
 check(!q(retry).disabled&&detail().includes('未收到'),'missing report counted as successful');
 dismiss();
 // A failed probe may legitimately have no member details. It cannot remove existing people.
 click('#testLinks');const failure=request();
 result(failure,[codex,cage,{...gravity,status:'fail',steps:['在终端运行 agy login --status 核对 CLI 账号。']}],true);
 click(tab('gravity'));
 check(!detail().includes('暂无此来源的参与成员'),'failed check implied members were removed');
 click('#modalContent [data-test-command]');
 check(sent.length===1&&sent[0].action==='copy'&&sent.shift().text==='agy login --status','wrong diagnosis command');
 dismiss();
 // Preserve the selected, expanded panel while other providers finish.
 click('#testLinks');const live=request();
 result(live,[cage]);click('.testMembers summary');
 const section=q('.testMembers');
 result(live,[cage,codex,gravity],true);
 check(section===q('.testMembers')&&section.open,'unrelated report cleared open details');
 dismiss();
 const liveRoom=structuredClone(S);
 liveRoom.preferences.cageDesktopAuto=true;
 Object.assign(liveRoom.providers.cage,{desktopLink:'ready',bridgeVerified:true,
  authIssue:'Claude Code 未登录',available:false,desktopAccount:'ready',shared:true,mounted:true,
  desktopProject:{state:'ready',project:'两级 路径/子目录'}});
 receive(structuredClone(liveRoom));
 connections();
 check(q('.desktopAccess')?.textContent.includes('自动接入已就绪')&&
  q('.desktopAccess')?.textContent.includes('Desktop 已登录'),'Connected Desktop was marked as logged out');
 click('.desktopAccess [data-act="copyJoin"]');const readyNote=sent.shift();
 check(readyNote.action==='copy'&&readyNote.text.includes('swarm_roster')&&readyNote.text.includes('swarm_receive')&&
  readyNote.text.includes('两级 路径/子目录')&&!readyNote.text.includes('swarm_join')&&
  !readyNote.text.includes(S.root)&&!readyNote.text.includes(draft)&&!sent.length,'Wrong auto connection instruction');
 dismiss();
 click('#testLinks');const start=request();
 result(start,[codex,gravity,{...cage,desktopOnly:true,steps:[],status:'ok'}],true);
 click(tab('cage'));click('.testChat summary');
 const paired=structuredClone(liveRoom);
 paired.providers.cage.desktopLink='paired';
 paired.bees.push({...paired.bees[0],id:'desktop-joined',name:'Bee21',enabled:false,
  client:'cage',provider:'peer',desktopAuto:true,listening:true,role:'worker',parent:''});
 receive(structuredClone(paired));
 check(q('.desktopAccess')?.textContent.includes('接收中')&&!q('.desktopCopy')&&q('.testChat')?.open,
       'A live connection was hidden by the last Desktop test');
 paired.cageDesktop='asleep';
 receive(structuredClone(paired));
 check(q('.desktopAccess')?.textContent.includes('未唤醒')&&!q('.desktopAccess').textContent.includes('接收中')&&
  !q('.desktopCopy')&&!sent.length,'An asleep desktop was shown as receiving or contacted');
 dismiss();
 paired.cageDesktop='awake';paired.bees.at(-1).listening=false;
 paired.preferences.cageDesktopAuto=false;paired.providers.cage.desktopLink='off';
 receive(structuredClone(paired));connections();
 check(!desktopState().paired,'A suspended automatic peer was treated as manual');
 check(!q('.desktopCopy')&&q('.desktopAccess').textContent.includes('撤销配对'),
       'A suspended automatic peer offered a duplicate manual pairing');
 paired.bees.at(-1).desktopAuto=false;
 receive(structuredClone(paired));
 check(desktopState().paired&&q('.desktopCopy')?.textContent.includes('复制接收指令'),
       'An existing manual pairing required a second approval');
 dismiss();
 liveRoom.providers.cage.desktopProject={state:'switch'};
 liveRoom.providers.cage.desktopLink='unavailable';
 liveRoom.providers.cage.actions=[{id:'desktop_project_'+'a'.repeat(64),label:'切换 Cage 项目',warning:'仅已共享项目'}];
 receive(liveRoom);
 connections();
 check(!q('#modalContent [data-act="copyJoin"]'),'Project mismatch offered a stale instruction');
 click('#modalContent [data-act="configure"][data-id^="cage|desktop_project_"]');
 check(ui.dialog==='confirm'&&!sent.length,'Project switch skipped explicit user decision');
 dismiss();
 receive(current);
 const previousWindows=window.__HIVEMIND_WINDOWS__;
 try{
  window.__HIVEMIND_WINDOWS__=true;
  click('#testLinks');const win=request();result(win,[cage,gravity,codex],true);
  check(!q(tab('cage'))&&!q('#testResult [data-act="configure"]'),'Windows offered a desktop action');
  dismiss();
 }finally{window.__HIVEMIND_WINDOWS__=previousWindows}
 click('#testLinks');const final=request();
 result(final,[{...codex,detail:'<img src=x onerror="bad"> private@example.org'},gravity,cage],true);
 click(tab('codex'));
 check(!q('#modalContent img')&&!detail().includes('private@example.org'),'unsafe report');
 click(tab('cage'));
 for(const el of [q('#overlay .modal'),q('.modalFoot'),q('#modalContent'),q('#modalContent [role="tabpanel"]')]){
  check(el.scrollWidth<=el.clientWidth+1,'horizontal overflow');
 }
 check(!sent.length,'passive test sent task');
 await Promise.all(q('#overlay .modal').getAnimations().map(a=>a.finished.catch(()=>{})));
}finally{bridge.postMessage=original}
return {width:innerWidth,connectionTest:true,draft:true,retry:true};
