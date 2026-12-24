// The four roles from the built-in Codex team. Never deliver a real message.
const fixture=structuredClone(S);
const [boss,worker,reviewer,liaison]=fixture.bees;
for(const b of fixture.bees)Object.assign(b,{provider:'codex',attached:false,session:'',status:'idle'});
fixture.room={primary:liaison.id,temporary:[boss,worker,reviewer].map(b=>b.id)};
fixture.root='/offline/键盘导航';
window.receive(fixture);
setDispatchMode('full');
$('prompt').value='给搜索框加上键盘导航，改完请检查可访问性。';
sendState();$('send').click();
const rows=[...document.querySelectorAll('.pipelineRoster .autoChoice')];
const check=(test,why)=>{if(!test)throw new Error(why)};
check(ui.dialog==='confirm'&&rows.length===4,'missing pipeline participants');
check(rows.slice(0,3).every(r=>r.textContent.includes('临时执行')),'durable helper');
check(rows[3].textContent.includes('主会话')&&rows[3].textContent.includes('Liaison1'),'wrong owner');
check(rows.every(r=>r.scrollWidth<=r.clientWidth+1),'roster overflow');
check(!$('modalContent').textContent.includes('岗位 Markdown'),'internal heading leaked');
await new Promise(r=>setTimeout(r,230));
return {singleRoom:true,temporary:3,main:1,width:innerWidth};
