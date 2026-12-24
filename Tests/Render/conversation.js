// Offline, synthetic goals. Nothing reaches an installed agent or workspace.
const expect=(ok,label)=>{if(!ok)throw new Error(label)};
const q=sel=>document.querySelector(sel),all=sel=>[...document.querySelectorAll(sel)];
const click=sel=>{const n=q(sel);expect(n&&n.getClientRects().length&&!n.disabled,'Missing '+sel);n.click()};
const input=text=>{$('prompt').value=text;$('prompt').dispatchEvent(new Event('input',{bubbles:true}))};
const fits=sel=>all(sel).forEach(n=>expect(n.scrollWidth<=n.clientWidth+1,'overflow '+sel+' '+n.scrollWidth+' / '+n.clientWidth));
const s=structuredClone(S),[lead,w,r,l]=s.bees;
expect(isAuto()&&$('rightHead').textContent.includes('主对话'),'must open in main room');
click('#recipient [data-act="leaders"]');click('[data-act="lead"][data-id="'+w.id+'"]');
expect(currentLead().id===w.id&&isAuto(),'choose worker lead');
input('只读核对现有结果');
click('#send');
expect(ui.dialog==='confirm'&&$('dialogTitle').textContent.includes(w.name),'leader confirmation');
expect(q('[data-person="'+w.id+'"]').disabled&&!q('[data-person="'+lead.id+'"]'),'leader scope');
expect(all('.autoRoster input').length===3,'eligible members');
click('#overlay [data-act="dismiss"]');
click('#recipient [data-act="targets"]');click('#popover [data-id="full"]');
expect(!isAuto()&&$('prompt').value==='只读核对现有结果','full mode and preserve draft');
click('#recipient [data-act="targets"]');click('#popover [data-id="auto"]');
click('#recipient [data-act="leaders"]');click('[data-act="lead"][data-id="'+lead.id+'"]');
input('');selectMember(w.id);input('让它分工');
click('#recipient [data-act="leadDirect"]');
expect(currentLead().id===w.id&&isAuto()&&$('prompt').value==='让它分工','handoff the draft');
input('');setDispatchMode('auto',lead.id);
const now=new Date().setHours(10,26,16,0),goal='给搜索框加上键盘导航，改完请检查可访问性。';
const cards={
 [lead.id]:{...lead,status:'done'},[w.id]:{...w,status:'done'},[r.id]:{...r,status:'done'}
};
const step=(member,id,task,after=[])=>({id,member:member.id,task,after,status:'done',start:now-40000,end:now-13000});
const job={id:'job',message:'m1',mode:'auto',thread:'job',stage:'wrap',leader:lead.id,participants:cards,
 start:now-56000,end:now,status:'done',total:4,done:4,changes:['src/Search.tsx'],temporary:[w.id,r.id],text:goal,
 plan:'先补齐键盘操作，再请 Reviewer1 独立复核。',steps:[step(w,'a','实现方向键导航和回车选择'),step(r,'b','复核焦点与空列表行为',['a'])],
 summary:'已支持方向键选择、回车确认与 Esc 关闭。焦点和空列表行为已复核，6 项测试全部通过。'};
const user={id:'user',name:'你'};
const msg=(id,who,to,text,stage,step='')=>({id,from:who.id,name:who.name,to,text,stage,step,at:now-1000,run:job.id});
s.runs=[job];
s.messages=[
 msg('m1',user,'flow',goal,'goal'),msg('m2',w,'flow','已更新 src/Search.tsx，6 项键盘操作测试通过。','work','a'),
 msg('m3',r,'flow','复核完成。按 Esc 后焦点留在输入框，空列表不触发选择。','work','b'),
 msg('m4',lead,'user',job.summary,'final')];
s.bees.forEach((b,i)=>{if(i<3)b.status='done';if(i===1)b.write=true;const total=[7080,4810,3520,0][i];
 if(total)b.usage={total,model:['gpt-6.3-astra','gpt-6.2-sol','claude-opus-5-6'][i],context:total-733,window:i===2?200000:400000};});
