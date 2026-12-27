// Exercise the largest dispatch in the normal WKWebView, using only the test fixture.
const check=(ok,why)=>{if(!ok)throw new Error(why)};
const q=s=>document.querySelector(s);
const tick=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
const view=$('view'),original=structuredClone(S);
const [chief,worker,reviewer]=original.bees;
const people=Array.from({length:16},(_,i)=>({
 ...(i<12?worker:reviewer),id:'crew-'+i,parent:chief.id,
 name:['长文档结构分析与交付复核','Interface compliance audit','无障碍交互'][i]||
      (i<12?'Bee'+(i+1):'Reviewer'+(i-11)),
 status:i<3?'running':i>8?'done':'waiting',
}));
const team={...original,bees:[chief,...people],theme:innerWidth<1000?'dark':'light'};
const show=(patch={})=>window.receive(structuredClone({...team,...patch}));
const member=i=>board.nodes.get(people[i].id);
const point=n=>[n.x,n.y];
const layout=()=>JSON.stringify([...board.nodes.values()].map(point));
const inside=el=>{
 const r=el.getBoundingClientRect(),v=view.getBoundingClientRect();
 return r.left>=v.left-1&&r.right<=v.right+1&&r.top>=v.top-1&&r.bottom<=v.bottom+1;
};
function fit(count=18){
 const nodes=[...board.nodes.values()];
 check(ui.fit&&nodes.length===count,'Missing member, folder or overview');
 for(const [i,n] of nodes.entries()){
  check(inside(n.el)&&inside(n.el.querySelector('.plate,.hubName')),'Clipped '+n.key);
  const a=n.el.getBoundingClientRect();
  for(const m of nodes.slice(0,i)){
   const b=m.el.getBoundingClientRect();
   check(a.left>=b.right||a.right<=b.left||a.top>=b.bottom||a.bottom<=b.top,'Overlap '+n.key+' / '+m.key);
  }
  if(n.b){
   const face=n.el.querySelector('.face'),label=face.querySelector('.identity b');
   check(face.getAttribute('aria-label').includes(n.b.name)&&label.textContent===n.b.name,'Lost full name');
   check(inside(face.querySelector('.reviewNote')||face.querySelector('.condition'))&&inside(face.querySelector('.sprite')),'Clipped status or portrait');
   check(document.elementFromPoint(a.left+a.width/2,a.top+a.height/2)?.closest('[data-node]')===n.el,'Unreachable '+n.key);
  }
 }
 const folder=board.nodes.get('folder'),lead=board.nodes.get(chief.id);
 check(board.links.size===count-1&&lead.y===folder.y&&lead.x<folder.x,'Missing root or folder');
 check(!$('wires').textContent.trim()&&!q('#wires text,#wires foreignObject'),'Visible wire label');
 for(const n of nodes){
  if(n.hub)continue;
  const target=n===lead?'folder':n.agent?n.b.owner:n.b.parent||chief.id;
  const link=board.links.get([n.key,target,n===lead?'publish':'step'].join('/'));
  check(link&&n.parent===target&&(n===lead||n.y>board.nodes.get(target).y),'Wrong approval path for '+n.key);
  const path=link.el.querySelector('.route');
  check(inside(path),'Clipped approval edge');
  if(n===lead&&!board.tree.compact){
   // Portraits have transparent margins. Check the visible artwork at both
   // ends of the final arrow, which leaves at shoulder height.
   const route=path.getBoundingClientRect(),portrait=lead.el.querySelector('.sprite').getBoundingClientRect();
   const directory=folder.el.querySelector('.folderPixel').getBoundingClientRect();
   check(route.left>=portrait.right&&route.right<=directory.left&&
         route.bottom<=lead.el.querySelector('.plate').getBoundingClientRect().top,'Final arrow obscured');
   continue;
  }
  const length=path.getTotalLength();
  for(let j=1;j<16;j++){
   const p=path.getPointAtLength(length*j/16);
   check(!nodes.some(m=>Math.abs(m.x-p.x)<m.w/2&&Math.abs(m.y-p.y)<m.h/2),'Edge obscured by a card');
  }
 }
 check(q('.canvasTools').scrollWidth<=q('.canvasTools').clientWidth+1,'Hidden zoom controls');
}
window.setMotionEnvironment({active:true,lowPower:false});
show();await tick();fit();
const initial=layout(),factor=ui.factor;
const namePixels=parseFloat(getComputedStyle(member(0).el.querySelector('.identity b')).fontSize)*factor;
check(namePixels>=10,'Names unreadable at fit');
for(const selector of ['#sidebar','#feedInfo [data-act="fold"]','#sidebar','#feedInfo [data-act="fold"]']){
 q(selector).click();await tick();fit();
}
check(layout()===initial,'Restoring the window changed the layout');
const run={id:'crew',mode:'auto',leader:chief.id,stage:'work',status:'running',total:18,done:1,
 text:'分组复核',participants:Object.fromEntries(team.bees.map(b=>[b.id,b])),
 steps:people.map((b,i)=>({id:'job-'+i,member:b.id,status:i<3?'running':'waiting',after:[],task:'复核'}))};
