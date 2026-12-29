// Replay the engine's own receipts. Intercept every request before it leaves WebKit.
const check=(ok,message)=>{if(!ok)throw Error(message)};
const q=s=>document.querySelector(s);
const click=s=>{
 const el=q(s);
 check(el&&!el.disabled&&el.getClientRects().length,'missing action '+s);
 el.click();
};
const bridge=window.webkit.messageHandlers.swarm,original=bridge.postMessage,out=[];
bridge.postMessage=msg=>out.push(msg);
try{
 const fixtures=S.routeFixtures;
 check(fixtures.length===3,'missing desktop scenarios');
 for(const {name,room,result} of fixtures){
  // Verification can run minutes after the offline capture.
  room.providers.gravity.readonly.at=Date.now();
  receive(room);
  selectMember();
  const draft='核对交付清单 '+name;
  $('prompt').value=draft;
  $('prompt').dispatchEvent(new Event('input'));
  click('#repairConnections');
  const request=out.shift();
  check(request?.action==='testConnections'&&request.repair&&!request.text&&!request.desktopSetup,'unexpected check');
  receive({...result,token:request.token});
  click('#testTab-gravity');
  check(!out.length&&$('prompt').value===draft,'repair submitted or lost the draft');
  if(name==='desktop'){
   check($('testTab-gravity').innerText.includes('桌面已就绪')&&
    $('testSummary').innerText.includes('默认分工连接正常')&&!$('links').innerText.includes('隔离受限'),'desktop warning');
   click('[data-connection-fold="isolation"] summary');
   check($('testResult').innerText.includes('未识别登录'),'missing optional check');
   dismiss();
   continue;
  }
  const reason=name==='proposal'?'文件改动提案':'临时助手';
  check($('links').innerText.includes('隔离受限')&&$('testResult').innerText.includes(reason),'missing '+reason);
  click('[data-test-plan]');
  check(!out.length&&ui.dialog==='confirm','review sent a task');
  click('#dispatchSkipOnce');
  check(!out.length&&$('rememberDispatch').disabled&&$('dispatchSkipOnce').innerText.includes('撤销'),'skip was not temporary');
  click('.modalFoot [data-act="confirmed"]');
  const msg=out.shift(),old=room.preferences.projectDispatch;
  check(msg?.action==='send'&&!msg.projectRevision&&msg.delegate.helperLimit===old.defaults.helperLimit&&
   msg.delegate.callLimit===11&&msg.delegate.members.join()===old.members.slice(0,3).join()&&old.members.length===4&&
   msg.text===draft&&!out.length,'unexpected dispatch '+name);
  receive({type:'submitted',token:msg.token,root:room.root});
  check(!ui.progress&&!$('prompt').value,'acknowledgment not applied');
 }
 return {desktop:true,proposal:true,helpers:true,width:innerWidth};
}finally{bridge.postMessage=original}
