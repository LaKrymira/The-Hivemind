// Offline WebKit scenario. The bridge records intent, never opens a browser or checks GitHub.
const check=(ok,why)=>{if(!ok)throw new Error(why)};
const q=sel=>document.querySelector(sel);
const visible=id=>!!$(id)?.getClientRects().length;
const tap=id=>{check(visible(id)&&!$(id).disabled,'missing control '+id);$(id).click()};
const menu=()=>window.receive({type:'showUpdates'});
const bridge=window.webkit.messageHandlers.swarm,original=bridge.postMessage,sent=[];
const doc=structuredClone(S),push=()=>window.receive(structuredClone(doc));
const update=patch=>{
 Object.assign(doc.appUpdate,patch);
 window.receive({type:'appUpdate',appUpdate:{...doc.appUpdate}});
};
const expect=(action,extra={})=>{
 const msg=sent.shift(),wanted={action,root:S.root,...extra};
 check(msg&&!sent.length&&Object.keys(msg).length===Object.keys(wanted).length&&
  Object.entries(wanted).every(([key,value])=>msg[key]===value),'unexpected payload for '+action);
};
const type=(id,text)=>{
 const el=$(id);
 el.value=text;el.dispatchEvent(new Event('input',{bubbles:true}));el.focus();
 return el;
};
const endTab=()=>document.activeElement.dispatchEvent(new KeyboardEvent('keydown',{key:'End',bubbles:true,cancelable:true}));
const fit=()=>{
 for(const el of document.querySelectorAll('.bar,.updateSlot,#prefRoot,#modalContent,.prefVersions,.prefCard,.prefSegBtn,.prefRow')){
  if(el.getClientRects().length)check(el.scrollWidth<=el.clientWidth+1,'overflow '+(el.id||el.className));
 }
};
const status=()=>$('prefUpdateStatus').textContent;
const initial={current:'1.9.9',latest:'',available:false,automatic:true,status:'idle',checkedAt:0,detail:''};
const found={latest:'1.10.0',status:'available',available:true,checkedAt:Date.now()-60000,detail:''};
bridge.postMessage=packet=>sent.push(packet);
try{
 // Older snapshots have no controls or inaccessible stops in the keyboard tab order.
 delete doc.appUpdate;
 doc.theme=innerWidth===1100?'dark':'light';
 push();menu();
 check(!ui.dialog&&!visible('updateBadge'),'unsupported update UI');
 tap('preferences');endTab();
 check(!visible('prefTab-updates')&&document.activeElement===$('prefTab-dsh'),'unsupported tab');
 dismiss();
 doc.appUpdate={...initial};push();tap('preferences');endTab();
 check(visible('prefPanel-updates')&&document.activeElement===$('prefTab-updates'),'keyboard navigation');
 check($('prefAutoUpdate').checked&&$('prefCurrentVersion').textContent===initial.current,'initial state');
 check($('prefLatestVersion').textContent==='—'&&!visible('prefOpenRelease')&&!visible('updateBadge'),'invented release');
 check($('prefUpdateHelp').textContent.includes('不会自动下载或安装')&&$('prefUpdateHelp').textContent.includes('24 小时'),'check scope');
 check(!q('[data-pref-act="save"]')&&!sent.length,'opening settings sent a request');fit();

 // The switch is independent of the preferences draft. The engine owns its persisted value.
 const control=$('prefAutoUpdate');
 control.focus();q('#prefPanel-updates .prefSwitchTrack').click();expect('setAutoUpdate',{enabled:false});
 control.focus();
 const failure={status:'error',detail:'未能保存更新设置，请检查本机数据目录权限。'};
 update(failure);
 check(control.checked&&status()===failure.detail&&document.activeElement===control,'failed setting did not roll back in place');
 tap('prefAutoUpdate');expect('setAutoUpdate',{enabled:false});
 update(failure);
 check($('prefAutoUpdate').checked,'identical failure did not roll back');
 tap('prefAutoUpdate');expect('setAutoUpdate',{enabled:false});
 update({...initial,automatic:false});q('.modalFoot [data-act="dismiss"]').click();
 menu();
 check(visible('prefPanel-updates')&&!$('prefAutoUpdate').checked&&!sent.length,'menu sent a request or lost setting');
 const button=$('prefCheckUpdate'),toggle=$('prefAutoUpdate');
 button.focus();button.click();button.click();expect('checkUpdate');
 update({status:'checking'});button.click();
 check(!sent.length&&button.getAttribute('aria-disabled')==='true'&&status().includes('正在'),'duplicate check');
 const error='无法连接 GitHub <img src=x>，请检查网络后重试。';
 update({status:'error',detail:error});
 check(status()===error&&!q('#prefPanel-updates img')&&button.textContent.includes('重新检查'),'inline failure');
 check($('prefCheckUpdate')===button&&document.activeElement===button&&$('prefAutoUpdate')===toggle,'replaced update controls');
 button.click();expect('checkUpdate');
 update({status:'current',latest:initial.current,checkedAt:found.checkedAt,detail:''});
 check(status().includes('已是最新')&&!visible('updateBadge')&&!visible('prefOpenRelease'),'current');
 update({status:'ahead',latest:'1.9.8'});
 check(status().includes('高于')&&!visible('updateBadge')&&!visible('prefOpenRelease'),'ahead');
 check(!sent.length&&$('toast').hidden,'unsolicited check or toast');
 dismiss();

 // A background result must leave the active workbench, dialogs and unsaved fields alone.
 const prompt=type('prompt','草稿暂不发送'),positions=()=>['folder','links','preferences'].map(id=>$(id).offsetLeft).join();
 const before=positions();
 update(found);
 check(!ui.dialog&&document.activeElement===prompt&&prompt.value==='草稿暂不发送'&&$('toast').hidden,'interrupted workbench');
 check(visible('updateBadge')&&$('updateBadge').textContent.includes(found.latest)&&before===positions(),'badge or layout shift');
 fit();tap('updateBadge');
 check(visible('prefPanel-updates')&&visible('prefOpenRelease')&&!sent.length,'badge did not open details');
 const time=$('prefUpdateTime').textContent;
 check($('prefLatestVersion').textContent===found.latest&&time===at(found.checkedAt,true),'release info');
 const cardHeight=$('prefPanel-updates').offsetHeight;
 update({latest:'999999.999999.999999'});fit();
 check(cardHeight===$('prefPanel-updates').offsetHeight&&before===positions(),'long version moved controls');
 update(found);
 for(const step of [{status:'checking'},{status:'error',detail:'无法连接 GitHub，请检查网络后重试。'}]){
  update(step);fit();
  check(visible('updateBadge')&&visible('prefOpenRelease')&&$('prefLatestLabel').textContent.includes('上次')&&
   $('prefUpdateTime').textContent===time,'lost or mislabeled previous result');
 }
 tap('prefOpenRelease');expect('openRelease');
 tap('prefTab-general');tap('prefCompact');tap('prefTab-local');
 const field=type('prefLocalModel','unsaved-local-model');
 field.setSelectionRange(2,9);
 const viewport=$('modalContent');
 viewport.scrollTop=80;
 const top=viewport.scrollTop;
 update(found);push();
 update({status:'error',detail:'GitHub 暂时限制了请求，请稍后再试。'});
 check(field===$('prefLocalModel')&&document.activeElement===field&&field.selectionStart===2&&field.selectionEnd===9&&
       field.value==='unsaved-local-model'&&viewport.scrollTop===top,'draft, selection or scroll changed');
 tap('prefTab-dsh');type('prefDshModel','unsaved-dsh');
 menu();check(visible('prefPanel-updates')&&!sent.length&&q('[data-pref-act="save"]'),'menu lost active preferences');
 tap('prefAutoUpdate');expect('setAutoUpdate',{enabled:true});update({automatic:true});
 tap('prefTab-local');check($('prefLocalModel').value==='unsaved-local-model','lost local draft');
 tap('prefTab-dsh');check($('prefDshModel').value==='unsaved-dsh','lost dsh draft');
 tap('prefTab-general');check($('prefCompact').checked,'lost general draft');
 q('[data-pref-act="save"]').click();
 const save=sent.shift();
 check(save?.action==='savePreferences'&&save.preferences.local.model==='unsaved-local-model'&&
   save.preferences.dsh.model==='unsaved-dsh'&&save.preferences.compact&&
   !('automatic' in save.preferences)&&!('appUpdate' in save.preferences),'preference boundary');
 dismiss();
 editor(doc.bees[0].id);
 const name=type('beeName','保留成员草稿');
 menu();
 check(ui.dialog==='edit'&&document.activeElement===name&&name.value==='保留成员草稿','menu replaced editor');
 dismiss();$('toast').hidden=true;

 // Even with no selected project and Windows branding, only an explicit action checks.
 window.__HIVEMIND_WINDOWS__=true;
 doc.root='';doc.bees=[];doc.preferences.compact=true;doc.preferences.accent='mint';push();fit();
 menu();tap('prefCheckUpdate');expect('checkUpdate');
 update({status:'checking'});
 for(const el of [$('updateBadge'),$('prefPanel-updates')]){
  check(!el.getAnimations({subtree:true}).some(a=>a.effect.getTiming().iterations===Infinity),'continuous update animation');
 }
 update(found);fit();
 check(!sent.length&&visible('prefOpenRelease')&&visible('updateBadge'),'Windows or automatic action');
 if(innerWidth>=1200)dismiss();
}finally{bridge.postMessage=original}
await new Promise(resolve=>setTimeout(resolve,225));
return {updates:true,width:innerWidth,drafts:true,offline:true,keyboard:true};