show({runs:[run],busy:true,swarming:true});fit();
check(document.querySelectorAll('#wires .step').length===16,'Lost assignment paths');
for(const path of document.querySelectorAll('#wires .step .route'))check(inside(path),'Clipped assignment');
show({bees:[chief,...people.map(b=>({...b,status:'running'}))]});
check(layout()===initial,'Status changes moved members');
const loops=()=>$('graph').getAnimations({subtree:true}).filter(a=>a.effect.getTiming().iterations===Infinity);
check(loops().length<=3&&!flights.frame,'Unbounded activity across the team');
show();
const zoom=q('[data-act="zoomIn"]');
member(0).el.querySelector('.face').click();
zoom.focus({preventScroll:true});zoom.click();zoom.click();
check(document.activeElement===zoom&&ui.factor>factor,'Repeated zoom lost keyboard focus');
check(ui.selected===people[0].id&&inside(member(0).el),'Toolbar zoom clipped the selected member');
q('#feedInfo [data-act="unselect"]').click();
const rect=view.getBoundingClientRect(),cursor=[rect.left+rect.width*.4,rect.top+rect.height*.5];
const world=worldPoint(...cursor);
zoomAt({clientX:cursor[0],clientY:cursor[1]},1.25);
check(worldPoint(...cursor).every((v,i)=>Math.abs(v-world[i])<.1),'Cursor anchor moved');
q('[data-act="resetZoom"]').click();
member(0).el.querySelector('.face').focus({preventScroll:true});
check(inside(member(0).el)&&ui.factor===1&&!view.scrollLeft&&!view.scrollTop,'Keyboard target off screen');
const last=member(15).el.querySelector('.nodeMenu');
last.focus({preventScroll:true});
check(inside(last)&&document.activeElement===last,'Could not reach far menu');
show({busy:true});
check(document.activeElement===member(15).el.querySelector('.nodeMenu'),'Lost focus on refresh');
show();
q('[data-act="fit"]').click();fit();
const fixed=point(member(15)),id=people[0].id;
const positions={[id]:[17000,-23000],folder:[-9000,10000]};
show({positions});fit();
check(point(member(0)).join()===fixed.join(),'Legacy layout lost sibling order or forged a new layer');
const pinned=layout();
show({positions});check(layout()===pinned,'Unstable conflict resolution');
const press=(el,key)=>el.dispatchEvent(new KeyboardEvent('keydown',{key,bubbles:true,cancelable:true}));
press(member(0).el.querySelector('.face'),'ArrowUp');
check(document.activeElement===board.nodes.get(chief.id).el.querySelector('.face')&&!board.pending,'Vertical movement changed a manager');
press(member(0).el.querySelector('.face'),'ArrowLeft');
const order=structuredClone(board.points),moved=layout();
show({positions});
check(layout()===moved&&member(0).x<fixed[0]&&member(0).y===fixed[1],'Stale layout overwrote horizontal sorting');
show({positions:order});
check(!board.pending,'No move receipt');
q('[data-act="arrange"]').click();show();fit();
check(layout()===initial,'Arrange did not restore the overview');
q('[data-act="undo"]').click();
show({positions:order});fit();
check(layout()===moved,'Undo dropped the saved layout');
const child={id:'child',slot:'native-slot',name:'Subagent1',owner:people[2].id,status:'done'};
show({children:[child]});fit(19);
member(2).el.querySelector('.foldChild').click();fit();
check(!board.nodes.has(child.slot),'Collapsed child still occupies a slot');
// Router is a peer of the other direct reports. Temporary helpers and native
// requests share their owner's branch, but have distinct labels and activity.
const router={...worker,id:'dispatch',name:'Router1',role:'router',parent:'',status:'running',write:true};
const request={...child,owner:worker.id,status:'waiting',text:'正在执行'};
const helper={id:'temporary',slot:'temporary-slot',owner:worker.id,parent:'',managed:true,
 name:'Subagent2',status:'waiting',review:'pending',text:'等待启动',provider:'codex',run:'test',step:'worker'};
