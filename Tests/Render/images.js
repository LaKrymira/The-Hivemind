// All images, rooms and bridge replies in this test are synthetic and local.
const check=(ok,why)=>{if(!ok)throw new Error(why)};
const bridge=window.webkit.messageHandlers.swarm,original=bridge.postMessage,out=[];
const doc=structuredClone(S),[boss,worker]=doc.bees,box=$('prompt'),picker=$('imageFiles');
const thumbs=()=>[...document.querySelectorAll('#imageList img')];
const wait=async()=>{
 for(let i=0;i<400&&imageInput.busy();i++)await new Promise(r=>setTimeout(r,10));
 check(!imageInput.busy(),'image import did not finish');
 await Promise.all(thumbs().map(img=>img.decode()));
};
const transfer=files=>{
 const data=new DataTransfer();
 for(const file of files)data.items.add(file);
 return data;
};
const choose=(...files)=>{
 picker.files=transfer(files).files;
 picker.dispatchEvent(new Event('change',{bubbles:true}));
};
const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d');
canvas.width=96;canvas.height=48;
ctx.fillStyle='#efaa44';ctx.fillRect(0,0,96,48);
ctx.fillStyle='#573f33';ctx.fillRect(18,12,32,18);
const png=await new Promise(r=>canvas.toBlob(r));
const file=new File([png,'removed-private-data'],'private-name.png',{type:'image/png'});
bridge.postMessage=m=>out.push(m);
try{
 selectMember(worker.id);
 check(picker?.type==='file'&&picker.multiple&&$('addImage')?.clientWidth,'image picker unavailable');
 box.value='请看图';box.setSelectionRange(1,2);box.dispatchEvent(new Event('input'));
 choose(file);
 check(imageInput.busy()&&$('send').disabled&&!picker.value,'selection did not start or release the file input');
 await wait();
 check(imageInput.has()&&thumbs().length===1&&thumbs()[0].naturalWidth===96,'PNG not previewed');
 const [image]=imageInput.payload();
 check(image.mime==='image/png'&&thumbs()[0].src==='data:image/png;base64,'+image.data,'preview differs from send');
 check(!atob(image.data).includes('removed-private-data')&&!$('composer').textContent.includes('private-name'),'private data retained');
 check(box.value==='请看图'&&box.selectionStart===1&&box.selectionEnd===2&&!out.length,'selection changed text or posted a request');

 const first=thumbs()[0].closest('button');
 check(first?.getAttribute('aria-label')?.includes('预览'),'preview control missing');
 first.click();
 const full=$('overlay').querySelector('img');
 check(full?.src===thumbs()[0].src&&$('layout').inert&&full.clientWidth>first.clientWidth,'full preview unavailable');
 document.activeElement.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}));
 check(!ui.dialog&&document.activeElement===first,'preview did not return to thumbnail');
 const version=imageInput.version();
 $('imageList').querySelector('button[aria-label^="移除"]').click();
 check(!imageInput.has()&&!thumbs().length&&$('imageTray').hidden&&version!==imageInput.version(),'remove kept image');
 let picks=0;
 picker.addEventListener('click',e=>{e.preventDefault();picks++});
 $('addImage').click();box.focus();
 box.dispatchEvent(new KeyboardEvent('keydown',{key:'A',metaKey:true,shiftKey:true,bubbles:true,cancelable:true}));
 check(picks===2&&!out.length,'picker keyboard or pointer activation broken');

 choose(file);await wait();
 const token=()=>{$('send').click();return out.shift()?.token};
 const sent=token();
 check(drafts.acceptedLocal({token:sent,root:S.root})&&!drafts.acceptedLocal({token:sent,root:'/wrong'})&&
       !drafts.acceptedLocal({token:'another'}),'receipt identity mismatch');
 box.value='新的问题';box.dispatchEvent(new Event('input'));
 check(!drafts.acceptedLocal({token:sent}),'edited text accepted stale receipt');
 receive({type:'submitted',token:sent});
 check(imageInput.has()&&box.value==='新的问题','late receipt erased edited draft');
 const adding=token();
 choose(file);await wait();
 check(!drafts.acceptedLocal({token:adding}),'edited images accepted stale receipt');
 receive({type:'submitted',token:adding});
 check(thumbs().length===2&&box.value==='新的问题','late receipt erased added image');
 receive({type:'submitted',token:token()});
 check(!imageInput.has()&&!thumbs().length&&!box.value,'success retained sent draft');
 choose(file);await wait();selectMember(boss.id);
 check(!imageInput.has()&&!thumbs().length&&$('toast').textContent.includes('图片'),'private image moved to another recipient');
 selectMember(worker.id);check(!imageInput.has(),'private image restored');
 choose(file);await wait();
 receive({...doc,bees:doc.bees.map(b=>b.id===worker.id?{...b,status:'running',session:'normal-session'}:b)});
 $('send').click();
 check(imageInput.has()&&$('send').disabled&&!out.length,'in-progress recipient lost image or took a new one');
 receive({...doc,bees:doc.bees.map(b=>b.id===worker.id?{...b,attached:true,session:'another'}:b)});
 check(!imageInput.has(),'attached session inherited image');
 choose(file);await wait();$('send').click();
 check($('send').disabled&&!ui.dialog&&!out.length,'image sent to attached client');
 receive({...doc,root:'/offline/other'});
 check(!imageInput.has()&&$('toast').textContent.includes('图片'),'image leaked across rooms or notice missing');
 choose(file);await wait();setDispatchMode('auto',worker.id);
 check(!imageInput.has(),'changed lead inherited image');
 choose(file);await wait();
 receive({...doc,root:'/offline/other',preferences:{...doc.preferences,privateMode:true}});
 check(!imageInput.has(),'private room inherited image');

 // Copy/paste keeps text behavior. File and URI drops must never navigate.
 const emit=(target,type,data)=>{
  const e=new Event(type,{bubbles:true,cancelable:true});
  Object.defineProperty(e,type==='paste'?'clipboardData':'dataTransfer',{value:data});
  target.dispatchEvent(e);return e.defaultPrevented;
 };
 const plain=new DataTransfer();plain.setData('text/plain','文字');
 check(!emit(box,'paste',plain),'ordinary text paste intercepted');
 const link=new DataTransfer();link.setData('text/uri-list','https://invalid.invalid/image.png');
 check(emit(document.body,'dragover',link)&&emit(document.body,'drop',link)&&!imageInput.has(),'external URL accepted');
 check(emit(document.body,'drop',transfer([file]))&&!imageInput.has(),'outside file drop escaped');
 check(emit(box,'paste',transfer([file])),'image paste ignored');
 await wait();check(thumbs().length===1,'paste missing preview');
 check(emit(box,'dragover',transfer([file]))&&$('sendbox').classList.contains('imageDrop'),'missing drop feedback');
 check(emit(box,'drop',transfer([file]))&&!$('sendbox').classList.contains('imageDrop'),'file drop not consumed');
 await wait();check(thumbs().length===2&&!out.length,'drop sent or lost file');
 choose(file,file,file);
 await wait();
 check(thumbs().length===4&&$('addImage').disabled&&$('toast').textContent.includes('4'),'count limit missing');
 imageInput.clear();
 check(!imageInput.has()&&!$('addImage').disabled,'removing all left picker disabled');

 const invalid=new File(['not an image'],'broken.png',{type:'image/png'});
 const vector=new File(['<svg xmlns="http://www.w3.org/2000/svg" width="2" height="2"/>'],'secret.svg',{type:'image/svg+xml'});
 choose(invalid,vector);await wait();
 check(!imageInput.has()&&$('toast').classList.contains('problem')&&!$('toast').textContent.includes('secret'),'invalid image accepted');
 const badSize=await png.arrayBuffer();new DataView(badSize).setUint32(16,32768);
 choose(new File([badSize],'wide.png',{type:'image/png'}));await wait();
 check(!imageInput.has()&&$('toast').textContent.includes('像素'),'missing pixel limit');
 choose(new File([png,new Uint8Array(16*1024*1024)],'padded.png',{type:'image/png'}));await wait();
 check(!imageInput.has()&&$('toast').textContent.includes('16'),'missing original file size limit');
 const webp=new File([Uint8Array.from(atob('UklGRjgAAABXRUJQVlA4ICwAAACQAQCdASoMAAgAAUAmJaACdLoAA5gA/vfEX4bVWVt/9QZ/5aH/q0P1uAAAAA=='),c=>c.charCodeAt(0))],
  'test.webp',{type:'image/webp'});
 canvas.width=2200;canvas.height=530;
 const pixels=ctx.createImageData(canvas.width,canvas.height);
 let seed=47;
 for(let i=0;i<pixels.data.length;i++){
  seed=(Math.imul(1664525,seed)+1013904223)>>>0;
  pixels.data[i]=i%4===3?255:seed>>>24;
 }
 ctx.putImageData(pixels,0,0);
 const jpg=new File([await new Promise(r=>canvas.toBlob(r,'image/jpeg',.95))],'wide.jpg',{type:'image/jpeg'});
 choose(jpg,webp,jpg,jpg);await wait();
 const payload=imageInput.payload();
 check(thumbs().length===4&&thumbs()[1].naturalWidth===12&&thumbs()[0].naturalWidth<=2048,'scaled previews out of order');
 check(payload.every(i=>['image/jpeg','image/png'].includes(i.mime)&&atob(i.data).length<=300000),'output bytes or format exceeded');
 thumbs()[1].closest('button').click();
 check($('imagePreview').clientWidth>thumbs()[1].clientWidth,'small preview shrank');
 imageInput.clear();
 check(!ui.dialog&&!$('imagePreview'),'removed preview exposed image');
 choose(jpg,jpg,jpg,jpg);
 receive(doc);selectMember(worker.id);choose(file);
 await wait();
 check(thumbs().length===1&&thumbs()[0].naturalWidth===96&&!out.length,'cancelled imports resurfaced');

 // Keep actions reachable when a workspace update inserts an approval.
 receive({...doc,theme:innerWidth<1000?'dark':'light',
  approvals:[{id:'mock',name:'申请接入',to:'其他工作间',type:'join',text:'请允许本次操作'}],
  bees:doc.bees.map(b=>b.id===worker.id?{...b,session:'optional',duty:'请检查消息送达状态。'}:b)});
 choose(file,file,file);await wait();
 const visible=el=>{
  const r=el.getBoundingClientRect();
  return r.height>0&&r.width>0&&r.right<=innerWidth+1&&r.bottom<=innerHeight+1;
 };
 for(const el of [$('send'),box,$('imageTray'),$('imageList'),...$('imageList').querySelectorAll('button')])
  check(visible(el)&&el.scrollWidth<=el.clientWidth+1,'clipped image composer '+(el.id||el.className));
 check($('approvals').querySelector('button').getBoundingClientRect().bottom<=$('approvals').getBoundingClientRect().bottom+1,
  'first approval actions not visible');
 check($('inbox').clientHeight>=32,'images obscured every chat line');
}finally{bridge.postMessage=original}
return {width:innerWidth,preview:true,privacy:true,conversion:true,lateReplies:true};
