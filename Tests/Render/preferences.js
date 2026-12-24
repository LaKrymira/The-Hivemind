// Preferences & inference provider modal tests. No external client or network call runs.
const check=(v,msg)=>{if(!v)throw new Error(msg)};
const first=sel=>document.querySelector(sel);
const tap=sel=>{const n=first(sel);check(n&&!n.disabled,'missing or disabled '+sel);n.click()};
const setInput=(sel,val)=>{
 const n=first(sel);
 check(n,'missing input '+sel);
 n.value=val;
 n.dispatchEvent(new Event('input',{bubbles:true}));
 n.dispatchEvent(new Event('change',{bubbles:true}));
};
const toggle=(sel,checked)=>{
 const n=first(sel);
 check(n,'missing toggle '+sel);
 if(Boolean(n.checked)!==Boolean(checked)){
  n.checked=Boolean(checked);
  n.dispatchEvent(new Event('change',{bubbles:true}));
 }
};

check(typeof window.openPreferences==='function','openPreferences missing');
check(typeof window.applyPreferences==='function','applyPreferences missing');
check(typeof window.preferencesResult==='function','preferencesResult missing');

const basePrefs=structuredClone(S.preferences);
check(basePrefs&&basePrefs.privateMode===false&&basePrefs.accent==='honey'&&basePrefs.compact===false,'initial general preferences');
check(basePrefs.local?.enabled===false&&basePrefs.local?.baseURL==='http://127.0.0.1:11434/v1'&&basePrefs.local?.model===''&&basePrefs.local?.context===0,'initial local preferences');
check(basePrefs.dsh?.enabled===false&&basePrefs.dsh?.path===''&&basePrefs.dsh?.model==='','initial dsh preferences');

const doc=structuredClone(S);
doc.root=S.root;
doc.theme=innerWidth>1000?'dark':'light';
const push=()=>window.receive(structuredClone(doc));
push();

const sent=[];
const webkitObj=window.webkit??={};
const handlers=webkitObj.messageHandlers??={};
const bridge=handlers.swarm,origSwarm=bridge.postMessage;
bridge.postMessage=msg=>sent.push(msg);

const safeStorageLen=()=>{try{return window.localStorage?.length??0}catch{return null}};
const lsBefore=safeStorageLen();

