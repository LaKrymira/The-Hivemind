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
 for(const el of document.querySelectorAll('.bar,.updateSlot,#prefRoot,#modalContent,.prefVersions,.prefCard,.prefSegBtn,.prefRow,#prefDownload,#prefDownloadProgress')){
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
 check(!visible('prefDownload')&&!visible('prefAutoDownload'),'legacy client offered a download');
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

 // New hosts announce their package capability independently of the release.
 const artifact={automatic:false,edition:'macos-arm64',name:'The-Hivemind-1.10.0-arm64.zip',size:8*1024*1024,
   received:0,status:'ready',detail:'',sha256:'a'.repeat(64)};
 const download=patch=>update({download:{...doc.appUpdate.download,...patch}});
 update({...found,automatic:false,download:{...artifact}});
 const action=$('prefDownloadAction'),auto=$('prefAutoDownload'),meter=$('prefDownloadProgress');
 check(visible('prefDownload')&&visible('prefAutoDownload')&&!auto.checked&&auto.disabled,'requires automatic checks');
 check(visible('prefOpenRelease')&&!sent.length&&action.textContent.includes('下载'),'manual download with checks off');
 action.focus();update({status:'checking'});action.click();
 check(!sent.length&&visible('prefDownloadAction')&&document.activeElement===action,'download while checking versions');
 update(found);
 const scope=$('prefPanel-updates').textContent;
 for(const phrase of ['独立缓存','SHA-256','不会自动安装','覆盖应用','macOS'])check(scope.includes(phrase),'scope '+phrase);
 tap('prefAutoUpdate');expect('setAutoUpdate',{enabled:true});update({automatic:true});
 check(!auto.disabled&&!auto.checked,'unexpected opt-in');
 auto.focus();tap('prefAutoDownload');expect('setAutoDownload',{enabled:true});
 check(!auto.checked,'switch accepted an unconfirmed setting');
 download({automatic:false});
 check(document.activeElement===auto&&!auto.checked,'failed toggle lost focus or did not roll back');
 tap('prefAutoDownload');expect('setAutoDownload',{enabled:true});
 download({automatic:true});check(auto.checked,'missing enabled switch');
 update({automatic:false});
 check(!auto.disabled,'cannot revoke an existing choice');
 tap('prefAutoDownload');expect('setAutoDownload',{enabled:false});download({automatic:false});
 check(auto.disabled&&!auto.checked,'stale automatic download option');
 action.focus();action.click();action.click();expect('downloadUpdate');
 download({status:'downloading',received:1024});
 check(visible('prefDownloadProgress')&&action.textContent.includes('取消'),'cannot cancel');
 const card=$('prefPanel-updates'),height=card.offsetHeight;
 const edition=$('prefDownloadEdition').firstChild,version=$('prefLatestVersion').firstChild;
 // Full workspace snapshots can also carry progress with identical version fields.
 doc.appUpdate.download={...doc.appUpdate.download,received:artifact.size/2};push();
 check(meter.value/meter.max===.5&&card.textContent.includes('50%'),'lost full-packet progress');
 check(card.offsetHeight===height&&document.activeElement===action&&action===$('prefDownloadAction'),'progress moved the active control');
 check($('prefLatestVersion').firstChild===version&&$('prefDownloadEdition').firstChild===edition,'progress rebuilt static values');
 $('prefPackageInfo').open=true;
 const nameNode=$('prefDownloadName').firstChild;
 const selection=window.getSelection();selection.setBaseAndExtent(nameNode,4,nameNode,12);
 const selectedText=selection.toString();
 download({received:artifact.size-1});
 check(!!selectedText&&selection.toString()===selectedText&&$('prefPackageInfo').open&&meter.value===99,'progress lost package selection or rounded up');
 selection.removeAllRanges();$('prefPackageInfo').open=false;action.focus();
 fit();action.click();action.click();expect('cancelDownload');
 download({status:'cancelled'});
 check(action.textContent.includes('重新')&&!visible('prefDownloadProgress'),'cancel state');
 action.click();expect('downloadUpdate');
 download({status:'checking',received:artifact.size});
 action.click();check(!sent.length&&action.getAttribute('aria-disabled')==='true'&&document.activeElement===action,'verification was interruptible or lost focus');
 const bad='校验失败 <img src=x>';
 download({status:'error',detail:bad});
 check(card.textContent.includes(bad)&&!card.querySelector('img')&&action.textContent.includes('重'),'unsafe download error');
 action.click();expect('downloadUpdate');
 download({status:'verified',detail:''});fit();
 check(card.textContent.includes('已通过')&&card.textContent.includes(artifact.sha256)&&
   visible('prefDownloadAction')&&action.textContent.includes('显示'),'missing verification or reveal');
 action.click();action.click();expect('revealDownload');
 download({status:'checking'});action.click();check(!sent.length,'reveal bypassed recheck');
 for(const status of ['unavailable','cancelled','error','idle']){
  download({status,name:'',sha256:'',detail:'没有可校验的安装包。'});
  action.click();
  check(!sent.length&&!card.textContent.includes(artifact.sha256)&&visible('prefOpenRelease'),'unsafe command '+status);
 }
 update({available:false,download:{...artifact}});
 action.click();check(!sent.length&&!visible('prefDownloadAction'),'download without a release');
 update({...found,download:undefined});check(!visible('prefAutoDownload')&&!visible('prefDownload'),'lost host capability');
 tap('prefTab-general');tap('prefCompact');tap('prefTab-local');
 const field=type('prefLocalModel','unsaved-local-model');
 field.setSelectionRange(2,9);
 const viewport=$('modalContent');
 viewport.scrollTop=80;
 const top=viewport.scrollTop;
 update(found);push();
 update({download:{...artifact,status:'downloading',received:artifact.size/2}});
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
   !('automatic' in save.preferences)&&!('appUpdate' in save.preferences)&&!('download' in save.preferences),'preference boundary');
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
 download({...artifact,edition:'win-x64',name:'The-Hivemind-1.10.0-win-x64.zip'});
 check($('prefDownload').textContent.includes('Windows')&&$('prefDownload').textContent.includes('自带 .NET'),'Windows runtime');
 download({edition:'win-x64-framework-dependent',name:'The-Hivemind-1.10.0-win-x64-framework-dependent.zip',
  status:'downloading',received:artifact.size/2});
 check($('prefDownload').textContent.includes('轻量版')&&!sent.length,'light Windows runtime');fit();
 if(innerWidth>=1200)dismiss();
}finally{bridge.postMessage=original}
await new Promise(resolve=>setTimeout(resolve,225));
return {updates:true,downloads:true,width:innerWidth,drafts:true,offline:true,keyboard:true};
