// Exercise the actual composer and the bridge boundary without contacting a service.
const check=(ok,msg)=>{if(!ok)throw Error(msg)};
const bridge=window.webkit.messageHandlers.swarm,original=bridge.postMessage,out=[];
const room=structuredClone(S),[boss,worker,cage,gravity]=room.bees,box=$('prompt');
const setText=value=>{box.value=value;box.dispatchEvent(new Event('input'))};
const add=async()=>{
 const canvas=document.createElement('canvas');
 canvas.width=25;canvas.height=8;canvas.getContext('2d').fillRect(2,2,2,2);
 const file=new File([await new Promise(r=>canvas.toBlob(r))],'sensitive-name.png',{type:'image/png'});
 const data=new DataTransfer();data.items.add(file);
 const input=$('imageFiles');
 input.files=data.files;input.dispatchEvent(new Event('change'));
 for(let i=0;i<200&&imageInput.busy();i++)await new Promise(r=>setTimeout(r,10));
 check(imageInput.has()&&!imageInput.busy(),'preview unavailable');
};
const sent=()=>{
 const m=out.shift();
 check(m?.action==='send'&&!out.length,'expected exactly one send');
 return m;
};
const submit=()=>{check(!$('send').disabled,'composer refuses image');$('send').click()};
bridge.postMessage=m=>out.push(m);
try{
 selectMember(worker.id);await add();
 check(!box.value&&$('imageScope').textContent.includes(worker.name),'missing direct recipient');
 submit();const m=sent();
 check(m.target===worker.id&&m.images?.length===1&&m.images[0].data===imageInput.payload()[0].data&&m.text?.trim(),'image-only submission missing');
 check(!JSON.stringify(m).includes('sensitive-name'),'filename passed over bridge');
 check($('send').disabled,'duplicate submit allowed');
 receive({type:'notice',request:'send',token:m.token,error:true,text:'模拟拒收'});
 check(!box.value&&imageInput.has(),'rejection cleared draft');
 setText('核对图片');submit();const retry=sent();
 check(retry.text===box.value&&retry.images?.length===1,'retry lost content');
 receive({type:'submitted',token:retry.token});
 check(!box.value&&!imageInput.has(),'submitted image retained');
 setText('后续');submit();const normal=sent();
 check(!('images' in normal),'text inherited an image');
 receive({type:'submitted',token:normal.token});
 selectMember(gravity.id);setText('不要静默转发');await add();
 check($('send').disabled&&$('imageScope').textContent,'unsupported client accepted images');
 imageInput.clear();check(!$('send').disabled,'removing image kept text blocked');
 selectMember(cage.id);await add();submit();const other=sent();
 check(other.images?.[0].mime==='image/png'&&other.target===cage.id,'wrong Cage target');
 receive({type:'submitted',token:other.token});
 selectMember();setText('查看附图');await add();submit();
 const confirm=()=>document.querySelector('#overlay [data-act="confirmed"]');
 check(confirm()&&!confirm().disabled,'confirmation unavailable');
 imageInput.clear();confirm().click();
 check(!out.length,'changed image slipped through old confirmation');
 dismiss();await add();submit();confirm().click();const flow=sent();
 check(flow.delegate?.leader===boss.id&&flow.images?.length===1,'planning request lost image');
 receive({type:'submitted',token:flow.token});
 check(!imageInput.has()&&!box.value,'dispatch retained images');
}finally{bridge.postMessage=original}
return {imageDelivery:true,width:innerWidth};
