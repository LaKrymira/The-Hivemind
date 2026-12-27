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
   check(inside(face.querySelector('.condition'))&&inside(face.querySelector('.sprite')),'Clipped status or portrait');
   check(document.elementFromPoint(a.left+a.width/2,a.top+a.height/2)?.closest('[data-node]')===n.el,'Unreachable '+n.key);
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
const fixed=point(member(1)),id=people[0].id;
const positions={[id]:fixed};
show({positions});fit();
check(point(member(0)).join()===fixed.join(),'Saved position was ignored');
const pinned=layout();
show({positions});check(layout()===pinned,'Unstable conflict resolution');
member(0).el.querySelector('.face').dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowDown',bubbles:true}));
show({positions});
check(member(0).y===fixed[1]+6,'Stale layout overwrote a move');
show({positions:{[id]:[fixed[0],fixed[1]+6]}});
check(!board.pending,'No move receipt');
q('[data-act="arrange"]').click();show();fit();
check(layout()===initial,'Arrange did not restore the overview');
q('[data-act="undo"]').click();
show({positions:{[id]:[fixed[0],fixed[1]+6]}});fit();
check(member(0).y===fixed[1]+6,'Undo dropped the saved layout');
const child={id:'child',slot:'native-slot',name:'Subagent1',owner:people[2].id,status:'done'};
show({children:[child]});fit(19);
member(2).el.querySelector('.foldChild').click();fit();
check(!board.nodes.has(child.slot),'Collapsed child still occupies a slot');
window.receive(structuredClone(original));
check(!$('graph').classList.contains('team')&&board.nodes.size===5,'Small team retained the overview');
show();await tick();fit();
return {width:innerWidth,members:17,fit:Math.round(factor*100),namePixels:namePixels.toFixed(1),
 focus:true,zoom:true,positions:true,fold:true};