const dispatch=(bees=[...original.bees,router])=>show({bees,children:[request,helper]});
const agentCard=c=>board.nodes.get(c.slot).el;
const hasRole=(el,role)=>{
 const label=el.querySelector('.roleName');
 return label.textContent===role&&label.getBoundingClientRect().width>0&&inside(label);
};
show({bees:[...original.bees,router]});fit(6);
const dispatchNode=board.nodes.get(router.id),dispatchFace=dispatchNode.el.querySelector('.face');
check(dispatchNode.parent===chief.id&&hasRole(dispatchNode.el,'Router')&&
 dispatchFace.title.includes('自动派工')&&!dispatchFace.title.includes('可提交文件改动'),'Incorrect dispatch role');
check(dispatchNode.el.querySelector('.nodeMenu')&&!dispatchNode.el.querySelector('.nodePlus')&&
 dispatchFace.dataset.act==='select'&&dispatchNode.movable,'Router actions or ordering changed');
dispatch();fit(8);
check(hasRole(agentCard(request),'原生')&&agentCard(request).querySelector('.condition.waiting')&&
 !agentCard(request).querySelector('.flying')&&!agentCard(request).textContent.includes(request.text),'Native request reported execution');
check(hasRole(agentCard(helper),'工作台')&&agentCard(helper).querySelector('[data-act="child"][data-id="1"]')&&
 !agentCard(helper).querySelector('.nodeActions'),'Temporary agent lost its identity or detail action');
for(const [status,text,review] of [['waiting','等待启动','pending'],['running','正在执行','pending'],
 ['done','待上级核验','pending'],['done','上级已核验','approved'],['done','上级退回','rejected'],
 ['stopped','已停止','blocked'],['done','核验已中断','blocked'],['error','子任务未完成','blocked']]){
 Object.assign(helper,{status,text,review});dispatch();
 const el=agentCard(helper),condition=el.querySelector('.condition');
 check(condition.textContent===text&&condition.getBoundingClientRect().width>0&&inside(condition)&&
       condition.scrollWidth<=condition.clientWidth+1&&
       el.querySelector('.face').getAttribute('aria-label').includes(text),'Missing temporary status '+text);
 check(!!el.querySelector('.flying')===(status==='running')&&!!el.querySelector('.finished')===(review==='approved'),'Incorrect temporary outcome '+text);
}
dispatch([chief,worker,...people.slice(3),reviewer,router]);fit(20);
check(hasRole(agentCard(helper),'工作台')&&hasRole(agentCard(request),'原生')&&hasRole(dispatchNode.el,'Router'),'Large team hid agent labels');
board.nodes.get(worker.id).el.querySelector('.foldChild').click();fit(18);
check(!board.nodes.has(helper.slot)&&!board.nodes.has(request.slot),'Fold retained temporary agents');
board.nodes.get(worker.id).el.querySelector('.foldChild').click();fit(20);
dispatch([chief,worker,{...reviewer,parent:router.id},{...router,parent:worker.id}]);
check(board.nodes.get(router.id).parent===chief.id&&!board.nodes.get(router.id).children.length&&
 board.nodes.get(reviewer.id).parent===chief.id,'A stale relationship gave Router a permanent child');
