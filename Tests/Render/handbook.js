// Use the same UTF-8 templates that are bundled into the native app.
const check=(ok,msg)=>{if(!ok)throw new Error(msg)};
const q=sel=>document.querySelector(sel);
const click=sel=>{
 const el=q(sel);check(el&&!el.disabled&&el.getClientRects().length,'unavailable '+sel);el.click();
};
const who=S.bees[0].id;
const packet=(id,extra={})=>window.receive({type:'handbook',root:S.root,id,...S.sampleDocs[id],...extra});
const fromTeam=id=>{click('#team');click('#modalContent [data-act="openBook"][data-id="'+id+'"]')};
const validate=()=>{
 for(const sel of ['.modal','.modalHead','#modalContent','.modalFoot','.bookPage']){
  const el=q(sel);check(el&&el.scrollWidth<=el.clientWidth+2,'width overflow '+sel);
 }
};
fromTeam(who);
packet(who,{root:'/different',body:'wrongRoot'});
check(!$('modalContent').textContent.includes('wrongRoot')&&!q('.bookPage'),'unrelated root rendered');
packet(who);
check(q('.bookPage section')?.textContent.includes('Supervisor1')&&q('.bookPage h3')?.textContent.includes('本职工作'),'missing role and name');
validate();
click('#overlay [data-act="editBook"]');
const field=$('bookText');
check(field.value===S.sampleDocs[who].body&&q('[data-act="saveBook"]').disabled,'editable body only');
const draft=field.value+'\n\n## 本项目\n\n- 仅处理指定任务。';
field.value=draft;field.dispatchEvent(new Event('input',{bubbles:true}));
check(!q('[data-act="saveBook"]').disabled,'editing disabled');
click('#overlay [data-act="dismiss"]');
fromTeam(who);packet(who);click('#overlay [data-act="editBook"]');
check($('bookText').value===draft,'draft lost after close');
click('#overlay [data-act="dismiss"]');
fromTeam(who);packet(who,{revision:'outside-edit'});
click('#overlay [data-act="editBook"]');
check(q('[data-act="saveBook"]').disabled&&q('.errorText')&&$('bookText').value===draft,'stale draft enabled');
click('[data-act="cancelBook"]');
check(!bookDrafts.has(who),'cancel retained draft');
click('#overlay [data-act="openBook"][data-id="models"]');
packet(who,{body:'old reply'});
check(!q('.bookPage'),'older role response hijacked guide');
packet('models',{body:'# 测试\n\n<img src=x id=fake>\n\n[ref](https://example.invalid/)\n\n- <script>x</script>'});
check(!q('.bookPage :is(img,a,script)')&&q('.bookPage').textContent.includes('<img'),'unsafe preview');
packet('models');
const doc=q('.bookPage').textContent;
for(const term of ['Codex','Opus','Gemini','Reviewer','额度'])check(doc.includes(term),'missing '+term);
validate();
await new Promise(r=>setTimeout(r,200));
return {width:innerWidth,role:true,guide:true,draft:true,stale:true,local:true};
