// Real WebKit controls and isolated receipts. No provider or project is contacted.
const check=(ok,why)=>{if(!ok)throw Error(why)};
const q=selector=>document.querySelector(selector);
const hit=selector=>{
 const el=q(selector);check(el&&!el.disabled&&el.getClientRects().length,'missing control '+selector);el.click();
};
const state=structuredClone(S),messages=[],bridge=window.webkit.messageHandlers.swarm,original=bridge.postMessage;
const push=()=>receive(structuredClone(state));
const button='#repairConnections',canSee=el=>el&&!!el.getClientRects().length;
const links=$('links'),text='未发送的带图片项目说明';
state.preferences.supervisorOnly=true;
state.theme=innerWidth===1100?'dark':'light';
state.providers.gravity.readonly={available:false,reason:'isolated_login',at:Date.now(),detail:'未能复用登录。'};
state.appUpdate={available:true,latest:'2026.999999.123456',current:'1.6.1',status:'available'};
state.root='/Demo/这是一个特别特别长的中文工作间名称——用来检查顶部是否被挤出窗口';
bridge.postMessage=p=>messages.push(p);
const checkBar=()=>{
 const bar=q('.bar'),repair=q(button),rect=repair.getBoundingClientRect(),origin=links.getBoundingClientRect();
 check(bar.scrollWidth<=bar.clientWidth+1&&rect.left>=origin.right-0.1&&rect.left-origin.right<=13&&
    rect.right<=innerWidth&&rect.height>=27,'top actions clipped or not adjacent');
 for(const el of [links,repair,$('sidebar'),$('folder'),$('updateBadge')]){
  const r=el.getBoundingClientRect();
  if(canSee(el))check(r.right<=innerWidth+1&&r.left>=0&&el.scrollWidth<=el.clientWidth+1,'clipped '+el.id);
 }
};
try{
 push();
 const top=q(button);
 check(top&&top.dataset.act==='repairLinks'&&top.textContent.includes('一键检查并修复'),'no direct recovery on status bar');
 check(links.getAttribute('aria-haspopup')==='dialog'&&canSee(q('#links svg'))&&/展开/.test(links.title),'no visible connection disclosure');
 if(innerWidth>=780)checkBar();
 $('prompt').value=text;$('prompt').dispatchEvent(new Event('input'));
 hit('#links');
 check(links.getAttribute('aria-expanded')==='true'&&ui.dialog==='links'&&!messages.length,'opening status triggered work');
 const details=()=>q('.connectionHelp');
 check(details()&&!details().open&&/展开/.test(details().querySelector('summary').textContent),'missing guidance');
 hit('.connectionHelp summary');
 check(details().open&&details().textContent.includes('已就绪')&&details().textContent.includes('隔离')&&
   canSee(details().querySelector('.whenOpen'))&&!canSee(details().querySelector('.whenClosed'))&&!messages.length,'guide did not explain readiness');
 const focus=q('.connectionHelp summary');focus.focus();
 state.providers.gravity.detail='已连接的桌面账号';push();
 check(details().open&&document.activeElement===q('.connectionHelp summary'),'refresh removed reading state');
 for(const el of document.querySelectorAll('#modalContent details'))check(el.querySelector('summary .foldCue'),'hidden guide with no obvious trigger');
 dismiss();
 check(!ui.dialog&&document.activeElement===links&&links.getAttribute('aria-expanded')==='false','lost status focus');
 hit(button);
 const m=messages.shift();
 check(m?.action==='testConnections'&&m.repair===true&&!m.desktopSetup&&!m.text&&!m.images&&!messages.length&&
  ui.dialog==='connectionTest'&&q('#overlay .modalFoot [data-act="repairLinks"]').disabled,'top action must issue only one repair');
 hit('.connectionHelp summary');
 check(details().open&&!messages.length,'reading guide started work');
 const done={type:'connectionResult',repair:true,token:m.token,root:state.root,done:true,at:Date.now(),
  reports:['codex','gravity','cage'].map(provider=>({provider,status:'ok',repair:{status:'ok',detail:'连接正常。'},
   members:[{name:'Bee1',role:'worker',status:'ok',detail:'已就绪'}]}))};
 receive(done);
 check(details().open&&$('prompt').value===text&&!messages.length&&$('testResult').clientHeight>78,'late result closed details, hid result or lost draft');
 hit('.connectionHelp summary');hit('.testMembers summary');
 check(q('.testMembers').open&&canSee(q('.testMembers .whenOpen')),'no visible collapse label');
 dismiss();check(document.activeElement===top&&!messages.length,'close focus lost');
 for(const patch of [{busy:true},{stopping:true},{configuring:true},{approvals:[{type:'allow'}]}]){
  receive({...structuredClone(state),...patch});
  check(top.disabled&&!messages.length,'enabled while active');
 }
 push();
 const prior=window.__HIVEMIND_WINDOWS__;
 try{
  window.__HIVEMIND_WINDOWS__=true;
  push();hit('#links');hit('.connectionHelp summary');
  check(!details().textContent.includes('Cage')&&!details().textContent.includes('桌面端'),'Windows offered Mac instructions');
  dismiss();
 }finally{window.__HIVEMIND_WINDOWS__=prior}
 receive({...structuredClone(state),root:''});
 check(top.disabled||top.hidden,'can repair with no workspace');
}finally{bridge.postMessage=original}
return {width:innerWidth,header:true,keyboard:true,disclosure:true,singleRequest:true};
