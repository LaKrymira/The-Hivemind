// Fake engine packets only. Intercept the native bridge before testing any actions.
const check=(ok,why)=>{if(!ok)throw new Error(why)};
const q=s=>document.querySelector(s),list=s=>[...document.querySelectorAll(s)];
const tap=s=>{const el=q(s);check(el&&!el.disabled&&el.getClientRects().length,'not clickable '+s);el.click()};
const topBar='.balanceInstrument',side='#meters [data-engine="dsh"]',prefs='#prefBalance';
const fit=()=>{
 for(const el of list('#instruments,.quotaGroup,.instrument,.signalTitle,.balanceHeading,.balanceFigure,.balancePanel,.balanceBody,.balanceItem,.balanceParts,.balanceTotal,#modalContent')){
  if(!el.getClientRects().length)continue;
  check(el.scrollWidth<=el.clientWidth+2,'width '+el.className+' '+el.scrollWidth+'/'+el.clientWidth+' '+S.metricsMode);
  if(el.closest('#instruments'))check(el.scrollHeight<=el.clientHeight+2,'height '+el.className+' '+el.scrollHeight+'/'+el.clientHeight);
 }
};
const doc=structuredClone(S),out=[],bridge=window.webkit.messageHandlers.swarm,original=bridge.postMessage;
const items=[{currency:'CNY',total:'50.30',granted:'5.00',toppedUp:'45.30'},
             {currency:'USD',total:'8.123456',granted:'0.00',toppedUp:'8.123456'}];
