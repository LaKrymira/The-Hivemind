// Verify both sides of the retention decision, without touching real history.
const check=(ok,why)=>{if(!ok)throw Error(why)};
const q=s=>document.querySelector(s);
const click=sel=>{const el=q(sel);check(el&&!el.disabled&&el.getClientRects().length,'unreachable '+sel);el.click()};
const doc=structuredClone(S),[lead,worker]=doc.bees;
const bridge=window.webkit.messageHandlers.swarm,save=bridge.postMessage,out=[];
doc.preferences={...doc.preferences,supervisorOnly:true,trimInternal:true};
doc.messages=[];doc.children=[];doc.events=[];doc.runs=[];
const push=()=>receive(structuredClone(doc));
bridge.postMessage=m=>out.push(m);
try{
 push();team();click('[data-act=showSkill]');
 check(out.at(-1).action==='supervisorSkill','missing skill request');
 receive({type:'supervisorSkill',body:'## 分工\n\n<bad></bad> 执行者交付\n\n## 验收\n\n核对证据'});
 check(ui.dialog==='supervisorSkill'&&$('modalContent').textContent.includes('核对证据')&&!q('#modalContent bad'),'missing skill or unsanitized markup');
 click('#overlay [data-act=team]');
 const preview={type:'historyPreview',root:doc.root,revision:'a',messages:12,runs:3,bytes:15360};
 click('[data-act=historyPreview]');check(out.at(-1).action==='historyPreview','must preview first');
 receive({...preview,root:'/different'});check(ui.dialog==='team','stale preview opened');
 receive({...preview,messages:0});check(ui.dialog==='team','empty preview asked for confirmation');
 receive(preview);check(ui.dialog==='confirm'&&$('modalContent').textContent.includes('15.0 KB')&&$('modalContent').textContent.includes('无法恢复'),'cost or warning missing');
 click('#overlay [data-act=dismiss]');check(!out.some(p=>p.action==='trimHistory'),'cancel caused deletion');
 team();click('[data-act=historyPreview]');receive(preview);click('[data-act=confirmed]');
 const cmd=out.at(-1);
 check(cmd.action==='trimHistory'&&cmd.root===doc.root&&cmd.revision==='a'&&!out.some(p=>p.action==='clear'),'confirmation not scoped');
 ui.right='quota';ui.unread=0;
 doc.messages=[{id:'i',from:worker.id,to:'flow',stage:'work',text:'内部进度',name:'Bee1'}];push();
 check(!ui.unread,'internal progress incremented inbox');
 doc.messages=[{id:'public',from:lead.id,to:'user',text:'可见交付',name:'Supervisor1'}];push();
 check(ui.unread===1,'public delivery did not increment once');
 doc.messages.push({id:'again',from:worker.id,to:lead.id,text:'校验',name:'Bee1'});push();
 doc.messages.pop();push();check(ui.unread===1,'cleanup or internal activity incremented inbox');
 openPreferences('general');
 check($('prefTrimInternal')?.checked,'retention default missing');
 click('#prefTrimInternal');click('[data-pref-act=save]');
 check(out.at(-1).action==='savePreferences'&&out.at(-1).preferences.trimInternal===false,'opt-out ignored');
 return {supervisorSkill:true,scopedPreview:true,unread:true,optOut:true,width:innerWidth};
}finally{bridge.postMessage=save}