// An optional independent reviewer sits beside the other reports. Their
// precheck is a receipt, not an extra manager or a direct route to disk.
const [boss,author,reviewer2,manager]=structuredClone(original.bees);
author.parent=manager.id;
const roster=[boss,author,reviewer2,manager];
const draft='不应展示的候选稿';
Object.assign(author,{flowId:run.id,summary:draft,write:true});
const approval={supervisor:boss.id,parents:{[author.id]:manager.id,[manager.id]:boss.id,[reviewer2.id]:boss.id},
 status:'reviewing',edges:[
 {source:author.id,target:reviewer2.id,status:'approved',step:'独立复核'},
 {source:author.id,target:manager.id,status:'approved',step:'上级审批'},
 {source:manager.id,target:boss.id,status:'reviewing',step:'上级审批'},
 {source:boss.id,target:'folder',status:'pending',step:'写入项目'}]};
const review=(status='running')=>show({bees:roster,busy:status==='running',swarming:status==='running',
 runs:[{...run,status,stage:'approval',steps:[],approval}]});
const gate=()=>{
 check(!$('wires').textContent.trim()&&q('#wires .publish .pointer').getAttribute('d'),'Missing or labelled approval arrow');
 return q('#cast .hubFace').getAttribute('aria-description');
};
const write=source=>flightCurve({source,target:'folder',actor:author.id,kind:'write'});
review();fit(5);
check(board.nodes.get(author.id).el.querySelector('.face').getAttribute('aria-label').includes('可提交文件改动'),'Missing proposal permission');
check(gate()==='终审中'&&board.nodes.get(author.id).el.textContent.includes('已通过'),'Missing review receipt');
check(!board.links.has(author.id+'/'+reviewer2.id+'/step'),'Independent review forged a manager');
check(!$('cast').innerHTML.includes(draft),'Candidate leaked into the accessible name');
check(!write(author.id).path&&!write(boss.id).path,'A pending write animated a shortcut');
approval.status='rejected';approval.reason='<img id="unsafe">';
review();check(gate()==='驳回未写入'&&!$('unsafe'),'Rejected batch claimed a write');
approval.status='blocked';review();check(gate()==='写入受阻','Blocked batch lost');
approval.status='approved';review();check(gate()==='批准待写入','Approval alone claimed a write');
approval.textOnly=true;review();check(gate()==='本轮不写入','Text delivery claimed a file change');
approval.textOnly=false;approval.status='published';approval.edges.at(-2).status='approved';approval.edges.at(-1).status='published';
review('done');check(gate()==='已写入','Missing final file receipt');
check(write(boss.id).path===q('#wires .publish .route').getAttribute('d')&&!write(author.id).path&&
 write(author.id).at(1)[0]===board.nodes.get(author.id).x,'An author bypassed the supervisor during publication');
author.parent='';review();check(!gate(),'Stale receipt survived a change of manager');
window.receive(structuredClone(original));
check(!$('graph').classList.contains('team')&&board.nodes.size===5,'Small team retained the overview');
show();await tick();fit();
return {width:innerWidth,members:17,fit:Math.round(factor*100),namePixels:namePixels.toFixed(1),
 focus:true,zoom:true,positions:true,fold:true,approval:true,router:true,managed:true};
