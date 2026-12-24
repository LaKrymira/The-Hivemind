// Offline example for Docs/Workflow.png, never injected in the shipped application.
const s=structuredClone(S),[k,b,r,l]=s.bees;
const t=new Date().setHours(10,26,38,0);
const child={...b,id:'abcdef111111',parent:b.id,name:'Bee2',status:'done',provider:'gravity',model:'flash'};
s.bees.push(child);
s.children=[{id:'kid',slot:'node-demo',owner:b.id,name:'Subagent1',status:'running',text:'核对空列表和最后一项的焦点行为'}];
s.busy=s.swarming=true;
Object.assign(k,{status:'done',usage:{model:'账号默认',total:3682,input:3060,output:622,context:3060,window:100000,at:t-21000}});
Object.assign(b,{status:'running',turn:'a',write:true,stream:'键盘导航已接入搜索框，正在核对没有匹配项时的焦点位置。',summary:'正在检查搜索结果列表'});
r.status=l.status='waiting';
s.runs=[{id:'aa',text:'给搜索框加上键盘导航，改完请检查可访问性。',stage:'worker',done:2,total:5,start:t-60000,status:'running',
  participants:Object.fromEntries(s.bees.map(v=>[v.id,{name:v.name,role:v.role,provider:v.provider,parent:v.parent,status:v.status,
  start:v.status==='running'?t-28000:0}])),changes:['src/Search.tsx','src/Result.tsx']}];
s.messages=[
 {id:'user1',from:'user',name:'你',text:s.runs[0].text,to:'flow',at:t-59000},
 {id:'a',from:k.id,name:k.name,text:'Bee1 负责键盘导航，Bee2 检查焦点切换。两项都完成后交给 Reviewer1 复核。',to:'flow',run:'aa',at:t-36000},
 {id:'b2',from:child.id,name:child.name,text:'确认了两个边界情况，结果为空和选中最后一项时都应保留输入焦点。',to:b.id,run:'aa',at:t-27000}];
s.events=[{at:t-36000,kind:'done',text:'完成规划',bee:k.id,id:'1'},{at:t-30000,kind:'start',text:'实现键盘导航',bee:b.id,id:'2'},
 {at:t-2000,kind:'change',text:'src/Search.tsx',bee:b.id,id:'3'}];
s.transfers=[
 {id:'d',source:'user',target:k.id,kind:'dispatch',phase:'sent',sender:'你',receiver:k.name,at:t-52000},
 {id:'e',source:k.id,target:child.id,kind:'assign',phase:'sent',sender:k.name,receiver:child.name,at:t-33000},
 {id:'f',source:child.id,target:b.id,kind:'handoff',phase:'sent',sender:child.name,receiver:b.name,at:t-26000},
 {id:'g',source:'folder',target:b.id,actor:b.id,path:'src/Result.tsx',kind:'read',phase:'done',sender:'共享文件夹',receiver:b.name,at:t-10500}
].map(e=>({...e,run:'aa'}));
s.files=[{path:'src/Search.tsx',source:b.id,kind:'工具报告',at:t-1700}];
// A workspace restoration should not animate historical transfers.
s.root='/offline/蜂群工作间';
window.receive(s);
conversation.mode='full';
ui.feed='flow';
window.receive({...s,transfers:[...s.transfers,{id:'h',source:b.id,target:'folder',actor:b.id,path:'src/Search.tsx',
 kind:'edit',phase:'done',sender:b.name,receiver:'共享文件夹',run:'aa',observed:t-1700,at:t-2000}]});
await new Promise(r=>setTimeout(r,980));
return {example:true,transfers:S.transfers.length,nodes:board.nodes.size};

