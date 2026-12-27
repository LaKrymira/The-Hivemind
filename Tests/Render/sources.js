// First launch and later edits, using only the synthetic snapshot.
const check=(v,m)=>{if(!v)throw new Error(m)};
const list=sel=>[...document.querySelectorAll(sel)];
const q=sel=>document.querySelector(sel);
const tap=sel=>{const n=q(sel);check(n&&!n.disabled&&n.getClientRects().length,sel);n.click()};
const state=structuredClone(S);
const saved=structuredClone(S.preferences);
state.root='';state.preferences={...saved,needsSetup:true,sources:[],supervisorOnly:true};
delete state.sourceHints; // Older hosts send only preferences and provider snapshots.
state.bees=[];state.children=[];state.providers={};state.relay=false;state.theme=innerWidth>1200?'dark':'light';
const messages=[],bridge=window.webkit.messageHandlers.swarm,original=bridge.postMessage;
bridge.postMessage=p=>messages.push(p);
try{
 const push=()=>receive(structuredClone(state));
 const status=id=>q('[data-src-row="'+id+'"] .srcScopeTag').textContent;
 const preview=()=>$('srcPreview').textContent;
 const choose=id=>{
  const pick=$('srcLeader');pick.focus();pick.value=id;
  pick.dispatchEvent(new Event('change',{bubbles:true}));
  check(document.activeElement===$('srcLeader'),'lost controller focus');
 };
 push();
 check(ui.dialog==='sources'&&$('srcRoot')&&$('sourceSave').disabled,'required first-run');
 check(!q('#overlay [data-act="dismiss"]'),'dismiss bypass');
 check(!q('#graph [data-card]'),'phantom team before selection');
 check(list('#srcList input').map(e=>e.dataset.source).join()==='codex,gravity,cage,dsh,local','all engines');
 check(list('#srcList .srcBadge svg').length===5,'missing icon');
 check(status('codex')==='文件工具'&&status('dsh')==='文字推理','missing legacy source labels');
 state.sourceHints={
  codex:{status:'detected',detail:'发现 Codex CLI，选择文件夹后验证登录。'},
  gravity:{status:'missing',detail:'未发现命令 <img src=x>'},
  cage:{status:'unknown',detail:'需验证 Debian 环境。'},
  dsh:{status:'setup',detail:'在个性化设置中检查官方 dsh 命令，填写密钥并测试连接。'},
  local:{status:'setup',detail:'在个性化设置中填写本机服务地址和模型 ID，再测试连接。'}
 };
 push();
 check(status('codex')==='已发现命令'&&status('gravity')==='未发现命令'&&status('cage')==='待验证'&&status('dsh')==='需配置','local capability hints');
 check(!q('#srcList img')&&$('source-desc-gravity').textContent.includes('<img src=x>'),'hint injection');
 state.sourceHints.gravity={status:'detected',detail:'发现 Antigravity 桌面命令，选择文件夹后检查绑定。'};
 check(!list('#srcList input:checked').length&&$('sourceSave').disabled&&!messages.length,'hints preselected sources');
 state.providers={codex:{available:false},gravity:{available:true},dsh:{configured:true,available:false},local:{configured:true,available:true}};
 push();
 check(status('codex')==='待连接'&&status('gravity')==='已连接'&&status('local')==='已配置'&&status('dsh')==='待设置','stale hints override live results');
 check($('source-desc-codex').textContent.includes('重新检查')&&$('source-desc-dsh').textContent.includes('个性化设置'),'missing recovery actions');
 state.providers.local.probe={status:'failed',at:Date.now()};push();
 check(status('local')==='上次检查失败'&&q('[data-src-row=local] .srcScopeTag').dataset.status==='setup'&&
     $('source-desc-local').textContent.includes('测试连接'),'failed test still marked ready');
 state.providers={};push();
 tap('[data-src-row="dsh"]');push();dismiss();
 check(ui.dialog==='sources'&&q('[data-source="dsh"]').checked,'state refresh cleared onboarding');
 tap('[data-src-row="local"]');
 check($('srcCount').textContent==='2'&&messages.length===0,'premature discovery');
 check($('srcLeader').options.length===2&&$('srcLeader').value==='dsh','default controller');
 check(preview().includes('DeepSeek Harness')&&preview().includes('只能处理文字')&&!preview().includes('Bee2'),'text-only preview');
 choose('local');
 check(preview().includes('本地模型')&&!preview().includes('DeepSeek Harness')&&preview().includes('自动加载主控技能'),'controller preview');
 const capture=bridge.postMessage;
 bridge.postMessage=()=>{throw new Error('bridge unavailable')};
 tap('#sourceSave');
 bridge.postMessage=capture;
 check(!$('sourceSave').disabled&&$('srcLeader').value==='local'&&$('srcFeedbackBox').textContent.includes('无法向工作台提交'),'bridge failure recovery');
 tap('#sourceSave');
 check($('sourceSave').disabled&&$('srcLeader').disabled&&list('#srcList input').every(el=>el.disabled),'pending save controls');
 $('srcRoot').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',metaKey:true,bubbles:true,cancelable:true}));
 check(messages.length===1&&messages[0].action==='setSources'&&messages[0].sources.join()==='local,dsh','wrong set');
 check(Object.keys(messages[0]).sort().join()==='action,root,sources','source selection sent extra settings');
 receive({type:'sourcesResult',ok:false,detail:'无权限 <img src=1>'});
 check($('srcLeader').value==='local'&&!$('sourceSave').disabled&&!q('#srcFeedbackBox img')&&q('[data-source="dsh"]').checked,'save error');
 check(document.activeElement===$('sourceSave')&&$('sourceSave').textContent.includes('重试')&&$('srcFeedbackBox').textContent.includes('无权限'),'retry focus and explanation');
 choose('dsh');
 check(!$('srcFeedbackBox').textContent&&!$('srcPreview').hidden&&preview().includes('DeepSeek Harness'),'retry after changing controller');
 tap('[data-src-row="local"]');tap('#sourceSave');
 check(messages.length===2&&messages[1].sources.join()==='dsh','retry submitted wrong sources');
 const updated={...state.preferences,needsSetup:false,sources:['dsh'],dsh:{enabled:true,path:'',model:''}};
 receive({type:'sourcesResult',ok:true,preferences:updated});
 check(ui.dialog==='preferences'&&$('prefDshEnabled').checked,'setup dsh');
 dismiss();openSources();
 check(q('[data-source="dsh"]').checked&&list('#srcList input:checked').length===1,'selected defaults');
 check($('srcRoot').textContent.includes('已有工作间不会重新组队'),'existing workspace scope');
 tap('#overlay [data-act="dismiss"]');check(!ui.dialog,'later edit cancellable');
 state.preferences.privateMode=true;
 push();
 tap('[data-src-row="gravity"]');
 check(!$('srcLeader')&&preview().includes('不参与临时协作')&&preview().includes('关闭'),'private-only recovery');
 for(const p of ['codex','cage','dsh','local'])tap('[data-src-row="'+p+'"]');
 check($('srcLeader').options.length===4&&!preview().includes('Bee2')&&!preview().includes('Antigravity'),'excluded private source in team');
 state.preferences.privateMode=false;
 receive({...state,preferences:updated});dismiss();push();
 for(const p of ['codex','gravity','cage','dsh','local'])tap('[data-src-row="'+p+'"]');
 for(const text of ['Supervisor1','Bee1','Bee2','Reviewer1','Liaison1','Codex、Antigravity、Claude Cage','允许修改项目文件'])check(preview().includes(text),'team summary missing '+text);
 check(messages.length===2&&!S.bees.length&&S.preferences.sources.length===0,'preview changed permissions or contacted a provider');
 tap('[data-src-row="local"]');check(!preview().includes('Bee2'),'extra worker not removed');
 const modal=q('#overlay .modal');
 check(modal.scrollWidth<=modal.clientWidth+1,'modal width');
 check($('modalContent').scrollWidth<=$('modalContent').clientWidth+1,'content width');
 check($('sourceSave').getBoundingClientRect().bottom<=innerHeight,'footer off screen');
 if(innerWidth>=780&&innerHeight>=575)check($('srcList').getBoundingClientRect().bottom<=$('modalContent').getBoundingClientRect().bottom+1,'list clipped');
 check($('modalContent').clientHeight>80&&$('srcPreview').scrollWidth<=$('srcPreview').clientWidth+1,'inaccessible small window');
 choose('cage');check($('srcLeader').value==='cage'&&q('#srcPreview strong').textContent==='Claude Cage','choose Cage');
 $('toast').hidden=true;
} finally{bridge.postMessage=original}
await new Promise(r=>setTimeout(r,260));
return {sources:5,noProbe:true,preview:true,hints:true,retry:true,edited:true};