const fresh=()=>({status:'ready',available:true,sampledAt:Date.now()-3000,expiresAt:Date.now()+60000,items});
const push=(patch={})=>{
 doc.providers.dsh.balance={...fresh(),...patch};
 receive(structuredClone(doc));
};
const explicitRefresh=where=>{
 const count=out.length;
 tap(where+' [data-act="refreshBalance"]');
 const last=out.at(-1);
 check(out.length===count+1&&last.action==='discover'&&last.provider==='dsh'&&last.root===S.root,'unscoped refresh');
};
const details=where=>{
 const body=q(where);
 for(const term of ['CNY','50.30','赠金','5.00','充值','45.30','USD','8.123456','更新时间'])
  check(body.textContent.includes(term),'missing '+term+' '+where);
 check(!body.querySelector('.tinyGauge,.barMeter,script,img')&&!body.textContent.includes('%'),'percentage on money');
};
bridge.postMessage=packet=>out.push(packet);
try{
 doc.theme=innerWidth>=1200?'dark':'light';
 doc.preferences.sources=['codex','gravity','cage','dsh','local'];
 doc.preferences.dsh.enabled=true;
 doc.preferences.credentials.dsh=true;
 doc.providers.dsh={available:true,configured:true};
 doc.providers.local={available:true,configured:true};
 doc.providers.gravity.limits=[
  {name:'Gemini · 每周',percent:5.24},{name:'Gemini · 5 小时',percent:1},
  {name:'Claude / GPT · 每周',percent:67.27},{name:'Claude / GPT · 5 小时',percent:0}];
 doc.providers.cage.limits=[{name:'5 小时',percent:95},{name:'7 天',percent:0.01}];
 doc.providers.codex.limits=[{name:'每周',percent:0.01},{name:'5 小时',percent:0.01}];
 doc.bees.push({...doc.bees[1],id:'offline-dsh',provider:'dsh',name:'Bee2',usage:{total:17}});
 for(const mode of ['open','compact']){
  doc.metricsMode=mode;
  for(const content of ['all','quota','usage']){
   doc.metricsContent=content;push();fit();
   check(!!q(topBar)===(content!=='usage'),'bar filtering');
   if(content!=='usage'){
    const el=q(topBar);
    check(el.title.includes('CNY 50.30')&&el.title.includes('USD 8.123456')&&!el.title.includes('%'),'exact title');
    check(el.querySelectorAll('.balanceFigure').length===2&&!el.querySelector('.tinyGauge'),'currency separation');
   }
  }
 }
 check(totals().sum===17&&tokenShares().length===1&&tokenShares()[0].value===17,'duplicate token share');
 doc.metricsContent='all';
 const sources=doc.preferences.sources;
 for(const first of [['gravity','cage'],['codex','gravity']]){
  doc.preferences.sources=[...first,'dsh'];
  doc.metricsMode='open';push();fit();
  doc.metricsMode='compact';push();fit();
 }
 doc.preferences.sources=sources;push();tap(topBar);details(side);fit();
 check(q(side).getBoundingClientRect().top<$('meters').getBoundingClientRect().bottom,'dsh not revealed');
 check(!out.length,'background request');
 explicitRefresh(side);
 for(const status of ['loading','error']){
  push({status,detail:'测试 <img src=x>',available:false});fit();
  check(q(topBar).textContent.includes('上次')&&q(side).textContent.includes('上次余额'),'old balance shown as current');
  check(!!q(side+' [data-act="refreshBalance"]').disabled===(status==='loading'),'refresh state');
  check(!q(side+' img'),'unsafe error text');
 }
 push({status:'missing'});fit();
 check(!q(side+' .balanceItem')&&q(topBar).textContent.includes('密钥'),'stale credential balance');
 tap(side+' [data-act="preferences"]');
 check($('prefPanel-dsh')&&$('prefPanel-dsh').textContent.includes('api.deepseek.com')&&!q('input[type="password"]'),'credential boundary');
 push({status:'idle',items:[],sampledAt:0,expiresAt:0,available:null});
 check(!q(prefs+' .balanceItem')&&q(prefs).textContent.includes('待查询'),'idle zero');
 const field=$('prefDshModel');
 field.value='manually-edited';field.dispatchEvent(new Event('input',{bubbles:true}));field.focus();
 push();details(prefs);fit();
 check($('prefDshModel')===field&&field.value==='manually-edited'&&document.activeElement===field,'refresh lost a draft');
 explicitRefresh(prefs);
 const beforeExpiry=out.length;
 push({expiresAt:Date.now()+120});
 await new Promise(resolve=>setTimeout(resolve,230));
 for(const where of [topBar,side,prefs])check(q(where).textContent.includes('上次'),'expiry '+where);
 check(out.length===beforeExpiry,'timer requested a balance');
 const debt='-123456789012.123456789012';
 push({available:false,items:[{...items[1],total:debt,toppedUp:debt}]});fit();
 check(q(topBar).title.includes(debt)&&q(side).textContent.includes('余额不足')&&q(prefs).textContent.includes(debt),'debt precision');
 push({items:[{...items[0],total:'50',granted:'5',toppedUp:'45'}]});fit();
 check(q(side+' .balanceTotal b').textContent==='50.00'&&q(prefs+' .balanceParts').textContent.includes('5.00'),'integer precision');
 for(const malformed of [{status:'unrecognized'},{items:[items[0],items[0]]},{items:'USD 10'}]){
  push(malformed);
  check(!q(side+' .balanceItem')&&!q(prefs+' .balanceItem')&&!q(topBar+' .balanceFigure'),'invalid response');
 }
 for(const invalid of [{currency:'EUR'},{total:'1.1e3'},{total:0},{granted:'5" onclick="x'},{toppedUp:'<img>'}]){
  push({items:[{...items[0],...invalid}]});
  check(!q(side+' .balanceItem')&&!q(prefs+' .balanceItem')&&!q(topBar+' .balanceFigure'),'malformed balance');
 }
 push({status:'error',items:[],sampledAt:0,expiresAt:0,available:null});fit();
 check(q(topBar).textContent.includes('失败')&&!q(prefs).textContent.includes('0.00'),'invented zero');
 dismiss();
 const root=doc.root;
 doc.root='';doc.preferences.sources=['dsh'];push();tap(topBar);explicitRefresh(side);
 check(!out.at(-1).root,'requires a project');
 doc.root=root;doc.preferences.sources=['codex','gravity','cage','dsh','local'];
 doc.preferences.compact=true;doc.metricsMode='open';push();fit();
 if(window.__HIVEMIND_WINDOWS__!==true)window.__HIVEMIND_WINDOWS__=true;
 doc.bees=doc.bees.filter(b=>b.provider!=='cage');
 push();fit();check(!q('.quotaInstrument.cage')&&q(topBar),'Windows selection');
 doc.metricsMode='compact';push({status:'loading'});fit();
 doc.metricsMode=innerWidth===780?'compact':'open';push();tap(topBar);
 if(innerWidth>=1200)openPreferences('dsh');
 $('toast').hidden=true;
}finally{bridge.postMessage=original}
await new Promise(resolve=>setTimeout(resolve,225));
return {balance:true,width:innerWidth,precision:true,draft:true,noPolling:true};
