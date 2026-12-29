// Real composer controls with a local image and synthetic host replies.
const check=(ok,why)=>{if(!ok)throw Error(why)};
const bridge=window.webkit.messageHandlers.swarm,original=bridge.postMessage,out=[];
const doc=structuredClone(S),[boss,worker]=doc.bees,box=$('prompt');
worker.model='offline-model';
const visit=(name,extra={})=>receive(structuredClone({...doc,root:'/offline/'+name,...extra}));
const tap=selector=>{
 const button=document.querySelector(selector);
 check(button&&!button.disabled&&button.getClientRects().length,'Unavailable '+selector);
 button.click();
};
const type=text=>{box.value=text;box.dispatchEvent(new Event('input',{bubbles:true}))};
const add=async()=>{
 const canvas=document.createElement('canvas'),data=new DataTransfer(),picker=$('imageFiles');
 canvas.width=canvas.height=8;
 data.items.add(new File([await new Promise(resolve=>canvas.toBlob(resolve))],'local.png',{type:'image/png'}));
 picker.files=data.files;picker.dispatchEvent(new Event('change',{bubbles:true}));
 for(let i=0;i<200&&!document.querySelector('#imageList img');i++)await new Promise(resolve=>setTimeout(resolve,10));
 check(document.querySelector('#imageList img'),'Image never appeared');
};
const submit=()=>{
 tap('#send');
 if(ui.dialog==='confirm')tap('.modalFoot [data-act="confirmed"]');
 const request=out.shift();
 check(request?.action==='send'&&!out.length&&request.token,'Expected one send request');
 return request;
};
const done=request=>receive({type:'submitted',token:request.token,root:request.root});
bridge.postMessage=msg=>out.push(msg);
try{
 visit('model-change');selectMember(worker.id);type('检查配图');await add();
 visit('model-change',{bees:doc.bees.map(b=>b.id===worker.id?{...b,model:'updated'}:b)});
 check(!imageInput.has()&&box.value==='检查配图'&&!out.length,'Changed model inherited a pending image');
 visit('direct');selectMember(worker.id);await add();
 const direct=submit(),recipient=direct.imageRecipient;
 check(direct.images?.length===1&&recipient?.id===worker.id&&recipient.provider==='codex'&&
  recipient.model==='offline-model','Image not bound to the selected recipient and model');
 done(direct);type('普通文字');
 const plain=submit();
 check(!('imageRecipient' in plain)&&!('images' in plain),'Text-only message inherited image data');
 done(plain);
 await add();const starter=submit();tap('[data-act="draft"]');
 const newText=box.value;done(starter);
 check(newText&&box.value===newText&&document.querySelector('#imageList img'),'Receipt erased a new starter draft');

 const failed={id:'earlier',from:'user',to:worker.id,name:'你',text:'请检查这张旧图',delivery:'异常',at:1,imageCount:1};
 const restore=()=>tap('[data-act="restoreFailed"][data-id="earlier"]');
 visit('restore',{messages:[failed]});selectMember(worker.id);await add();
 restore();
 check(!box.value&&document.querySelector('#imageList img')&&!out.length,'Old message merged into a new image draft');
 const sending=submit();restore();
 check(!box.value&&document.querySelector('#imageList img'),'Restore replaced an image awaiting a receipt');
 done(sending);restore();
 check(box.value===failed.text&&$('toast').textContent.includes('重新添加')&&!out.length,
  'Restoring an old image did not explain how to reattach it');
 type('');await add();
 const pending=submit();
 tap('#imageList .imageRemove');restore();done(pending);
 check(box.value===failed.text,'Receipt erased the newly restored message');
 const goal={id:'goal',from:'user',to:'flow',name:'你',text:'核对原图',run:'previous',stage:'goal',at:1,imageCount:2};
 const previous={id:goal.run,message:goal.id,mode:'auto',leader:boss.id,status:'done',text:goal.text,
  start:1,end:2,participants:{},steps:[],changes:[],done:0,total:0,summary:''};
 visit('retry',{messages:[goal],runs:[previous]});await add();
 tap('[data-act="run"][data-id="previous"]');tap('[data-act="retry"]');
 check(!box.value&&document.querySelector('#imageList img'),'Retry mixed a past task with a new image');
 dismiss();tap('#imageList .imageRemove');tap('[data-act="run"][data-id="previous"]');tap('[data-act="retry"]');
 check(box.value===goal.text&&$('toast').textContent.includes('重新添加')&&!out.length,'Missing image warning on task retry');

 // A receipt can land while a different draft is on screen.
 for(const photo of [false,true]){
  visit(photo?'image-only':'text-only');setDispatchMode('full');
  if(photo)await add();else type('这次走流水线');
  const request=submit();
  check(request.flow&&(!photo||request.imageRecipient?.id===boss.id),'Wrong pipeline recipient');
  selectMember(worker.id);type('稍后再发的单聊');await add();
  done(request);
  check(box.value==='稍后再发的单聊'&&document.querySelector('#imageList img'),'Receipt disturbed the direct draft');
  selectMember();
  check(!box.value&&$('recipient').textContent.includes('自动派工'),'A one-time pipeline survived the receipt');
 }
 visit('continued');setDispatchMode('full');type('首次任务');
 const first=submit();type('回执前编辑的新目标');selectMember(worker.id);done(first);selectMember();
 check(box.value==='回执前编辑的新目标'&&$('recipient').textContent.includes('整条流水线'),
  'Receipt changed an edited main draft or its mode');
 visit('away');setDispatchMode('full');type('临时流水线');
 const away=submit();selectMember(worker.id);type('保留单聊');
 visit('elsewhere');done(away);visit('away');
 check(box.value==='保留单聊','Background receipt changed a parked direct draft');
 selectMember();
 check(!box.value&&$('recipient').textContent.includes('自动派工'),'A direct draft restored a completed one-time mode');

 visit('settings');selectMember(worker.id);await add();tap('#preferences');
 const field=$('prefDispatchMode');
 field.value='full';field.dispatchEvent(new Event('change',{bubbles:true}));
 tap('[data-pref-act="save"]');
 const preferences=out.shift()?.preferences;
 check(preferences?.dispatchDefaults?.mode==='full','Default not saved');
 receive({type:'preferencesResult',operation:'save',ok:true,preferences});
 check(document.querySelector('#imageList img')&&$('recipient').textContent.includes(worker.name),
  'Default change removed a direct image');
 selectMember();
 check(!box.value&&$('recipient').textContent.includes('整条流水线'),'Empty main conversation ignored the new default');

 const router={...worker,id:'router-test',name:'分工负责人',role:'router',provider:'cage',model:'router-model'};
 visit('router',{bees:[...doc.bees,router]});await add();
 const plan=submit();
 check(plan.delegate?.leader===boss.id&&plan.imageRecipient?.id===router.id&&
  plan.imageRecipient.provider==='cage'&&plan.imageRecipient.model==='router-model','Image was bound to the wrong planner');
 done(plan);
}finally{bridge.postMessage=original}
return {imageReceipts:true,width:innerWidth};
