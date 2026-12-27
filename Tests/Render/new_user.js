// A new user should always be able to see the next safe step. Do not call the host.
const check=(ok,why)=>{if(!ok)throw Error(why)};
const q=s=>document.querySelector(s),s=structuredClone(S),[lead,worker,review]=s.bees;
s.preferences={...s.preferences,supervisorOnly:true};s.events=[];s.runs=[];s.messages=[];s.children=[];
s.theme=innerWidth<1000?'dark':'light';
const push=()=>receive(structuredClone(s));
const bridge=window.webkit.messageHandlers.swarm,saved=bridge.postMessage,requests=[];
bridge.postMessage=m=>requests.push(m);
const inBox=sel=>{
 const el=q(sel);check(el,'missing '+sel);
 const r=el.getBoundingClientRect(),box=$('inbox').getBoundingClientRect();
 check(r.height>0&&r.top>=box.top-1&&r.bottom<=box.bottom+1&&el.scrollWidth<=el.clientWidth+1,'clipped '+sel);
 return el;
};
try{
 s.providers.codex={available:false,detail:'请先完成 <img> 登录。'};lead.autoIssue='请先完成 <img> 登录。';push();
 check(!q('.welcome img'),'injected markup');
 const open=inBox('.welcome [data-act=links]');
 check(q('.welcome').textContent.includes('登录'),'connection reason missing');
 open.click();check(ui.dialog==='links','no diagnostics');dismiss();
 Object.assign(lead,{provider:'local',autoIssue:'请先设置本地模型 ID。'});
 s.preferences.sources=['local'];s.providers={local:{configured:true,available:false,models:[],detail:'请先设置本地模型 ID。'}};
 s.bees=[lead,worker,review];for(const b of s.bees.slice(1))Object.assign(b,{provider:'local',autoIssue:lead.autoIssue});
 push();inBox('.welcome [data-act=preferences][data-id=local]').click();
 check(ui.dialog==='preferences'&&$('prefLocalBaseURL'),'wrong setup tab');dismiss();
 const local=s.providers.local;
 for(const b of s.bees)b.autoIssue='';
 local.available=true;local.detail='模型已配置';push();
 check(!$('links').textContent.includes('1 / 1 已就绪'),'unverified local service counted as ready');
 check(q('.welcome').textContent.includes('文字')&&!q('.welcome').textContent.includes('梳理项目结构'),'text engine promises file inspection');
 local.probe={status:'failed',at:Date.now()};push();
 inBox('.welcome [data-act=preferences][data-id=local]');
 check(!q('.welcome').textContent.includes('已连接'),'unsuccessful check shown as connected');
 local.probe.status='responded';push();
 check(connectionLabel(local).includes('响应'),'missing list response');
 const draft=inBox('.welcome [data-act=draft]');draft.click();
 check($('prompt').value.includes('项目')&&!requests.length,'starter submitted a message');
 const before=$('prompt').value;worker.enabled=review.enabled=false;push();
 inBox('.welcome [data-act=team]');
 check($('prompt').value===before&&!requests.length,'disconnect lost or sent draft');
 return {recovery:true,localProbe:true,width:innerWidth};
}finally{bridge.postMessage=saved}