try{
 // 1. applyPreferences updates CSS variables & data attributes without mutating S.
 applyPreferences({accent:'mint',compact:true,privateMode:true});
 const rootEl=document.documentElement;
 check(rootEl.dataset.accent==='mint','applyPreferences mint accent');
 check(rootEl.dataset.compact==='true','applyPreferences compact true');
 check(Boolean(rootEl.style.getPropertyValue('--pref-accent').trim()),'applyPreferences sets CSS variable');
 check(S.preferences.accent==='honey','applyPreferences does not mutate S.preferences');

 applyPreferences({accent:'iris',compact:false});
 check(rootEl.dataset.accent==='iris'&&rootEl.dataset.compact==='false','applyPreferences iris & non-compact');
 applyPreferences(basePrefs);
 check(rootEl.dataset.accent==='honey'&&rootEl.dataset.compact==='false','restore honey & default density');

 // 2. Open modal directly on 'local', then verify 3 segmented tabs & CSP cleanliness.
 openPreferences('local');
 check(ui.dialog==='preferences'&&$('dialogTitle')?.textContent==='个性化设置','openPreferences modal title');
 const modalEl=first('#overlay .modal.prefModal');
 check(modalEl,'prefModal class attached');
 check(!modalEl.querySelector('script,style,[onclick],[onchange],[oninput]'),'no inline script/style/handlers');
 check(first('#prefTab-general')&&first('#prefTab-local')&&first('#prefTab-dsh'),'three segmented tabs');
 check(first('#prefTab-local').getAttribute('aria-selected')==='true','initial tab selected');

 // 3. General tab: accent, compact, privateMode & explicit collaboration boundary explanation.
 tap('#prefTab-general');
 check(first('#prefPanel-general'),'general panel active');
 const generalText=first('#prefPanel-general').textContent;
 for(const phrase of ['Codex','Claude Cage','临时会话','不向已绑定窗口投递','不参与','保留工作台历史','不删除原有会话']){
  check(generalText.includes(phrase),'missing privateMode disclosure: '+phrase);
 }
 tap('[data-pref-act="accent"][data-pref-val="mint"]');
 toggle('#prefCompact',true);
 toggle('#prefPrivateMode',true);

 // 4. Local tab: presets, loopback guard, model manual + detected pick, context=0, testPreferences.
 tap('#prefTab-local');
 check(first('#prefPanel-local'),'local panel active');
 toggle('#prefLocalEnabled',true);

 tap('[data-pref-act="local-preset"][data-pref-val="lmstudio"]');
 check(first('#prefLocalBaseURL').value==='http://127.0.0.1:1234/v1','LM Studio preset');
 tap('[data-pref-act="local-preset"][data-pref-val="llamacpp"]');
 check(first('#prefLocalBaseURL').value==='http://127.0.0.1:8080/v1','llama.cpp preset');
 tap('[data-pref-act="local-preset"][data-pref-val="ollama"]');
 check(first('#prefLocalBaseURL').value==='http://127.0.0.1:11434/v1','Ollama preset');

 setInput('#prefLocalBaseURL','https://remote.example.com/v1');
 check(first('[data-pref-act="local-preset"][data-pref-val="custom"]').getAttribute('aria-checked')==='true','custom preset auto-selected');
 tap('[data-pref-act="test-local"]');
 check(sent.length===0,'non-loopback baseURL blocked before post');
 check(first('#prefLocalStatusBox').textContent.includes('环回'),'loopback warning shown');

 setInput('#prefLocalBaseURL','http://localhost:11434/v1');
 setInput('#prefLocalModel','manual-draft-model');
 setInput('#prefLocalContext','32768');
 tap('[data-pref-act="test-local"]');
 check(sent.length===1&&sent[0].action==='testPreferences'&&sent[0].provider==='local','post testPreferences local');
 check(sent[0].settings.baseURL==='http://localhost:11434/v1'&&sent[0].settings.context===32768,'testPreferences local settings payload');

 preferencesResult({
  type:'preferencesResult',
  operation:'test',
  provider:'local',
  ok:true,
  detail:'已发现 2 个本地模型 <img src=x onerror=alert(1)>',
  models:['qwen2.5-coder:14b','llama3.2:latest']
 });
 check(first('#prefLocalModel').value==='manual-draft-model','test result preserves manual input');
 check(!first('#prefLocalStatusBox img'),'safe HTML escaping on test detail');
 check(first('#prefLocalStatusBox').textContent.includes('<img src=x onerror=alert(1)>'),'escaped detail rendered as text');
 setInput('#prefLocalModelSelect','qwen2.5-coder:14b');
 check(first('#prefLocalModel').value==='qwen2.5-coder:14b','select detected model updates input');
 setInput('#prefLocalContext','0');

 // 5. DSH tab: no secret input, path/model fields, testPreferences & boundary disclosures.
 tap('#prefTab-dsh');
 check(first('#prefPanel-dsh'),'dsh panel active');
 check(!modalEl.querySelector('input[type="password"]'),'no API key input in Web UI');
 const dshText=first('#prefPanel-dsh').textContent;
 check(dshText.includes('API Key')&&dshText.includes('dsh')&&dshText.includes('不自动读写项目文件'),'dsh security and scope notice');
 toggle('#prefDshEnabled',true);
 setInput('#prefDshPath','/usr/local/bin/dsh');
 setInput('#prefDshModel','deepseek-reasoner');
 tap('[data-pref-act="test-dsh"]');
 check(sent.length===2&&sent[1].action==='testPreferences'&&sent[1].provider==='dsh','post testPreferences dsh');
 check(sent[1].settings.path==='/usr/local/bin/dsh'&&sent[1].settings.model==='deepseek-reasoner','testPreferences dsh settings');
 preferencesResult({
  type:'preferencesResult',
  operation:'test',
  provider:'dsh',
  ok:false,
  detail:'未找到可用的本机凭据'
 });
 check(first('#prefDshPath').value==='/usr/local/bin/dsh','dsh test failure keeps form input');
 check(first('#prefDshStatusBox').textContent.includes('未找到可用的本机凭据'),'dsh test failure detail');

 // 6. Background state packet while modal is open must NOT overwrite edited form or switch tabs.
 push();
 check(ui.dialog==='preferences'&&first('#prefPanel-dsh'),'state refresh keeps open modal and active tab');
 check(first('#prefDshPath').value==='/usr/local/bin/dsh'&&first('#prefDshModel').value==='deepseek-reasoner','state refresh preserves dsh edits');
 tap('#prefTab-general');
 check(first('[data-pref-act="accent"][data-pref-val="mint"]').getAttribute('aria-checked')==='true','general accent edit preserved across tabs and state refresh');
 check(first('#prefCompact').checked&&first('#prefPrivateMode').checked,'general toggles preserved');
 tap('#prefTab-local');
 check(first('#prefLocalBaseURL').value==='http://localhost:11434/v1'&&first('#prefLocalModel').value==='qwen2.5-coder:14b'&&first('#prefLocalContext').value==='0','local edits preserved');

 // 7. Check horizontal layout bounds for all tabs before saving.
 for(const tab of ['general','local','dsh']){
  tap('#prefTab-'+tab);
  check(modalEl.scrollWidth<=modalEl.clientWidth+1,'modal horizontal overflow in tab '+tab);
  check($('modalContent').scrollWidth<=$('modalContent').clientWidth+1,'modalContent overflow in tab '+tab);
 }

 // 8. Save flow: failure keeps modal & edits, success applies & dismisses.
 tap('[data-pref-act="save"]');
 check(sent.length===3&&sent[2].action==='savePreferences','post savePreferences');
 const savedReq=sent[2].preferences;
 check(savedReq.accent==='mint'&&savedReq.compact===true&&savedReq.privateMode===true,'saved general fields');
 check(savedReq.local.enabled===true&&savedReq.local.baseURL==='http://localhost:11434/v1'&&savedReq.local.model==='qwen2.5-coder:14b'&&savedReq.local.context===0,'saved local fields');
 check(savedReq.dsh.enabled===true&&savedReq.dsh.path==='/usr/local/bin/dsh'&&savedReq.dsh.model==='deepseek-reasoner','saved dsh fields');

 preferencesResult({type:'preferencesResult',operation:'save',provider:'',ok:false,detail:'配置目录不可写'});
 check(ui.dialog==='preferences','failed save keeps modal open');
 check(first('#prefSaveFeedback').textContent.includes('配置目录不可写'),'failed save shows feedback');
 check(first('#prefDshModel').value==='deepseek-reasoner','failed save preserves current tab edits');
 tap('#prefTab-local');
 check(first('#prefLocalModel').value==='qwen2.5-coder:14b','failed save preserves other tab edits');

 preferencesResult({type:'preferencesResult',operation:'save',provider:'',ok:true,detail:'已保存到本机',preferences:savedReq});
 check(ui.dialog==='','successful save dismisses modal');
 check(document.documentElement.dataset.accent==='mint'&&document.documentElement.dataset.compact==='true','successful save applies preferences');
 check(S.preferences.accent==='mint'&&S.preferences.dsh.path==='/usr/local/bin/dsh','S.preferences updated on save');
 check(safeStorageLen()===lsBefore,'localStorage untouched');
 openPreferences();
 check($('prefSources').textContent==='选择接入的 Agent','switch clean');
 toggle('#prefCompact',false);
 check($('prefSources').textContent==='保存并选择 Agent','switch dirty');
 tap('#prefSources');
 check(sent.at(-1).action==='savePreferences'&&!sent.at(-1).preferences.compact,'save before switching');
 preferencesResult({type:'preferencesResult',operation:'save',ok:false,detail:'未保存'});
 check(ui.dialog==='preferences'&&!$('prefCompact').checked&&!$('prefSources').disabled,'draft preserved');
 tap('#prefSources');
 preferencesResult({type:'preferencesResult',operation:'save',ok:true,preferences:sent.at(-1).preferences});
 check(ui.dialog==='sources','switch after save');
 dismiss();
}finally{
 if(ui.dialog==='preferences')dismiss();
 bridge.postMessage=origSwarm;
 S.preferences=basePrefs;
 applyPreferences(basePrefs);
}

S.preferences.supervisorOnly=true;openPreferences('local');$('toast').hidden=true;
await new Promise(resolve=>setTimeout(resolve,220));
return {width:innerWidth,height:innerHeight,preferences:true,tabs:['general','local','dsh'],loopbackGuard:true,statePreserved:true};