s.providers.gravity.limits=[{name:'Gemini · 每周',percent:22,reset:0},{name:'Gemini · 5 小时',percent:9,reset:0},{name:'Claude / GPT · 每周',percent:48,reset:0},{name:'Claude / GPT · 5 小时',percent:2,reset:0}];
s.providers.cage.limits=[{name:'5 小时',percent:24,reset:0}];s.providers.codex.limits=[{name:'7 天',percent:49,reset:0}];
s.files=[{path:'src/Search.tsx',source:w.id,kind:'工具报告',at:now-43000}];
s.transfers=[
 ['dispatch','user',lead.id,'你',lead.name],['assign',lead.id,w.id,lead.name,w.name],['edit',w.id,'folder',w.name,'共享文件夹','src/Search.tsx'],
 ['handoff',w.id,r.id,w.name,r.name,'src/Search.tsx'],['handoff',r.id,lead.id,r.name,lead.name],['deliver',lead.id,'user',lead.name,'你']
].map(([kind,source,target,sender,receiver,path],i)=>({id:'flight'+i,at:now-50000+10000*i,run:job.id,kind,source,target,sender,receiver,path:path||'',phase:kind==='edit'?'done':'sent'}));
s.events=[{at:now,kind:'done',text:'Supervisor1 已交付',bee:lead.id,id:'end'}];
clearFlights();
window.receive(s);
expect(all('.topic').length===1&&all('.chatItem').length===2&&!q('.stepFold'),'compact at completion');
expect(!$('inbox').textContent.includes('已更新 src/')&&$('inbox').textContent.includes('6 项测试全部通过'),'correct level');
click('.runFold>.foldTrigger');click('.stepFold>.foldTrigger');
expect($('inbox').textContent.includes('已更新 src/'),'read private result');
input('保留主对话草稿');
window.receive({...s,fs:false});
expect($('inbox').textContent.includes('已更新 src/')&&$('prompt').value==='保留主对话草稿','preserve expand state');
for(const name of ['#rightHead','#recipient','#inbox','.foldTrigger','.threadInside'])fits(name);
click('.exchange>.threadNav [data-act="follow"]');
expect(conversation.follow===job.id&&$('prompt').value==='保留主对话草稿'&&!$('followUp').hidden,'preserve follow prompt');
click('#send');
expect($('modalContent').textContent.includes('上次目标')&&q('[data-person="'+r.id+'"]').checked,'show prior context and scope');
click('#overlay [data-act="dismiss"]');
click('#followUp [data-act="endFollow"]');
expect(!conversation.follow&&$('prompt').value==='保留主对话草稿','clear context only');
input('');
const next={...job,id:'next',message:'m5',follow:'job',steps:[],total:1,done:1,text:'怎么验证？',summary:'用方向键移动选择，按下回车。',start:now+10000};
window.receive({...s,runs:[next,job],messages:[...s.messages,{...msg('m5',user,'flow',next.text,'goal'),run:'next'},
 {...msg('m6',lead,'user',next.summary,'final'),run:'next'}]});
expect(all('.topic').length===1&&all('.exchange').length===1&&q('.pastFold'),'one conversation, two turns');
click('.pastFold>.foldTrigger');expect(all('.exchange').length===2,'show prior exchange');
click('#feedTabs [data-id="runs"]');
expect(all('#rows [data-act="run"]').length===1&&$('rows').textContent.includes('2 轮对话'),'do not repeat in history');
click('#rows [data-act="run"]');click('.turnTabs [data-id="job"]');
expect(ui.run===job.id&&all('.runSteps details').length===2&&$('modalContent').textContent.includes('依赖步骤 1'),'inspect individual steps');
click('#overlay [data-act="dismiss"]');
const older=[{id:'a1',from:'user',name:'你',to:lead.id,text:'单聊问题',at:now},
 {id:'a2',from:lead.id,name:lead.name,to:'user',text:'单独回应',at:now,replyTo:'a1'},
 {id:'a3',from:lead.id,name:lead.name,to:w.id,text:'私下询问',at:now,topic:'a1'},
 {id:'a4',from:w.id,name:w.name,to:lead.id,text:'转发回答',at:now,topic:'a1',replyTo:'a3'}];
window.receive({...s,runs:[],messages:older});
expect(all('.sideChat').length===1&&!$('inbox').textContent.includes('私下询问'),'nest directed questions');
click('.sideChat>.foldTrigger');expect($('inbox').textContent.includes('转发回答'),'recover directed answers');
window.receive({...s,runs:[],messages:older.map(({topic,...m})=>m)});
expect(all('.sideChat').length===1,'legacy grouped discussion');
const running=structuredClone(s);running.runs[0].status='running';running.runs[0].stage='work';
running.runs[0].steps[1].status='running';
Object.assign(running.bees[2],{status:'running',step:'b',phase:'work',flowId:job.id,turn:'live',stream:'检查中'});
running.messages=running.messages.slice(0,2);running.busy=running.swarming=true;
resetConversation();window.receive(running);
expect(all('#stream-'+r.id).length===1,'one live stream');
window.receive({type:'stream',root:S.root,pieces:[{id:r.id,turn:'live',text:'<em>进度</em>'}]});
expect($('stream-'+r.id).textContent==='<em>进度</em>'&&!$('stream-'+r.id).querySelector('em'),'stream stays inert');
resetConversation();clearFlights();ui.feed='flow';ui.autoChat=true;window.receive(s);
click('.runFold>.foldTrigger');$('inbox').scrollTop=0;
await new Promise(resolve=>setTimeout(resolve,220));
return {width:innerWidth,fold:true,follow:true,oneHistory:true,memberLead:true,privateChat:true,stream:true};

