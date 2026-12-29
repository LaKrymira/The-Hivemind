'use strict';
// World coordinates stay independent of zoom and the native window's position.
const board={
 nodes:new Map(), links:new Map(), auto:new Map(), points:{}, pending:null,
 history:[], bounds:null, gesture:null, frame:0, ghost:null, modelKey:'', spotlight:'',
 tree:null, restoringFocus:false,
};
const reducedMotion=matchMedia('(prefers-reduced-motion:reduce)');
const clamp=(value,min,max)=>Math.max(min,Math.min(max,value));
const rounded=value=>Math.round(value*100)/100;
const insideWorld=val=>rounded(clamp(val,-24000,24000));
const stationSlot=c=>c.slot||('local-child-'+S.children.indexOf(c));
function resetBoard(){
 stopGesture(true);
 clearFlights();
 for(const n of board.nodes.values())n.el.remove();
 $('wires').replaceChildren();
 board.nodes.clear();board.links.clear();board.auto.clear();board.history=[];
 board.tree=null;
 board.pending=null;board.bounds=null;board.modelKey='';board.points={};board.spotlight='';
 ui.fit=true;ui.scale=1;ui.x=ui.y=0;ui.hidePanel=false;
}
function absorbPositions(data){
 const incoming=data.positions||{};
 if(board.pending){
  // Ignore older state packets while a position is in transit.
  if(!Object.keys(board.pending).every(k=>JSON.stringify(incoming[k]||null)===JSON.stringify(board.pending[k]))){
    return;
  }
  board.pending=null;
 }
 board.points={...incoming};
}
function commitPositions(changes,reset=false,remember=true){
 if(!S.root)return;
 if(remember){
  board.history.push({...board.points});
  if(board.history.length>50)board.history.shift();
 }
 const target=reset?{}:{...board.points};
 for(const [k,p] of Object.entries(changes))if(p)target[k]=p;else delete target[k];
 const need=reset?Object.fromEntries(Object.keys({...board.points,...board.pending}).map(k=>[k,null])):{...board.pending};
 board.pending=Object.assign(need,changes);board.points=target;
 post('layout',{points:changes,reset});
}
function undoMove(){
 if(!board.history.length||!S.root)return;
 const eligible=new Set(['folder',...S.bees.map(b=>b.id),...S.children.map(stationSlot)]);
 const old=Object.fromEntries(Object.entries(board.history.pop()).filter(([k])=>eligible.has(k)));
 commitPositions(old,true,false);
 graph();
}
function arrangeBoard(){
 if(!S.root)return;
 if(Object.keys(board.points).length)commitPositions({},true);
 board.auto.clear();board.modelKey='';
 ui.fit=true;ui.x=ui.y=0;graph();
}
function worldPoint(x,y){
 const r=$('view').getBoundingClientRect();
 return [insideWorld((x-r.left-ui.ox)/ui.factor),insideWorld((y-r.top-ui.oy)/ui.factor)];
}
function vacant(point,taken,small=false,size=stationSize('',small)){
 const fits=([x,y])=>!taken.some(o=>Math.abs(x-o.x)<(size.w+o.w)/2+10
                            &&Math.abs(y-o.y)<(size.h+o.h)/2+12);
 if(fits(point))return point;
 // Search short rings first and keep each branch near its parent.
 const [px,py]=point;
 for(let ring=1;ring<=20;ring++){
  for(let j=0;j<ring*8;j++){
   const a=j*Math.PI/(4*ring)+(py>0?Math.PI/2:-Math.PI/2);
   const candidate=[insideWorld(px+Math.round(230*ring*Math.cos(a))),
                    insideWorld(py+Math.round((small?149:182)*ring*Math.sin(a)))];
   if(fits(candidate))return candidate;
  }
 }
 return point;
}
const labelUnits=value=>Array.from(value||'').reduce((n,c)=>n+(c.charCodeAt(0)<128?1:2),0);
function stationSize(name,small=false){
 const units=labelUnits(name),wide=units>(small?12:14);
 return {wide,w:wide?(small?214:240):(small?172:192),h:(small?112:154)+(units>22?22:0)};
}
const approvalWords={
 pending:'待审批',reviewing:'审批中',approved:'已通过',rejected:'未通过',blocked:'已阻止',published:'已写入'
};
const precheckWords={pending:'待复核',reviewing:'复核中',approved:'复核通过',rejected:'已驳回',blocked:'复核受阻'};
const finalWords={
 pending:'等待审批',reviewing:'逐级复核中',approved:'批准待写入',rejected:'驳回未写入',blocked:'写入受阻',published:'已写入'
};
// Only receipts from the current hierarchy can colour the tree. Historic
// transfers and execution dependencies remain available in the activity log.
function reviewReceipts(nodes,chief){
 const run=S.runs[0];
 const review=S.pipeline?.approval||(!S.pipeline||S.pipeline.id===run?.id?run?.approval:null);
 if(!review||review.supervisor!==chief.key)return;
 const matches=(source,target)=>nodes.get(source)?.parent===target&&!!target;
 const edges=Array.isArray(review.edges)?review.edges:[];
 for(const [id,owner] of Object.entries(review.parents||{})){
  if(id!==chief.key&&!matches(id,owner||chief.key))return;
 }
 for(const edge of edges){
  if(edge.step==='独立复核'){
   if(!nodes.has(edge.source)||nodes.get(edge.target)?.b?.role!=='review')return;
  }else if(!matches(edge.source,edge.target))return;
 }
 for(const edge of edges){
  if(!Object.hasOwn(approvalWords,edge.status))continue;
  if(edge.step==='独立复核'){
   // A separate precheck counts as a decision, never as a change of manager.
   const reviewer=nodes.get(edge.target);
   reviewer.precheck=edge;
  }else if(edge.target!=='folder')nodes.get(edge.source).receipt=edge;
 }
 const status=review.status,gate=edges.find(e=>e.target==='folder');
 if(!Object.hasOwn(finalWords,status))return;
 if(status==='published'&&(review.textOnly||gate?.status!=='published'))return;
 let label=finalWords[status];
 if(status==='reviewing'&&edges.some(e=>e.target===chief.key&&e.status==='reviewing'))label='终审中';
 if(review.textOnly)label='本轮不写入';
 chief.receipt={status,label,reason:review.reason,textOnly:review.textOnly};
}
const rankOf=(index,count)=>insideWorld((index-(count-1)/2)*200);
function nodePlan(){
 const folder={key:'folder',hub:true,children:[]};
 const nodes=new Map([['folder',folder]]),boss=supervisor();
 for(const b of S.bees){
  // The dispatch role is a direct report and cannot own permanent members.
  const direct=b.role==='router'||!b.parent||find(b.parent)?.role==='router';
  const parent=b===boss?'folder':direct?boss?.id:b.parent;
  nodes.set(b.id,{key:b.id,b,parent,children:[]});
 }
 for(const b of S.children){
  const parent=!b.managed&&b.parent&&S.children.find(c=>!c.managed&&c.owner===b.owner&&c.id===b.parent);
  const key=stationSlot(b);
  nodes.set(key,{key,b,parent:parent?stationSlot(parent):b.owner,agent:b.managed?'managed':'native',children:[]});
 }
 for(const n of nodes.values())if(!n.hub)nodes.get(n.parent)?.children.push(n);
 const chief=nodes.get(boss?.id);
 if(chief)reviewReceipts(nodes,chief);
 const links=[],list=[folder];
 // Saved x coordinates are sibling ordering hints, never approvals. Ignore
 // old free-canvas y values so every edge still joins the real two people.
 function visit(n,depth){
  n.depth=depth;n.small=depth>1||!!n.agent;
  n.wide=labelUnits(n.b.name)>14;
  n.ownerName=nodes.get(n.parent)?.b?.name;
  list.push(n);links.push([n.key,n.parent,depth?'step':'publish']);
  const optional=c=>depth>0||c.agent;
  n.count=n.children.filter(optional).length;
  if(ui.childClosed.has(n.key))n.children=n.children.filter(c=>!optional(c));
  const children=n.children;
  children.forEach((c,i)=>{
   c.rank=(board.points[c.key]||board.auto.get(c.key))?.[0]??rankOf(i,children.length);
  });
  children.sort((a,b)=>a.rank-b.rank);
  for(const child of children)visit(child,depth+1);
 }
 if(chief)visit(chief,0);
 const compact=list.length>=7||list.some(n=>n.depth>1);
 const tree={chief,folder,list,compact};
 const v=$('view');
 arrangeTree(tree,v.clientWidth,v.clientHeight,(!ui.fit||board.gesture)&&board.tree?.wrap);
 board.tree=tree;
 return {list,links};
}
// A column contains a whole subtree or a stack of siblings sharing a side
// rail. No card in a stack is an approver for the card below it.
function arrangeTree(tree,w,h,keep){
 const {chief,folder,list,compact}=tree;
 tree.view=[w,h].join('/');
 if(!chief){
  Object.assign(folder,{x:0,y:0,w:224,h:146});return;
 }
 const gap=compact?36:52,levelGap=compact?52:65,rowGap=14;
 const long=labelUnits(pathName(S.root))>20;
 for(const n of list){
  if(n.hub){n.w=compact?270:long?248:198;n.h=compact?90:136}
  else if(compact){n.w=n===chief?302:224;n.h=n===chief?90:72}
  else {n.w=n.wide?256:222;n.h=144}
 }
 // Measure from the leaves up. Keep all direct reports of a given depth in
 // the same band, even when one branch has many more leaves than the next.
 function measure(wrap){
  const heights=[];
  for(let i=list.length-1;i>0;i--){
   const n=list[i],cols=[],kids=n.children;
   for(let k=0;k<kids.length;){
    if(kids[k].children.length){cols.push([kids[k++]]);continue}
    const start=k;
    while(k<kids.length&&!kids[k].children.length)k++;
    const count=Math.ceil((k-start)/wrap),offset=cols.length;
    for(let j=0;j<count;j++)cols.push([]);
    for(let j=start;j<k;j++)cols[offset+(j-start)%count].push(kids[j]);
   }
   n.cols=cols;
   n.span=Math.max(n.w,cols.reduce((sum,col)=>sum+col[0].span+gap,-gap));
   const rows=cols.reduce((r,col)=>Math.max(r,col.length),1);
   if(kids.length){
    const dh=kids[0].h;
    heights[n.depth+1]=Math.max(heights[n.depth+1]||0,rows*dh+(rows-1)*rowGap);
   }
  }
  const head=Math.max(chief.h,folder.h);
  heights[0]=head;
  const total=heights.reduce((sum,value)=>sum+value+levelGap,-levelGap);
  folder.x=(chief.w+folder.w)/2+(compact?205:94);
  const right=Math.max(chief.span/2,folder.x+folder.w/2);
  const score=Math.min((w-14)/(chief.span/2+right+28),(h-6)/(total+14));
  return {score,total,heights};
 }
 let wrap=keep||1;
 if(compact&&!keep){
  let best=0;
  for(let rows=1;rows<=Math.min(12,list.length-2);rows++){
   const {score}=measure(rows);
   if(score>best){best=score;wrap=rows}
  }
 }
 const {total,heights}=measure(wrap);
 tree.wrap=wrap;
 const top=[-total/2];
 for(const height of heights)top.push(top.at(-1)+height+levelGap);
 chief.x=0;chief.y=folder.y=top[0]+heights[0]/2;
 for(const n of list.slice(1)){
  if(!n.cols.length)continue;
  let left=n.x-(n.cols.reduce((sum,col)=>sum+col[0].span+gap,-gap))/2;
  for(const col of n.cols){
   const width=col[0].span;
   col.forEach((child,row)=>{
    child.x=left+width/2;
    child.y=top[child.depth]+child.h/2+row*(child.h+rowGap);
    child.rail=col.length>1;
    child.fork=top[child.depth]-levelGap/2;
   });
   left+=width+gap;
  }
  for(const child of n.children)child.movable=n.children.some(other=>other!==child&&other.y===child.y);
 }
 const d=board.gesture;
 if(d?.moved&&d.key){
  const current=list.find(n=>n.key===d.key);
  if(current?.parent===d.parent)current.x=d.point[0];
 }
}
function folderPixel(){
 // Hand-drawn open folder, stacked paper and a small honeycomb emblem.
 return `<svg class="folderPixel" viewBox="0 0 44 37" shape-rendering="crispEdges" aria-hidden="true">
  <path fill="#493239" d="M3 7h1V6h12v1h2v2h18v1h2v2h1v4h3v1h1v5h-1v4h-1v4h-1v3h-2v1H5v-1H3v-2H2V8h1z"/>
  <path fill="#efa133" d="M4 8h11v1h2v2h18v1h2v13H5V10H4z"/><path fill="#ffd966" d="M4 8h11v1h2v2h13v1H7v15H4z"/>
  <path fill="#6b4450" d="M8 6h6V3h16v1h2v2h2v2h1v11H8z"/><path fill="#d0d2e1" d="M9 7h21v12H9z"/>
  <path fill="#fffdf3" d="M15 4h14v4h5v11H15z"/><path fill="#c6cbdf" d="M30 5h1v2h2v1h-3z"/>
  <path fill="#ababc7" d="M18 8h7v1h-7zm0 3h13v1H18zm0 3h8v1h-8z"/>
  <path fill="#493239" d="M6 15h16v1h2v1h17v3H5v11H4V19h1v-3h1z"/>
  <path fill="#e89524" d="M7 17h14v1h2v1h18v3h-1v4h-1v4h-1v2H6v-2H5v-5h1v-5h1z"/>
  <path fill="#ffc74a" d="M7 17h14v1h2v1h18v2h-1v3h-1v4h-1v2H6v-5h1z"/>
  <path fill="#ffeb8d" d="M7 17h14v1h2v1h18v1H22v-1H8v4H7z"/>
  <path fill="#fff3b5" d="M20 23h2v-1h3v1h2v5h-2v1h-3v-1h-2z"/><path fill="#efa12b" d="M22 24h3v3h-3z"/>
  <path fill="#ffefb2" d="M9 27h1v2H9zm2 0h1v2h-1z"/>
 </svg>`;
}
function station(n){
 if(n.hub){
  const name=S.root?pathName(S.root):'新建或打开工作间';
  const dated=labelUnits(name)>26&&name.match(/^(.+)([_-]\d{8})$/u);
  const label=dated?h(dated[1])+'<span class="hubDate">'+h(dated[2])+'</span>':h(name);
  const verdict=board.tree?.chief?.receipt?.label;
  return `<button data-act="${S.root?'workspace':'folders'}" class="face hubFace" title="${h(S.root||'新建或打开工作间')}"${verdict?' aria-description="'+h(verdict)+'"':''}>
  <span class="folderArt">${folderPixel()}</span><span class="hubName">${label}</span>
  <span class="hubStatus">${dot(S.fs?'done':'waiting')}${!S.root?'尚未共享':S.fsPending?'正在连接文件事件':S.fs?'共享文件夹':'文件监测未连接'}</span></button>`;
 }
 const {b,agent}=n;
 const managed=agent==='managed',router=b.role==='router';
 const owner=agent?find(b.owner):b;
 const id=agent?S.children.indexOf(b):b.id;
 const s=activityOf(b);
 const role=managed?'工作台':agent?'原生':router?'Router':roles[b.role];
 const visitor=agent?'Subagent · '+title(b.owner):router?'自动派工':provider(b);
 const write=!agent&&!router&&b.write;
 const childTotal=n.count||0;
 const decision=n.receipt||n.precheck;
 const verdict=decision?.label||(n.receipt?approvalWords:precheckWords)[decision?.status];
 const relation=b.role==='king'?'主管终审后写入共享文件夹':
                (router?'直属主管':managed?'上级核验':agent?'上级':'上级审批')+' · '+n.ownerName;
 const reviewing=b.flowId&&S.runs.some(r=>r.id===b.flowId&&r.approval);
 // Managed status text is a short engine-generated receipt. A native request's
 // text is arbitrary input, so only its actual activity belongs on the card.
 const statusText=managed?b.text||states[b.status]||s.text:s.text;
 const titleText=[b.name,role,visitor,router?provider(b):'',relation,n.precheck?.step,verdict,decision?.reason,agent?'':labelOf(b),statusText,
                  managed?'':lastOutcome(b),write?'可提交文件改动':'',reviewing?'':b.summary].filter(Boolean).join(' · ');
 const sleep=s.kind==='sleep', hasResult=b.status==='done'&&sleep&&(!managed||b.review==='approved');
 const style=agent?(owner?.style??0):b.role==='king'?-1:b.style;
 const icon=managed&&sleep?dot(b.review==='approved'?'done':b.review==='pending'?'waiting':''):
            sleep?ico('sleep',11):s.kind==='error'?ico('failed',12):dot(s.kind);
 return `<button class="face" data-act="${agent?'child':'select'}" data-id="${h(id)}" ${n.movable?'data-move':''} title="${h(titleText)}" aria-label="${h(titleText)}">
   <span class="perch">
    <span class="halo"></span>
    <span class="sprite">${bee(style,s.kind)}</span>
    ${sleep?'<span class="zzz" aria-hidden="true">z<sup>Z</sup></span>':s.kind==='running'?'<span class="spark"></span>':''}
    ${hasResult?`<span class="finished" title="${managed?'上级已核验':'上一轮已完成'}">${ico('check',11)}</span>`:''}
   </span>
   <span class="plate">
     <span class="identity"><b>${h(b.name)}</b><span class="condition ${s.kind}">${icon}${h(statusText)}</span></span>
     ${verdict&&b.role!=='king'?`<span class="reviewNote">${h(verdict)}</span>`:''}
     <span class="job"><span class="roleName">${h(role)}</span><i></i>${!agent?badge(owner,13):''}<span class="clip">${h(visitor)}</span>${write?ico('edit',11):b.observing?ico('broadcast',12):''}</span>
   </span>
  </button>
  ${!agent?`<div class="nodeActions">
   ${router?'':btn('sub',ico('plus',15),b.id,'icon nodePlus','给 '+b.name+' 添加 Subagent',S.busy||S.configuring)}
   ${ib('beeMenu','dots','成员操作',b.id,'nodeMenu',15)}</div>`:''}
  ${childTotal?btn('foldChild',ico('branch',12)+childTotal+ico(ui.childClosed.has(n.key)?'chevron':'fold',11),n.key,'foldChild',(ui.childClosed.has(n.key)?'展开':'收起')+'Subagent'):''}`;
}
function graph(){
 if(!$('view').clientWidth)return;
 const {list,links}=nodePlan();
 // A state packet can arrive mid-gesture or between replay steps.
 const drag=board.gesture,replay=flights.replay,step=replay?.items[replay.index];
 const keys=new Set(list.map(n=>n.key));
 for(const [key,node] of board.nodes){
  if(!keys.has(key)){node.el.remove();board.nodes.delete(key)}
 }
 for(const n of list){
   let el=board.nodes.get(n.key)?.el;
   if(!el){
    el=document.createElement('div');el.dataset.node=n.key;
    const phase=Array.from(n.key).reduce((v,k)=>(v*31+k.charCodeAt(0))%431,0);
    el.style.setProperty('--beeDelay',(-phase/100).toFixed(2)+'s');
    $('cast').append(el);
   }
   n.el=el;
   el.dataset.depth=n.hub?'folder':n.depth;
   el.dataset.parent=n.parent||'';
   const b=n.b,role=n.agent?find(b.owner)?.role:b?.role;
   el.dataset.review=n.agent==='managed'?b.review||'':n.receipt?.status||n.precheck?.status||'';
   el.style.width=n.w+'px';el.style.height=n.h+'px';
   const act=b?activityOf(b).kind:'';
   el.style.setProperty('--tint',roleColors[role]||roleColors.king);
   const cls=['station',n.hub?'hub':n.small?'smallCard':'card',n.agent,n.wide?'wideName':'',role||'',act,
              n.key===ui.selected?'chosen':'',drag?.key===n.key&&drag.moved?'moving':'',
              drag?.target===n.key&&drag.key!==n.key&&drag.parent===n.parent?'swapTarget':'',
              step?.source===n.key||step?.target===n.key?'onTrack':''].filter(Boolean).join(' ');
   if(el.className!==cls)el.className=cls;
   if(!n.small&&!n.hub)el.dataset.card=n.key;
   else delete el.dataset.card;
   // Keep the same element and focus across engine events. Tokens never rebuild a sprite.
   const markup=station(n);
   if(el._markup!==markup){
     const action=el.contains(document.activeElement)?document.activeElement?.dataset.act:null;
     el.innerHTML=markup;el._markup=markup;
     if(action){
      board.restoringFocus=true;
      (el.querySelector('[data-act="'+action+'"]:enabled')||el.querySelector('.face')).focus({preventScroll:true});
      board.restoringFocus=false;
     }
   }
   board.nodes.set(n.key,n);
   placeNode(n);
 }
 const wanted=new Set();
 for(const [a,b,kind] of links){
  const key=[a,b,kind].join('/');
  wanted.add(key);
  if(!board.links.has(key)){
    const el=document.createElementNS('http://www.w3.org/2000/svg','g');
    el.innerHTML='<path class="route"/><path class="pointer"/>';
    $('wires').append(el);
    board.links.set(key,{a,b,kind,el});
  }
 }
 for(const [key,link] of board.links){
   if(!wanted.has(key)){link.el.remove();board.links.delete(key)}
 }
 updateLinks();
 const model=[...keys].join('|');
 if(!board.gesture&&model!==board.modelKey&&ui.justAdded){ui.fit=true;ui.x=ui.y=0;ui.justAdded=false}
 board.modelKey=model;
 positionGraph();
 if(board.spotlight){
   const node=board.nodes.get(board.spotlight);
   if(node){revealNode(node);board.spotlight=''}
 }
}
function placeNode(n){
 n.el.style.transform=`translate3d(${n.x}px,${n.y}px,0) translate(-50%,-50%)`;
}


