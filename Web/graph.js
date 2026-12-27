'use strict';
// World coordinates stay independent of zoom and the native window's position.
const board={
 nodes:new Map(), links:new Map(), auto:new Map(), points:{}, pending:null,
 history:[], bounds:null, gesture:null, frame:0, ghost:null, modelKey:'', spotlight:'',
 team:null, columns:0, restoringFocus:false,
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
 board.team=null;board.columns=0;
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
// Give a large team the widest readable fit, with the lead and directory in
// the middle. The world grid stays put while panning, zooming and dragging.
const teamCell={w:184,h:124,dx:202,dy:146};
function teamColumns(count,w,h){
 const {dx,dy}=teamCell;
 let columns=2,best=0;
 for(let c=2;c<=count;c++){
  const fit=Math.min(w/(c*dx),h/(Math.ceil(count/c)*dy));
  if(fit>best){columns=c;best=fit}
 }
 return columns;
}
function placeTeam(list,columns){
 board.columns=columns;
 const {w,h,dx,dy}=teamCell;
 const rows=Math.ceil(list.length/columns);
 const center=Math.floor((rows-1)/2)*columns+Math.floor(columns/2)-1;
 const slot=i=>[(i%columns-(columns-1)/2)*dx,(Math.floor(i/columns)-(rows-1)/2)*dy];
 const cells=Array.from({length:rows*columns},(_,i)=>slot(i));
 const [lead,folder]=cells.splice(center,2);
 cells.unshift(folder,lead);
 // Keep every unobstructed assignment. Moving one member onto another's
 // cell should displace just that neighbour, never shift the entire team.
 const pinned=list.map(n=>board.points[n.key]).filter(Boolean);
 const blocked=([x,y])=>pinned.some(([a,b])=>Math.abs(x-a)<w+10&&Math.abs(y-b)<h+16);
 const free=[],displaced=[];
 cells.forEach((p,i)=>{
  const n=list[i];
  if(!n||board.points[n.key]){
   if(n)[n.x,n.y]=board.points[n.key];
   if(!blocked(p))free.push(p);
  }else if(blocked(p))displaced.push(n);
  else [n.x,n.y]=p;
 });
 let next=cells.length;
 for(const n of displaced){
  while(!free.length){
   const p=slot(next++);
   if(!blocked(p))free.push(p);
  }
  [n.x,n.y]=free.shift();
 }
 for(const n of list){
  n.w=w;n.h=h;
  if(board.gesture?.key===n.key&&board.gesture.moved)[n.x,n.y]=board.gesture.point;
 }
}
function nodePlan(){
 const length=labelUnits(pathName(S.root));
 const list=[{key:'folder',hub:true,w:length>20?224:162,h:132+(length>26?20:0)}];
 const homes={king:[-258,-111],worker:[258,-111],review:[258,111],liaison:[-258,111]};
 const stages=columns(true);
 const top=stages.flatMap(c=>c.rows);
 const chief=top.find(b=>b.role==='king');
 // A three-member team with two direct reports fits better as a fork.
 if(chief&&top.length===3&&top.filter(b=>b.parent===chief.id).length===2){
   const reports=top.filter(b=>b!==chief);
   homes.king=[-274,0];
   if(reports[0].role!==reports[1].role){
     homes[reports[0].role]=[274,-115];homes[reports[1].role]=[274,115];
   }
 }
 const links=[];
 for(const col of stages){
  col.rows.forEach((b,i)=>{
   let children=branchRows(b,true).slice(1);
   list.push({key:b.id,b,count:children.length,home:i?null:homes[col.role],...stationSize(b.name)});
   links.push(['folder',b.id,'access']);
  });
 }
 const run=S.swarming&&S.runs[0];
 if(run?.mode==='auto'){
  const work=new Map((run.steps||[]).map(s=>[s.id,s.member]));
  for(const s of run.steps||[]){
   const sources=s.after.length?s.after.map(k=>work.get(k)):[run.leader];
   for(const from of sources)if(from&&from!==s.member)links.push([from,s.member,'step']);
  }
 }else if(!run&&top.some(b=>b.parent)){
  for(const b of top)if(b.parent)links.push([b.parent,b.id,'step']);
 }else{
  for(let i=1;i<stages.length;i++){
   const prev=stages[i-1].rows,now=stages[i].rows;
   for(let j=0;j<Math.max(now.length,prev.length);j++)
    links.push([prev[j%prev.length].id,now[j%now.length].id,'step']);
  }
 }
 for(const entry of list.slice(1)){
  const owner=entry.b;
  if(!entry.count||ui.childClosed.has(owner.id))continue;
  const parents=[owner.id];
  for(const {b,native,depth} of branchRows(owner,true).slice(1)){
   const key=native?stationSlot(b):b.id;
   const parent=parents[depth-1]||owner.id;
   parents[depth]=key;
   list.push({key,b,native,small:true,parent,...stationSize(b.name,true)});
   links.push([parent,key,'branch']);
   if(!native&&working(b))links.push(['folder',key,'access']);
  }
 }
 // The directory occupies one slot alongside the eight or more visible bees.
 board.team=list.length>=9?list:null;
 if(board.team){
  const v=$('view');
  const keepGrid=board.columns&&(!ui.fit||board.gesture);
  placeTeam(list,keepGrid?board.columns:teamColumns(list.length,v.clientWidth,v.clientHeight));
  return {list,links};
 }
 board.columns=0;
 const used=[],byKey=new Map(),placed=new Map();
 // Reserve saved positions for nodes that are restored after a relaunch.
 const occupied=list.filter(n=>board.points[n.key]).map(n=>({...n,x:board.points[n.key][0],y:board.points[n.key][1]}));
 const order=[...list].sort((a,b)=>(a.hub?-2:a.home?-1:0)-(b.hub?-2:b.home?-1:0));
 const allowed=new Set(['folder',...S.bees.map(b=>b.id),...S.children.map(stationSlot)]);
 for(const k of board.auto.keys())if(!allowed.has(k))board.auto.delete(k);
 for(const n of order){
  const parent=byKey.get(n.parent);
  let spot=board.auto.get(n.key);
  if(!spot){
   const side=parent&&parent.x<0?-1:1;
   const index=placed.get(n.parent)||0;
   const y=parent&&parent.y>0?1:-1;
   const near=parent?[parent.x+side*(parent.small?198:232),parent.y+y*(20-index*135)]:[0,index%2?171:-171];
   if(!n.home&&!n.hub)placed.set(n.parent,index+1);
   spot=n.hub?[0,0]:n.home||near;
   board.auto.set(n.key,spot);
  }
  [n.x,n.y]=board.points[n.key]||vacant(spot,[...used,...occupied],n.small,n);
  if(board.gesture?.key===n.key&&board.gesture.moved)[n.x,n.y]=board.gesture.point;
  byKey.set(n.key,n);used.push(n);
 }
 return {list,links};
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
  return `<button data-act="${S.root?'workspace':'folders'}" class="face hubFace" data-move title="${h(S.root||'新建或打开工作间')}">
  <span class="folderArt">${folderPixel()}</span><span class="hubName">${label}</span>
  <span class="hubStatus">${dot(S.fs?'done':'waiting')}${!S.root?'尚未共享':S.fsPending?'正在连接文件事件':S.fs?'共享文件夹':'文件监测未连接'}</span></button>`;
 }
 const {b,small,native}=n;
 const owner=native?find(b.owner):b;
 const id=native?S.children.indexOf(b):b.id;
 const s=activityOf(b);
 const role=native?'Subagent':roles[b.role];
 const visitor=native?'原生 · '+title(b.owner):provider(b);
 const childTotal=n.count||0;
 const titleText=[b.name,role,visitor,native?'':labelOf(b),s.text,
                  lastOutcome(b),b.write?'可修改文件':'',b.summary||''].filter(Boolean).join(' · ');
 const sleep=s.kind==='sleep', hasResult=b.status==='done'&&sleep;
 const style=native?(owner?.style??0):b.role==='king'?-1:b.style;
 const icon=sleep?ico('sleep',11):s.kind==='error'?ico('failed',12):dot(s.kind);
 return `<button class="face" data-act="${native?'child':'select'}" data-id="${h(id)}" data-move title="${h(titleText)}" aria-label="${h(titleText)}">
   <span class="perch">
    <span class="halo"></span>
    <span class="sprite">${bee(style,s.kind)}</span>
    ${sleep?'<span class="zzz" aria-hidden="true">z<sup>Z</sup></span>':s.kind==='running'?'<span class="spark"></span>':''}
    ${hasResult?`<span class="finished" title="上一轮已完成">${ico('check',11)}</span>`:''}
   </span>
   <span class="plate">
     <span class="identity"><b>${h(b.name)}</b><span class="condition ${s.kind}">${icon}${h(s.text)}</span></span>
     <span class="job"><span class="roleName">${h(role)}</span><i></i>${!native?badge(owner,13):''}<span class="clip">${h(visitor)}</span>${b.write?ico('edit',11):b.observing?ico('broadcast',12):''}</span>
   </span>
  </button>
  ${!native?`<div class="nodeActions">
   ${btn('sub',ico('plus',15),b.id,'icon nodePlus','给 '+b.name+' 添加 Subagent',S.busy||S.configuring)}
   ${ib('beeMenu','dots','成员操作',b.id,'nodeMenu',15)}</div>`:''}
  ${childTotal?btn('foldChild',ico('branch',12)+childTotal+ico(ui.childClosed.has(b.id)?'chevron':'fold',11),b.id,'foldChild',(ui.childClosed.has(b.id)?'展开':'收起')+'Subagent'):''}`;
}
function graph(){
 if(!$('view').clientWidth)return;
 const {list,links}=nodePlan();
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
   const b=n.b,role=n.native?find(b.owner)?.role:b?.role;
   el.style.width=n.w+'px';el.style.height=n.h+'px';
   const act=b?activityOf(b).kind:'';
   el.style.setProperty('--tint',roleColors[role]||roleColors.king);
   const cls=['station',n.hub?'hub':n.small?'smallCard':'card',n.native?'native':'',n.wide?'wideName':'',role||'',act,
              n.key===ui.selected?'chosen':'',board.gesture?.key===n.key&&board.gesture.moved?'moving':''].filter(Boolean).join(' ');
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


function course(n,m,kind='step'){
 const anchor=q=>[q.x,q.y-(q.hub?20:q.small?23:27)];
 const [x,y]=anchor(n),[X,Y]=anchor(m),dx=X-x,dy=Y-y;
 const sx=dx<0?-1:1,sy=dy<0?-1:1;
 const horizontal=Math.abs(dx)>.62*Math.abs(dy);
 const radius=t=>t.hub?45:t.small?36:50;
 const side=(x+X<0?-1:1);
 let x1,y1,x2,y2,cx,cy,cX,cY;
 if(horizontal){
   x1=x+sx*radius(n);y1=y;x2=X-sx*radius(m);y2=Y;
   let bend=kind==='step'&&Math.abs(dy)<80?(y+Y<0?-30:30):0,control=.48;
   const hub=board.nodes.get('folder');
   if(kind==='step'&&hub&&Math.min(x1,x2)<hub.x-55&&Math.max(x1,x2)>hub.x+55){
    // Keep the arrow and the animated handoff out of the folder's label.
    const mid=(y+Y)/2,sign=mid<hub.y-20?-1:1;
    const clear=hub.h/2+53;
    if(Math.abs(mid-hub.y)<clear){bend=(hub.y+sign*clear-mid)*4/3;control=.19}
   }
   cx=x1+(x2-x1)*control;cy=y1+bend;cX=x2-(x2-x1)*control;cY=y2+bend;
 }else if(kind==='step'||kind==='branch'){
   x1=x+side*radius(n);y1=y;x2=X+side*radius(m);y2=Y;
   cx=cX=(side<0?Math.min(x,X):Math.max(x,X))+side*(kind==='step'?139:122);cy=y;cY=Y;
 }else{
   x1=x;y1=y+sy*36;x2=X;y2=Y-sy*38;
   cx=x;cX=X;cy=cY=(y1+y2)/2;
 }
 const path=`M${x1} ${y1} C${cx} ${cy} ${cX} ${cY} ${x2} ${y2}`;
 return {path,at:t=>{
   const r=1-t;
   return [r*r*r*x1+3*r*r*t*cx+3*r*t*t*cX+t*t*t*x2,
           r*r*r*y1+3*r*r*t*cy+3*r*t*t*cY+t*t*t*y2];
 }};
}
function updateLinks(only=''){
 if(flights.still&&!flights.paused)for(const f of flights.active.values())paintFlight(f,.5);
 for(const {a,b,kind,el} of board.links.values()){
   if(only&&a!==only&&b!==only&&!(only==='folder'&&kind==='step'))continue;
   const from=board.nodes.get(a),to=board.nodes.get(b);
   if(!from||!to)continue;
   const c=course(from,to,kind),active=to.b&&working(to.b);
   const picked=ui.selected===b||!!board.team&&ui.selected===a;
   const key=[c.path,active,to.b?.role,picked].join('|');
   if(el._shape===key)continue;
   el._shape=key;
   el.style.setProperty('--wire',roleColors[to.b?.role]||'#947557');
   el.setAttribute('class',kind+(active?' active':'')+(picked?' picked':''));
   el.firstElementChild.setAttribute('d',c.path);
   if(kind==='step'){
     const t=.54;
     const [x,y]=c.at(t),[a1,b1]=c.at(t+.01);
     const angle=Math.atan2(b1-y,a1-x)*180/Math.PI;
     el.lastElementChild.setAttribute('d','M-4 -4.2 L1 0 L-4 4.2');
     el.lastElementChild.setAttribute('transform',`translate(${x} ${y}) rotate(${angle})`);
   }
 }
}
function extents(){
 let left=Infinity,top=Infinity,right=-Infinity,bottom=-Infinity;
 for(const n of board.nodes.values()){
   const gap=n.hub||n.small?8:31;
   left=Math.min(left,n.x-n.w/2-gap);right=Math.max(right,n.x+n.w/2+gap);
   top=Math.min(top,n.y-n.h/2-6);bottom=Math.max(bottom,n.y+n.h/2+(n.count?16:3));
 }
 if(!isFinite(left))return {left:-100,right:100,top:-100,bottom:100};
 return {left,top,right,bottom};
}
function positionGraph(){
 const v=$('view'),w=v.clientWidth,h=v.clientHeight;
 if(!w||!h)return;
 if(board.team&&ui.fit&&!board.gesture){
  const columns=teamColumns(board.team.length,w,h);
  if(columns!==board.columns){
   placeTeam(board.team,columns);
   for(const n of board.team)placeNode(n);
   updateLinks();
  }
 }
 const bounds=board.bounds=extents();
 const {left,top,right,bottom}=bounds;
 const fit=Math.min(1.26,(w-12)/(right-left),(h-6)/(bottom-top));
 ui.factor=ui.fit?Math.max(.005,fit):clamp(ui.scale,.005,2.4);
 const f=ui.factor;
 const graph=$('graph');
 graph.classList.toggle('dense',f<.87);
 graph.classList.toggle('team',!!board.team);
 graph.classList.toggle('overview',!!board.team&&f<.8);
 graph.classList.toggle('miniMap',!!board.team&&f<.58);
 if(board.team)graph.style.setProperty('--labelScale',clamp(1/f,1,2.4).toFixed(2));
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
function drawGesture(){
 const drag=board.gesture;
 board.frame=0;
 if(!drag?.moved)return;
 if(!drag.key){
  ui.x=drag.startX+drag.dx;ui.y=drag.startY+drag.dy;positionGraph();return;
 }
 const n=board.nodes.get(drag.key);
 if(!n)return;
 [n.x,n.y]=drag.point;
 placeNode(n);updateLinks(drag.key);
}
function stopGesture(cancel=false){
 const d=board.gesture;if(!d)return;
 if(board.frame){cancelAnimationFrame(board.frame);drawGesture()}
 board.gesture=null;
 const v=$('view');
 v.classList.remove('dragging');
 if(d.moved){
  skipClick=true;
  if(!cancel&&d.key&&board.nodes.has(d.key)){
    if(S.root)commitPositions({[d.key]:d.point});
    else board.auto.set(d.key,d.point);
  }
  if(cancel)Object.assign(ui,d.camera);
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
 if(d.key)d.point=[insideWorld(d.initial[0]+d.dx/d.scale),insideWorld(d.initial[1]+d.dy/d.scale)];
 if(!board.frame)board.frame=requestAnimationFrame(drawGesture);
}
function keyboardMove(e){
 const target=e.target.closest('[data-move]');
 if(!target||!e.key.startsWith('Arrow')||board.gesture||ui.dialog)return;
 const key=target.closest('[data-node]').dataset.node,n=board.nodes.get(key);
 if(!n)return;
 e.preventDefault();e.stopPropagation();manualCamera();
 const step=e.shiftKey?24:6;
 const point=[insideWorld(n.x+step*(Number(e.key==='ArrowRight')-Number(e.key==='ArrowLeft'))),
              insideWorld(n.y+step*(Number(e.key==='ArrowDown')-Number(e.key==='ArrowUp')))];
 if(S.root)commitPositions({[key]:point},false,!e.repeat);
 else board.auto.set(key,point);
 graph();revealNode(board.nodes.get(key));
}
function bindCanvas(){
 const v=$('view');
 v.addEventListener('mousedown',e=>{if(onWindows()&&e.button===1)e.preventDefault()});
 v.addEventListener('pointerdown',e=>{
  const pan=onWindows()&&e.button===1;
  if(board.gesture||ui.dialog||e.button!==0&&!pan)return;
  const station=pan?null:e.target.closest('[data-node]');
  if(station&&!e.target.closest('[data-move]'))return;
  const key=station?.dataset.node||'',node=board.nodes.get(key);
  if(!pan&&e.target.closest('button')&&!key)return;
  board.gesture={key,pointer:e.pointerId,initial:node?[node.x,node.y]:null,moved:false,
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

