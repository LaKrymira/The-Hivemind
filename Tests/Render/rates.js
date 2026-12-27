// Local prices only. The bridge captures all messages, including accidental probes.
const check=(ok,why)=>{if(!ok)throw new Error(why)};
const q=sel=>document.querySelector(sel);
const tap=sel=>{const el=q(sel);check(el&&!el.disabled&&el.getClientRects().length,'missing '+sel);el.click()};
const act=name=>tap('[data-pref-act="'+name+'"]');
const field=(i,k)=>$('prefRate'+i+'-'+k);
const edit=(i,fields)=>{
 for(const [key,value] of Object.entries(fields)){
  const el=field(i,key);
  check(el,'missing '+key);
  el.value=value;
  for(const type of ['input','change'])el.dispatchEvent(new Event(type,{bubbles:true}));
 }
};
const fits=()=>{
 for(const el of document.querySelectorAll('#prefRoot,.prefSegBtn,#modalContent,.modalFoot,.prefRate,.prefRateFields,.prefRow')){
  if(el.getClientRects().length)check(el.scrollWidth<=el.clientWidth+2,'overflow '+(el.id||el.className));
 }
 check($('prefTab-general').offsetHeight<=45,'wrapped preference tabs');
};
const sent=[],bridge=window.webkit.messageHandlers.swarm,orig=bridge.postMessage;
const doc=structuredClone(S);
window.__HIVEMIND_WINDOWS__=innerWidth===1100;
doc.theme=innerWidth>1000?'dark':'light';
delete doc.preferences.rates;
doc.preferences.sources=['codex','local'];
doc.preferences.trimInternal=false;
doc.appUpdate={current:'1.0.0',available:false,status:'idle'};
bridge.postMessage=packet=>sent.push(structuredClone(packet));
try{
 receive(doc);
 openPreferences('rates');
 check($('prefPanel-rates')&&!q('.prefRate')&&!sent.length,'legacy defaults');
 for(const text of ['百万','报告','精确','来源默认','内置参考价','账单','本机']){
  check($('prefPanel-rates').textContent.includes(text),'missing explanation '+text);
 }
 fits();
 act('add-rate');
 check(field(0,'provider').value==='codex'&&field(0,'model').value==='','suggested source');
 check(!!field(0,'provider').querySelector('[value="cage"]')!==onWindows(),'Cage choice on Windows');
 edit(0,{input:'2.50',cached:'',output:'10'});
 act('add-rate');
 const exact={provider:'codex',model:'vendor/Large:7b',currency:'CNY',input:'0.000001',cached:'0',output:'1000000.000000'};
 edit(1,{...exact,model:''});
 fits();
 act('save');
 check(!sent.length&&field(1,'msg').textContent.includes('同一')&&document.activeElement===field(1,'model'),'duplicate provider default');
 for(const bad of ['sk-not-a-real-key','name/ghp_test','Bearer token','API_KEY:dummy']){
  edit(1,{model:bad});
  check(!field(1,'model').value.includes(bad),'secret retained in DOM');
  act('save');
  check(!sent.length&&field(1,'msg').textContent.includes('密钥'),'secret accepted');
 }
 edit(1,{model:'asia.qwen-model:v1',cached:'sk-example'});
 check(field(1,'model').value==='asia.qwen-model:v1'&&!field(1,'cached').value,'credential and region ID distinction');
 tap('#prefTab-general');
 act('save');
 check(!sent.length&&document.activeElement===field(1,'cached'),'secret rejected in optional amount');
 edit(1,exact);
 for(const [key,value] of [['model','*'],['input','-1'],['input','1e3'],['cached','0.0000001'],['output','1000000.000001'],['output','']]){
  edit(1,{[key]:value});
  tap('#prefTab-general');
  act('save');
  check(!sent.length&&field(1,key)===document.activeElement&&field(1,key).getAttribute('aria-invalid')==='true','invalid '+key);
  edit(1,{[key]:exact[key]});
 }
 tap('#prefTab-general');
 check(!S.preferences.rates,'draft leaked');
 act('save');
 const save=sent.shift();
 check(!sent.length&&save.action==='savePreferences'&&!save.preferences.trimInternal,'only a settings save');
 check(!JSON.stringify(save).includes('sk-'),'sensitive value in payload');
 const [fallback,model]=save.preferences.rates;
 check(fallback.input==='2.50'&&fallback.cached===''&&fallback.currency==='USD','preserve decimal strings');
 check(Object.entries(exact).every(([key,value])=>model[key]===value),'exact ID and prices');
 preferencesResult({operation:'save',ok:false,detail:'写入失败'});
 tap('#prefTab-rates');
 check(field(1,'model').value===exact.model&&!S.preferences.rates,'retry preserved draft');
 act('save');
 preferencesResult({operation:'save',ok:true,preferences:sent.shift().preferences});
 openPreferences('rates');
 edit(0,{input:'1'});
 act('remove-rate');
 check(field(0,'model').value===exact.model&&S.preferences.rates[0].input==='2.50','isolated removal');
 dismiss();
 openPreferences('rates');
 check(field(0,'input').value==='2.50','cancel preserved prices');
 act('remove-rate');act('remove-rate');act('save');
 check(sent.shift().preferences.rates.length===0,'explicit clear');
 preferencesResult({operation:'save',ok:false,detail:'重试'});
 dismiss();
 S.preferences.rates=Array.from({length:23},(_,i)=>({...exact,model:'model-'+i}));
 openPreferences('rates');
 act('add-rate');
 check(q('[data-pref-act="add-rate"]').disabled&&field(23,'provider')===document.activeElement,'24 price limit');
 act('save');
 check(!sent.length&&field(23,'input')===document.activeElement,'last row validation');
 fits();dismiss();
 S.preferences.rates=[fallback,{...exact,provider:'local',input:'2.5',cached:'0.25',output:'10'}];
 openPreferences('rates');
 fits();
 check(!sent.length,'unexpected request');
 $('toast').hidden=true;
 await Promise.all($('overlay').getAnimations({subtree:true}).map(a=>a.finished));
}finally{bridge.postMessage=orig}
return {width:innerWidth,rates:true};