// Draw an upward return path for each child. The only permanent path into
// the directory starts at the supervisor. A replay uses the recorded order.
function course(n,m,kind){
 const reverse=m.parent===n.key;
 const [child,parent]=reverse?[m,n]:[n,m];
 const linked=child.parent===parent.key;
 if(kind==='access'&&m.hub&&(!linked||n.receipt&&n.receipt.status!=='published')){
  // The activity log may contain an older direct write. Keep its receipt at
  // the actor, without animating a shortcut into the shared directory.
  return {path:'',at:t=>[n.x,n.y-n.h/2+22*t]};
 }
 let points;
 if(!linked){
  // Historical reads, peer messages and old writes have no approval edge.
  points=[[n.x,n.y-22],[m.x,m.y-22]];
 }else if(parent.hub){
  const compact=board.tree.compact,y=child.y-(compact?0:28);
  points=[[child.x+(compact?child.w/2+5:65),y],[parent.x-(compact?parent.w/2+8:58),y]];
 }else{
  const x=child.x-(child.rail?child.w/2+18:0);
  const y=child.rail?child.y:child.y-child.h/2-3;
  points=[[x,y],[x,child.fork],[parent.x,child.fork],[parent.x,parent.y+parent.h/2+7]];
  if(child.rail)points.unshift([child.x-child.w/2-2,y]);
 }
 if(reverse)points.reverse();
 const path=linked?'M'+points.map(p=>p.join(' ')).join(' L'):'';
 const lengths=points.slice(1).map(([x,y],i)=>Math.hypot(x-points[i][0],y-points[i][1]));
 const total=lengths.reduce((sum,s)=>sum+s,0);
 return {path,points,at:t=>{
  let distance=total*t;
  for(let i=0;i<lengths.length;i++){
   if(lengths[i]&&distance<=lengths[i]){
    const [x,y]=points[i],[X,Y]=points[i+1];
    return [x+(X-x)*distance/lengths[i],y+(Y-y)*distance/lengths[i]];
   }
   distance-=lengths[i];
  }
  return points.at(-1);
 }};
}
function updateLinks(only=''){
 if(flights.still&&!flights.paused)for(const f of flights.active.values())paintFlight(f,.5);
 const route=new Set();
 for(let n=board.nodes.get(ui.selected);n&&!route.has(n.key);n=board.nodes.get(n.parent))route.add(n.key);
 for(const {a,b,kind,el} of board.links.values()){
  if(only&&a!==only&&b!==only)continue;
  const from=board.nodes.get(a),to=board.nodes.get(b);
  if(!from||!to)continue;
  const c=course(from,to),active=!to.hub&&working(from.b),picked=route.has(a);
  const state=from.receipt?.status||'';
  const key=[c.path,active,from.b.role,picked,state,!!from.receipt?.textOnly].join('|');
  if(el._shape===key)continue;
  el._shape=key;
  el.style.setProperty('--wire',roleColors[from.b.role]||'#947557');
  el.setAttribute('class',kind+(active?' active':'')+(picked?' picked':'')+(from.receipt?.textOnly?' textOnly':''));
  el.dataset.review=state;
  const [line,arrow]=el.children;
  line.setAttribute('d',c.path);
  const [x,y]=c.points.at(-1);
  if(to.hub){
   arrow.setAttribute('d',['blocked','rejected'].includes(state)?'M-3 -7 V7':'M-7 -5 L0 0 L-7 5');
  }else{
   // A short arrow at the foot distinguishes each report from its siblings.
   const [sx,sy]=c.points[0];
   const mark=` M${(from.rail?c.points[1][0]:sx)-4} ${sy-8} l4 -5 4 5`;
   arrow.setAttribute('d',`M${x-6} ${y+6} L${x} ${y} L${x+6} ${y+6}`+mark);
  }
  if(to.hub)arrow.setAttribute('transform',`translate(${x} ${y})`);
 }
}
function extents(){
 let left=Infinity,top=Infinity,right=-Infinity,bottom=-Infinity;
 for(const n of board.nodes.values()){
   const gap=board.tree?.chief?14:8;
   left=Math.min(left,n.x-n.w/2-gap);right=Math.max(right,n.x+n.w/2+gap);
   top=Math.min(top,n.y-n.h/2-6);bottom=Math.max(bottom,n.y+n.h/2+(n.count?16:3));
 }
 if(!isFinite(left))return {left:-100,right:100,top:-100,bottom:100};
 return {left,top,right,bottom};
}
function positionGraph(){
 const v=$('view'),w=v.clientWidth,h=v.clientHeight;
 if(!w||!h)return;
 const tree=board.tree;
 if(tree?.chief&&ui.fit&&!board.gesture&&tree.view!==[w,h].join('/')){
  arrangeTree(tree,w,h);
  for(const n of tree.list){
   placeNode(n);
   n.el.querySelector('.face').toggleAttribute('data-move',!!n.movable);
  }
  updateLinks();
 }
 const bounds=board.bounds=extents();
 const {left,top,right,bottom}=bounds;
 const fit=Math.min(1.26,(w-12)/(right-left),(h-6)/(bottom-top));
 ui.factor=ui.fit?Math.max(.005,fit):clamp(ui.scale,.005,2.4);
 const f=ui.factor;
 const graph=$('graph');
 graph.classList.toggle('dense',f<.87);
 graph.classList.toggle('tree',!!tree?.chief);
 graph.classList.toggle('team',board.nodes.size>=9);
 graph.classList.toggle('compact',!!tree?.compact);
 graph.classList.toggle('overview',f<.84);
 graph.classList.toggle('miniMap',f<.59);
 graph.style.setProperty('--labelScale',clamp(1/f,1,2.8).toFixed(2));
 if(ui.fit){
  ui.x=-(left+right)*f/2;ui.y=-(bottom+top)*f/2;
 }else if(!board.gesture?.key){
  ui.x=clamp(ui.x,44-w/2-right*f,w/2-44-left*f);
  ui.y=clamp(ui.y,44-h/2-bottom*f,h/2-44-top*f);
 }
 ui.ox=w/2+ui.x;ui.oy=h/2+ui.y;
 graph.style.transform=`translate3d(${ui.ox}px,${ui.oy}px,0) scale(${f})`;
 const pattern=document.querySelector('.pattern');
 pattern.style.backgroundPosition=`${ui.ox%22}px ${ui.oy%22}px`;
 // Only change the reading. Replacing all four buttons on each keypress
 // loses keyboard focus and interrupts consecutive zoom operations.
 dom('zoom',ib('zoomOut','minus',onWindows()?'缩小画布 · Ctrl+-':'缩小')+btn('resetZoom','100%','','scale',onWindows()?'原始大小 · Ctrl+0':'原始大小')+ib('zoomIn','plus',onWindows()?'放大画布 · Ctrl++':'放大')+'<div class="vr"></div>'+ib('fit','expand','适应画布'));
 const scale=$('zoom').querySelector('.scale'),reading=Math.round(f*100)+'%';
 if(scale.textContent!==reading||!scale.hasAttribute('aria-description')){
  scale.textContent=reading;scale.setAttribute('aria-description','当前缩放 '+reading);
 }
 const arrange=$('arrange');
 const action=arrange.contains(document.activeElement)&&document.activeElement.dataset.act;
 dom('arrange',ib('arrange','grid','自动排列并适应画布')+(board.history.length?ib('undo','undo',onWindows()?'撤销上一次移动或排列 · Ctrl+Z':'撤销上一次移动或排列'):''));
 if(action&&!arrange.contains(document.activeElement)){
  (arrange.querySelector('[data-act="'+action+'"]')||arrange.firstElementChild).focus({preventScroll:true});
 }
}
function revealNode(n,focus=false){
 const rect=$('view').getBoundingClientRect(),x=n.x*ui.factor+ui.ox,y=n.y*ui.factor+ui.oy;
 const width=n.w+(focus?14:0),height=n.h+(focus?(n.count?32:10):0);
 if(Math.min(x,rect.width-x)<width/2*ui.factor||Math.min(y,rect.height-y)<height/2*ui.factor){
  ui.fit=false;ui.scale=Math.min(ui.factor,rect.width/width,rect.height/height);
  ui.x=-n.x*ui.scale;ui.y=-n.y*ui.scale;positionGraph();
 }
}
function manualCamera(){ui.fit=false;ui.scale=ui.factor||1}
function zoomBy(factor,x,y){
 if(board.gesture)return;
 const old=ui.factor||1, next=clamp(old*factor,.005,2.4);
 // Pointer gestures keep their world point. The toolbar follows a visible
 // selection, nudging it inward just enough to keep the label on screen.
 const n=x==null&&board.nodes.get(ui.selected),v=$('view');
 ui.fit=false;ui.scale=next;
 if(n&&Math.abs(n.x*old+ui.x)<v.clientWidth/2&&Math.abs(n.y*old+ui.y)<v.clientHeight/2){
  const mx=Math.max(0,(v.clientWidth-n.w*next)/2-5),my=Math.max(0,(v.clientHeight-n.h*next)/2-5);
  ui.x=clamp(n.x*old+ui.x,-mx,mx)-n.x*next;
  ui.y=clamp(n.y*old+ui.y,-my,my)-n.y*next;
 }else{
  x??=0;y??=0;
  ui.x=x+(ui.x-x)*next/old;ui.y=y+(ui.y-y)*next/old;
 }
 positionGraph();
}
function zoomAt(e,factor){
 const bounds=$('view').getBoundingClientRect();
 zoomBy(factor,e.clientX-bounds.left-bounds.width/2,e.clientY-bounds.top-bounds.height/2);
}
function siblingOrder(n,target,remember=true){
 const peers=board.nodes.get(n.parent)?.children;
 if(!peers||!target||target===n||target.parent!==n.parent||target.y!==n.y)return;
 const order=peers.slice(),from=order.indexOf(n),to=order.indexOf(target);
 if(from<0||to<0)return;
 order.splice(from,1);order.splice(to,0,n);
 const changes=Object.fromEntries(order.map((child,i)=>[child.key,[rankOf(i,order.length),0]]));
 if(S.root)commitPositions(changes,false,remember);
 else for(const [key,point] of Object.entries(changes))board.auto.set(key,point);
}
function drawGesture(){
 const drag=board.gesture;
 board.frame=0;
 if(!drag?.moved)return;
 if(!drag.key){
  ui.x=drag.startX+drag.dx;ui.y=drag.startY+drag.dy;positionGraph();return;
 }
 const n=board.nodes.get(drag.key);
 if(!n||n.parent!==drag.parent)return;
 n.x=drag.point[0];
 placeNode(n);updateLinks(drag.key);
 const nearest=drag.peers.reduce((best,item)=>Math.abs(item.x-n.x)<Math.abs(best.x-n.x)?item:best);
 if(drag.target!==nearest.key){
  board.nodes.get(drag.target)?.el.classList.remove('swapTarget');
  drag.target=nearest.key;
  if(drag.target!==drag.key)board.nodes.get(drag.target)?.el.classList.add('swapTarget');
 }
}
function stopGesture(cancel=false){
 const d=board.gesture;if(!d)return;
 if(board.frame){cancelAnimationFrame(board.frame);drawGesture()}
 board.gesture=null;
 const v=$('view');
 v.classList.remove('dragging');
 if(d.moved){
  skipClick=true;
  const current=board.nodes.get(d.key);
  if(!cancel&&current&&current.parent===d.parent)siblingOrder(current,board.nodes.get(d.target));
  if(cancel||d.key)Object.assign(ui,d.camera);
  graph();
 }
 if(v.hasPointerCapture?.(d.pointer))v.releasePointerCapture(d.pointer);
}
function moveGesture(e){
 const d=board.gesture;
 if(!d||d.pointer!==e.pointerId)return;
 d.dx=e.clientX-d.startClientX;d.dy=e.clientY-d.startClientY;
 if(!d.moved){
  if(Math.hypot(d.dx,d.dy)<4)return;
  d.moved=true;manualCamera();
  try{$('view').setPointerCapture(e.pointerId)}catch{}
  $('view').classList.add('dragging');
  board.nodes.get(d.key)?.el.classList.add('moving');
 }
 e.preventDefault();
 if(d.key)d.point=[clamp(d.initial[0]+d.dx/d.scale,d.peers[0].x,d.peers.at(-1).x),d.initial[1]];
 if(!board.frame)board.frame=requestAnimationFrame(drawGesture);
}
function keyboardMove(e){
 const target=e.target.closest('.face');
 if(!target||!e.key.startsWith('Arrow')||board.gesture||ui.dialog)return;
 const n=board.nodes.get(target.closest('[data-node]').dataset.node);
 if(!n)return;
 e.preventDefault();e.stopPropagation();
 const parent=board.nodes.get(n.parent);
 if(e.key==='ArrowUp'||e.key==='ArrowDown'||n.hub||n.b.role==='king'){
  const up=e.key==='ArrowUp'||e.key==='ArrowRight';
  const next=up?parent:n.hub?board.tree.chief:n.children[0];
  next?.el.querySelector('.face').focus({preventScroll:true});
  return;
 }
 const peers=parent.children.filter(c=>c.y===n.y);
 const index=peers.indexOf(n),step=e.shiftKey?peers.length:1;
 const other=peers[clamp(index+(e.key==='ArrowLeft'?-step:step),0,peers.length-1)];
 siblingOrder(n,other,!e.repeat);
 graph();revealNode(board.nodes.get(n.key));
}
function bindCanvas(){
 const v=$('view');
 v.setAttribute('aria-label','审批树。成果逐级提交上级审批，经 Supervisor 终审后写入共享文件夹。拖动同级成员或按左右键排序，上下键切换层级。');
 v.addEventListener('mousedown',e=>{if(onWindows()&&e.button===1)e.preventDefault()});
 v.addEventListener('pointerdown',e=>{
  const pan=onWindows()&&e.button===1;
  if(board.gesture||ui.dialog||e.button!==0&&!pan)return;
  const station=pan?null:e.target.closest('[data-node]');
  if(station&&!e.target.closest('[data-move]'))return;
  const key=station?.dataset.node||'',node=board.nodes.get(key);
  if(!pan&&e.target.closest('button')&&!key)return;
  const peers=node?board.nodes.get(node.parent).children.filter(n=>n.y===node.y).map(n=>({key:n.key,x:n.x})):[];
  board.gesture={key,parent:node?.parent,peers,pointer:e.pointerId,initial:node?[node.x,node.y]:null,moved:false,
   startClientX:e.clientX,startClientY:e.clientY,startX:ui.x,startY:ui.y,scale:ui.factor,
   camera:{x:ui.x,y:ui.y,scale:ui.scale,fit:ui.fit}};
 });
 document.addEventListener('pointermove',moveGesture);
 document.addEventListener('pointerup',e=>{
  if(board.gesture?.pointer!==e.pointerId)return;
  if(board.gesture.moved)moveGesture(e);
  stopGesture();
 });
 const lost=e=>{if(board.gesture?.pointer===e.pointerId)stopGesture(true)};
 v.addEventListener('lostpointercapture',lost);document.addEventListener('pointercancel',lost);
 window.addEventListener('blur',()=>stopGesture(true));
 v.addEventListener('keydown',keyboardMove);
 v.addEventListener('focusin',e=>{
  if(board.gesture||board.restoringFocus)return;
  const node=board.nodes.get(e.target.closest('[data-node]')?.dataset.node);
  if(node)revealNode(node,true);
 });
 v.addEventListener('wheel',e=>{
  e.preventDefault();
  if(board.gesture)return;
  if(onWindows()){
   // Normalize wheel units and limit one mouse notch to one zoom-button step.
   const unit=e.deltaMode===1?16:e.deltaMode===2?v.clientHeight:1;
   const dx=e.deltaX*unit,dy=e.deltaY*unit;
   if(commandKey(e))return zoomAt(e,Math.pow(1.16,clamp(-dy/100,-1,1)));
   manualCamera();
   if(e.shiftKey&&!dx)ui.x-=dy;
   else{ui.x-=dx;ui.y-=dy}
   positionGraph();return;
  }
  if(e.ctrlKey||e.metaKey)return zoomAt(e,Math.exp(-e.deltaY*.007));
  manualCamera();ui.x-=e.deltaX;ui.y-=e.deltaY;positionGraph();
 },{passive:false});
 let pinch=1;
 v.addEventListener('gesturestart',e=>{e.preventDefault();pinch=1});
 v.addEventListener('gesturechange',e=>{e.preventDefault();zoomAt(e,e.scale/pinch);pinch=e.scale});
 v.addEventListener('gestureend',e=>{e.preventDefault();pinch=1});
 for(const event of ['dblclick','contextmenu'])v.addEventListener(event,e=>{
  const station=e.target.closest('[data-node]');
  if(station){
    if(event==='contextmenu'){
     e.preventDefault();const t=station.querySelector('.nodeMenu');if(t)beeMenu(t,t.dataset.id);
    }
    return;
  }
  e.preventDefault();
  if(ui.dialog||board.gesture?.moved||(skipClick&&e.detail>0))return;
  openBee({x:e.clientX,y:e.clientY,point:worldPoint(e.clientX,e.clientY)});
 });
 new ResizeObserver(()=>{if(ui.seen&&ui.mode==='graph'&&!board.gesture)positionGraph()}).observe(v);
}

