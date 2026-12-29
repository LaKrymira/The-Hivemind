// Exercise the real handbook editor using the synthetic Reviewer and the bundled rubric.
const check=(ok,msg)=>{if(!ok)throw Error(msg)};
const q=sel=>document.querySelector(sel);
const tap=sel=>{
 const el=q(sel);check(el&&!el.disabled&&el.getClientRects().length,'Unavailable '+sel);el.click();
};
const bridge=window.webkit.messageHandlers.swarm,original=bridge.postMessage,output=[];
const reviewer=S.bees.find(b=>b.role==='review').id,doc=S.sampleDocs[reviewer];
const roster=JSON.stringify(S.bees),template=doc.noviceTemplate;
const edit='[data-act="editBook"]',save='[data-act="saveBook"]',close='.modalHead [data-act="dismiss"]';
const add='#bookNovice',body=doc.body+'\n\n## 我的规则\n\n保留自定义 Markdown。';
const read=(id=reviewer,extra={})=>{
 openBook(id);
 check(output.shift()?.action==='handbook','Opening a handbook sent an unrelated request');
 receive({type:'handbook',id,root:S.root,...S.sampleDocs[id],...(id===reviewer?{body}:{}),...extra});
};
const set=text=>{$('bookText').value=text;$('bookText').dispatchEvent(new Event('input',{bubbles:true}))};
const fits=()=>check([...document.querySelectorAll('.modal,.modalFoot,#modalContent,.bookBar')]
 .every(el=>el.scrollWidth<=el.clientWidth+2),'Handbook width overflow');
bridge.postMessage=p=>output.push(p);
try{
 check(template?.startsWith('## 新手体验评审')&&!doc.body.includes(template),'Template missing or applied by default');
 for(const id of [...S.bees.filter(b=>b.role!=='review').map(b=>b.id),'models']){
  read(id,{noviceTemplate:template});check(!q(add),'Template exposed on another role');
  tap(edit);check(!q(add),'Template exposed while editing another role');tap(close);
 }
 read(reviewer,{noviceTemplate:''});check(!q(add),'Missing optional file left a dead button');tap(close);
 read();
 check(q(add).textContent==='加入新手体验评审'&&$('noviceHint').textContent.includes('保存后'),'Missing opt-in explanation');
 fits();tap(add);fits();
 check($('bookText').value===body+'\n\n'+template&&!output.length,'Read-page add saved or replaced original duties');
 check($('bookText').scrollHeight<=$('bookText').clientHeight||$('bookText').scrollTop>0,'New section is out of view');
 tap(add);check($('bookText').value===body&&q(save).disabled,'Undo did not restore original');
 const draft=body+'\n\n- 未保存的补充 🐝\n';
 set(draft);tap(close);read();tap(add);
 const merged=draft+'\n\n'+template;
 check($('bookText').value===merged&&!output.length,'Earlier draft lost or sent');
 tap(close);read();
 check(!q(add),'Offered a duplicate on reopen');
 tap(edit);check(q(add).textContent==='撤销加入','Pending append lost on reopen');
 set(merged+'\n\n追加的个人说明');tap(add);
 check($('bookText').value===draft+'\n\n追加的个人说明','Undo removed a later personal edit');
 set(draft);tap(add);set(merged.replace('五项检查','自定义检查'));
 check(q(add).hidden&&q(add).disabled,'Customized section allowed another copy');
 tap(close);read(reviewer,{revision:'external'});
 check(!q(add),'Offered append to stale draft');
 tap(edit);check(!q(add)&&q(save).disabled&&$('bookText').value.includes('自定义检查'),'Stale draft overwritten');
 tap('[data-act="cancelBook"]');tap(close);read();tap(edit);
 const full='余'.repeat(doc.limit-1);
 set(full);
 check(q(add).disabled&&$('noviceHint').textContent.includes('腾出')&&$('bookText').value===full,'Long draft truncated');
 set(draft);tap(add);
 check(!output.length,'Draft preview posted a command');
 tap(save);
 const packet=output.shift();
 check(packet?.action==='saveBook'&&packet.id===reviewer&&packet.root===S.root&&packet.revision===doc.revision&&
   packet.text===merged&&!output.length&&q(add).disabled,'Unexpected write or recipients');
 bookProblem({request:'saveBook',text:'模拟保存失败'});
 check(!q(add).disabled&&!q(save).disabled&&$('bookText').value===merged,'Save failure lost draft');
 tap(save);check(output.shift()?.text===merged&&!output.length,'Retry modified draft');
 receive({type:'handbook',root:S.root,id:reviewer,...doc,body:merged,saved:true,revision:'saved'});
 check(!bookDrafts.has(reviewer)&&!q(add)&&q('.bookPage').textContent.includes('新手体验评审'),'Saved section is missing');
 tap(edit);check(q(add).hidden&&q(save).disabled,'Saved template can be reattached');
 check(JSON.stringify(S.bees)===roster&&!output.length,'Changed the roster or dispatched a task');
 tap(close);read(reviewer,{body:merged,revision:'saved'});fits();
 await new Promise(resolve=>setTimeout(resolve,220));
 return {width:innerWidth,reviewerOnly:true,draft:true,undo:true,conflict:true,manualSave:true};
}finally{bridge.postMessage=original}
