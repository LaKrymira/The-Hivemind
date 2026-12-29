// Exercise the engine's rolling windows in offline WebKit. Gate on focus,
// reading position and changed rows. Wall time is diagnostic only.
const check=(ok,why)=>{if(!ok)throw new Error(why)};
const doc=structuredClone(S),[,worker,peer]=doc.bees,now=Date.now()-400000;
const push=()=>window.receive(structuredClone(doc)),box=$('rows');
const event=i=>({id:'event-'+i,at:now+i*1000,bee:worker.id,kind:'activity',text:'检查第 '+i+' 项'});
const transfer=i=>({id:'flow-'+i,at:now+i*1000,kind:'read',source:'folder',target:worker.id,
 sender:'共享文件夹',receiver:worker.name,path:'sample-'+i+'.txt',phase:'request',actor:worker.id});
const count=8,report={width:innerWidth};
window.setMotionEnvironment({active:true,lowPower:true});
for(const [feed,items,size,make,action] of [
 ['events','events',260,event,'event'],['flow','transfers',180,transfer,'replay']
]){
 const data=doc[items]=Array.from({length:size},(_,i)=>make(i));
 push();
 document.querySelector('#feedTabs [data-id="'+feed+'"]').click();
 const button=id=>box.querySelector('[data-act="'+action+'"][data-id="'+id+'"]');
 const focus=button(data[size-20].id);
 check(focus&&box.childElementCount===size,feed+' fixture');
 box.scrollTop+=focus.getBoundingClientRect().top-box.getBoundingClientRect().top+4;
 focus.focus({preventScroll:true});
 const top=focus.getBoundingClientRect().top;
 const observer=new MutationObserver(()=>{});
 observer.observe(box,{childList:true});
 const start=performance.now();
 for(let i=0;i<count;i++){
  data.shift();data.push(make(size+i));push();
 }
 const removed=observer.takeRecords().reduce((n,r)=>n+r.removedNodes.length,0);
 observer.disconnect();
 report[feed]={removed,ms:Math.round(performance.now()-start),focused:document.activeElement===focus,
               shift:Math.round(focus.getBoundingClientRect().top-top)};
 check(box.childElementCount===size&&!button(make(0).id)&&box.firstElementChild.contains(button(data.at(-1).id)),
       feed+' did not roll over');
 // A receipt can change in place or be promoted to the newest row.
 if(feed==='events')data.at(-1).meter={owner:true,status:'done',total:1234};
 else Object.assign(data[0],{phase:'done',updated:Date.now()});
 push();
 check(box.firstElementChild.textContent.includes(feed==='events'?'1,234 Token':'已完成')&&
       box.childElementCount===size&&document.activeElement===focus&&
       Math.abs(focus.getBoundingClientRect().top-top)<=1,feed+' stale receipt or shifted focus');
 doc[items]=[];push();
 check(!box.querySelector('[data-act="'+action+'"]'),feed+' retained expired records');
}
for(const feed of ['events','flow']){
 const {removed,focused,shift}=report[feed];
 check(removed<=count&&focused&&Math.abs(shift)<=1,'unstable feed '+JSON.stringify(report));
}

// Background state packets must not remove an active drag target or replay.
const station=b=>document.querySelector('#cast [data-node="'+b.id+'"]');
const face=station(worker).querySelector('.face');
const from=face.getBoundingClientRect(),to=station(peer).getBoundingClientRect();
const pointer=(type,r,el=document)=>el.dispatchEvent(new PointerEvent('pointer'+type,{
 pointerId:503,bubbles:true,cancelable:true,pointerType:'mouse',button:0,buttons:1,
 clientX:r.left+r.width/2,clientY:from.top+from.height/2}));
pointer('down',from,face);pointer('move',to);
await new Promise(resolve=>requestAnimationFrame(resolve));
check(station(peer).classList.contains('swapTarget'),'missing reorder preview');
doc.events=[event(1)];push();
check(station(peer).classList.contains('swapTarget'),'update cleared reorder preview');
pointer('cancel',to);
check(!document.querySelector('#cast .swapTarget,#cast .moving'),'cancel left reorder decoration');
doc.transfers=[{...transfer(1),phase:'done',run:'test'}];push();
document.querySelector('#feedInfo [data-act="playRun"]').click();
const marked=()=>station(worker).classList.contains('onTrack')&&!!box.querySelector('.stepFocus');
check(marked(),'missing replay highlight');
push();
check(marked(),'update cleared replay highlight');
document.querySelector('#playback [data-act="stopPlay"]').click();
check(!document.querySelector('#cast .onTrack,#rows .stepFocus'),'stop left replay decoration');
report.drag=report.replay=true;
return report;
