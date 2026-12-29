// A running Debian desktop can coexist with a signed-out Claude Code account.
const room=structuredClone(S),[boss,worker,review]=room.bees;
const check=(ok,msg)=>{if(!ok)throw Error(msg)};
const issue='Cage 内的 Claude Code 未登录。请在 Cage 登录默认的 Code 账号，工作台会自动重新检测。';
room.cageDesktop='awake';
room.preferences.supervisorOnly=true;
room.preferences.dispatchDefaults={mode:'auto',teamwork:'shared',intent:'deliver'};
room.providers.cage={available:false,detail:issue,authIssue:issue,bridge:'loaded',actions:[],sessions:[],
 limits:[{name:'旧账号',percent:10,reset:0}]};
review.autoIssue=issue;
const p={...review,role:'worker',name:'Claude2',id:'fixture-two'};
room.bees.push(p);
receive(structuredClone(room));
check(desktopState().title==='已唤醒'&&awakeLabel(find(p.id))==='未登录','Code login confused with Desktop presence');
check(quota('cage').includes(issue)&&!quota('cage').includes('旧账号'),'old quota shown after logout');
check(quota('cage').includes('一键检查并修复')&&quota('cage').includes('data-id="cage"'),'missing recovery next to account status');
check(quotaInstrument('cage').includes('未登录')&&!quotaInstrument('cage').includes('90%'),'meter hides login state');
const legacy='Claude 未返回有效完成结果，请核对模型、会话、工作区及账号状态。';
const broken={id:'old-run',text:'分析任务',mode:'auto',leader:boss.id,status:'error',stage:'work',
 participants:Object.fromEntries(room.bees.map(b=>[b.id,{name:b.name,provider:b.provider,role:b.role}])),
 steps:[{id:'t1',member:worker.id,status:'done',note:'done'},
    {id:'t2',member:review.id,status:'error',note:legacy},{id:'t3',member:p.id,status:'error',note:legacy}],
 summary:'部分步骤未完成，已保留现有成果。未自动重发。\nClaude1 · t2 · '+legacy+'\nClaude2 · t3 · '+legacy};
const saved=JSON.stringify(broken),wrap=document.createElement('div');
wrap.innerHTML=runExchange(broken,[],true);
const problem=wrap.querySelector('.taskProblem');
check(problem?.textContent.includes('t2、t3')&&problem.textContent.includes('已完成 1 步')&&
  problem.textContent.includes('当前')&&problem.textContent.includes(issue)&&
  problem.querySelector('[data-act="links"]')&&problem.querySelector('[data-act="repairLinks"]')&&!wrap.textContent.includes(legacy),'legacy failures repeated or login conflated');
check(saved===JSON.stringify(broken),'historical run mutated by UI');
connections();
check($('modalContent').textContent.includes('Claude Desktop 已唤醒')&&$('modalContent').textContent.includes(issue),'connection sheet missing issue');
dismiss();selectMember();
const input=$('prompt');input.value='模拟从可用组员分工';input.dispatchEvent(new Event('input'));
$('send').click();
const entry=b=>document.querySelector('#overlay [data-person="'+b.id+'"]');
check(entry(review).disabled&&!entry(review).checked&&entry(p).disabled&&!entry(p).checked,'signed-out candidates checked');
check(entry(worker).checked&&!entry(worker).disabled,'healthy worker excluded');
check(document.querySelector('input[name="teamwork"]:checked')?.value==='balanced'&&$('modalContent').textContent.includes('本轮按需分工'),'shared policy change not explained');
dismiss();
selectMember(review.id); // supervisor-only policy still applies
room.preferences.supervisorOnly=false;
receive(structuredClone(room));selectMember(review.id);input.value='只给 Claude';input.dispatchEvent(new Event('input'));
check($('send').disabled&&$('kbd').textContent.includes('登录'),'blocked direct request can still send');
room.providers.cage={available:true,codeStatus:'ready',desktopAccount:'ready',detail:'已连接',actions:[],sessions:[],limits:[]};
room.cageDesktop='asleep';
review.autoIssue=p.autoIssue='';
receive(structuredClone(room));
check(!$('send').disabled&&input.value==='只给 Claude','relogin discarded or blocked the draft');
check(quota('cage').includes('Claude Code 已登录')&&quota('cage').includes('Desktop 已登录 · 未唤醒')&&!quota('cage').includes(issue),'Cage quota conflated a sleeping desktop with Code login');
wrap.innerHTML=runExchange(broken,[],true);
check(!wrap.textContent.includes(issue)&&wrap.textContent.includes('t2、t3'),'stale login notice after sign-in');
const msg={id:'question',from:'user',to:boss.id,at:Date.now(),imageCount:2,name:'你',text:'图片已发送'};
check(chatItem(msg).includes('2 张图片')&&!chatItem(msg).includes('data:image/'),'sent attachment indicator');
return {cageReady:true,width:innerWidth};
