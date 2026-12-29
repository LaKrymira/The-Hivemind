'use strict';
// The composer owns these images. Only the re-encoded pixels leave this module.
const imageInput=(()=>{
 const picker=$('imageFiles'),add=$('addImage'),tray=$('imageTray'),list=$('imageList');
 const sendbox=$('sendbox'),items=[],limit=4;
 let revision=0,scope='',pickerScope='';
 const busy=()=>items.some(item=>!item.data),hint=add.title;
 function sync(){
  if(items.length&&scope!==drafts.address()){
   clear(false);
   toast('工作间或发送范围已变化，已移除待发送的图片。');
  }
  const disabled=!S.root||items.length>=limit;
  if(add.disabled!==disabled)add.disabled=disabled;
  const shortcut=onWindows()?'Control+Shift+A':'Meta+Shift+A';
  if(add.getAttribute('aria-keyshortcuts')!==shortcut){
   add.title=hint+' · '+(onWindows()?'Ctrl+Shift+A':'⌘⇧A');
   add.setAttribute('aria-keyshortcuts',shortcut);
  }
 }
 function update(){
  revision++;
  tray.hidden=!items.length;
  tray.setAttribute('aria-busy',String(busy()));
  items.forEach(({preview,remove},i)=>{
   preview.title='预览第 '+(i+1)+' 张图片';remove.title='移除第 '+(i+1)+' 张图片';
   preview.setAttribute('aria-label',preview.title);remove.setAttribute('aria-label',remove.title);
  });
  sendState();
 }
 function clear(refresh=true){
  if(!items.length)return;
  if(ui.dialog==='imagePreview')dismiss();
  items.length=0;list.replaceChildren();tray.hidden=true;
  revision++;scope='';tray.setAttribute('aria-busy','false');
  if(refresh)sendState();
 }
 function dataURL(blob){
  return new Promise((resolve,reject)=>{
   const reader=new FileReader();
   reader.onload=()=>resolve(reader.result);
   reader.onerror=reject;
   reader.readAsDataURL(blob);
  });
 }
 // Reject oversized rasters *before* allocating a decoded bitmap. File pickers,
 // drag/drop and the clipboard may all report an empty or misleading MIME type.
 function dimensions(bytes){
  const b=new DataView(bytes),tag=i=>String.fromCharCode(...new Uint8Array(bytes,i,4));
  if(b.getUint32(0)===0x89504e47&&b.getUint32(4)===0x0d0a1a0a&&tag(12)==='IHDR')
   return [b.getUint32(16),b.getUint32(20),'png'];
  if(tag(0)==='RIFF'&&tag(8)==='WEBP'){
   switch(tag(12)){
    case 'VP8 ':return [b.getUint16(26,true)&16383,b.getUint16(28,true)&16383,'webp'];
    case 'VP8L':{
     const v=b.getUint32(21,true);
     return [(v&16383)+1,((v>>>14)&16383)+1,'webp'];
    }
    case 'VP8X':{
     const size=i=>1+b.getUint16(i,true)+b.getUint8(i+2)*65536;
     return [size(24),size(27),'webp'];
    }
   }
  }
  if(b.getUint16(0)===0xffd8){
   // Skip JPEG application/metadata segments to the first frame header.
   let p=2;
   while(p+8<bytes.byteLength&&b.getUint8(p++)===255){
    while(b.getUint8(p)===255)p++;
    const marker=b.getUint8(p++),length=b.getUint16(p);
    if(length<2||marker===0xda)break;
    if(marker>=0xc0&&marker<=0xcf&&![0xc4,0xc8,0xcc].includes(marker))
     return [b.getUint16(p+5),b.getUint16(p+3),'jpeg'];
    p+=length;
   }
  }
  return [];
 }
 const fits=(w,h)=>w>0&&h>0&&w<=16384&&h<=16384&&w*h<=36000000;
 const maxBytes=300000; // Four independent slots fit in one 1,200,000 byte packet.
 const encode=(canvas,type,quality)=>new Promise((resolve,reject)=>{
  canvas.toBlob(blob=>blob?resolve(blob):reject(),type,quality);
 });
 async function convert(item){
  const file=item.file;
  item.file=null;
  if(file.size>16*1024*1024)throw '每张图片最大 16 MB，请先缩小文件。';
  const [width,height,format]=dimensions(await file.arrayBuffer());
  if(!format)throw '请选择 PNG、JPEG 或 WebP 图片。';
  if(!fits(width,height))throw '图片尺寸过大，请裁剪到 3600 万像素以内，单边不超过 16384 像素。';
  if(!items.includes(item))return;
  const bitmap=await createImageBitmap(file),canvas=document.createElement('canvas');
  try{
   if(!fits(bitmap.width,bitmap.height))throw '图片像素过多，请先缩小尺寸。';
   const longest=Math.max(bitmap.width,bitmap.height);
   let edge=Math.min(2048,longest),png=format!=='jpeg';
   while(items.includes(item)){
    canvas.width=Math.max(1,Math.round(bitmap.width*edge/longest));
    canvas.height=Math.max(1,Math.round(bitmap.height*edge/longest));
    const ctx=canvas.getContext('2d');
    if(!png){ctx.fillStyle='#fff';ctx.fillRect(0,0,canvas.width,canvas.height)}
    ctx.imageSmoothingQuality='high';
    ctx.drawImage(bitmap,0,0,canvas.width,canvas.height);
    const blob=await encode(canvas,png?'image/png':'image/jpeg',.86);
    if(blob.size<=maxBytes)return dataURL(blob);
    if(png){png=false;continue}
    if(edge<=128)throw '图片压缩后仍然过大，请先裁剪。';
    edge=Math.floor(edge*Math.min(.85,.96*Math.sqrt(maxBytes/blob.size)));
   }
  }finally{bitmap.close();canvas.width=canvas.height=0}
 }
 function enlarge(preview,thumb){
  preview.focus({preventScroll:true});
  const rect=preview.getBoundingClientRect();
  modal('imagePreview','图片预览 · '+thumb.naturalWidth+' × '+thumb.naturalHeight,
   '<img id="imagePreview" alt="待发送的图片" draggable="false">','',true);
  const full=$('imagePreview'),view=full.closest('.modal');
  full.src=thumb.src;full.style.width=Math.max(270,thumb.naturalWidth)+'px';
  view.classList.add('imageModal');
  view.style.transformOrigin=(rect.left+rect.width/2-view.offsetLeft)+'px '+(rect.top+rect.height/2-view.offsetTop)+'px';
 }
 function append(file){
  if(!items.length)scope=drafts.address();
  const node=document.createElement('div'),preview=document.createElement('button'),remove=document.createElement('button');
  const item={node,preview,remove,file};
  node.className='imageCard';
  preview.className='imageThumb';preview.disabled=true;preview.innerHTML=ico('image',19);
  remove.className='imageRemove';remove.innerHTML=ico('close',13);
  remove.addEventListener('click',()=>{
   const i=items.indexOf(item);
   if(i<0)return;
   items.splice(i,1);node.remove();update();
   (items[i]?.remove||items.at(-1)?.remove||$('prompt')).focus({preventScroll:true});
  });
  items.push(item);node.append(preview,remove);list.append(node);
 }
 // Keep only one full-size bitmap live. Removing a pending tile (or switching
 // rooms) makes the result ineligible, even when the same file is added again.
 let processing=false;
 async function processFiles(){
  if(processing)return;
  processing=true;
  try{
   let item;
   while((item=items.find(i=>i.file))){
    try{
     const src=await convert(item);
     if(!items.includes(item))continue;
     const thumb=new Image(),{preview}=item;
     thumb.alt='';thumb.draggable=false;thumb.src=src;
     await thumb.decode();
     if(!items.includes(item))continue;
     item.mime=src.slice(5,src.indexOf(';'));item.data=src.slice(src.indexOf(',')+1);
     preview.replaceChildren(thumb);preview.disabled=false;
     preview.addEventListener('click',()=>enlarge(preview,thumb));
    }catch(error){
     if(!items.includes(item))continue;
     items.splice(items.indexOf(item),1);item.node.remove();
     toast(typeof error==='string'?error:'无法读取图片，请更换 PNG、JPEG 或 WebP 文件。',true);
    }
    update();
   }
  }finally{processing=false}
 }
 function collect(files){
  sync();
  if(!S.root||ui.dialog||ui.right!=='chat'||ui.hidePanel)return;
  const slots=limit-items.length;
  if(files.length>slots)toast('每条消息最多添加 4 张图片，超出的图片未添加。',true);
  if(!files.length||!slots)return;
  for(const file of files.slice(0,slots))append(file);
  update();processFiles();
 }
 sendbox.addEventListener('paste',e=>{
  const files=Array.from(e.clipboardData?.files||[]);
  if(!files.length)return;
  e.preventDefault();collect(files);
 });
 // Drop only into the composer. Reject file and link navigation everywhere.
 const stopDrop=()=>sendbox.classList.remove('imageDrop');
 document.addEventListener('dragover',e=>{
  const data=e.dataTransfer,files=data?.types.includes('Files');
  if(!files&&!data?.types.includes('text/uri-list'))return;
  e.preventDefault();
  const over=files&&sendbox.contains(e.target)&&!add.disabled&&!ui.dialog;
  sendbox.classList.toggle('imageDrop',over);
  data.dropEffect=over?'copy':'none';
 });
 sendbox.addEventListener('dragleave',e=>{if(!sendbox.contains(e.relatedTarget))stopDrop()});
 document.addEventListener('dragend',stopDrop);
 document.addEventListener('drop',e=>{
  stopDrop();
  const data=e.dataTransfer;
  if(!data?.files.length&&!data?.types.includes('Files')&&!data?.types.includes('text/uri-list'))return;
  e.preventDefault();
  if(sendbox.contains(e.target)&&data.files.length)collect(Array.from(data.files));
 });
 add.innerHTML=ico('image',17);
 add.addEventListener('click',()=>{
  pickerScope=drafts.address();picker.click();
 });
 picker.addEventListener('cancel',()=>{pickerScope=''});
 document.addEventListener('keydown',e=>{
  if(e.defaultPrevented||ui.dialog||ui.pop||ui.right!=='chat'||ui.hidePanel||add.disabled||e.repeat||e.isComposing)return;
  if(commandKey(e)&&e.shiftKey&&!e.altKey&&e.key.toLowerCase()==='a'){e.preventDefault();add.click()}
 });
 picker.addEventListener('change',()=>{
  const files=Array.from(picker.files),address=pickerScope;
  picker.value='';pickerScope='';
  if(address&&address!==drafts.address())return toast('发送范围已变化，请重新选择图片。');
  collect(files);
 });
 return {sync,busy,has:()=>items.length>0,payload:()=>items.filter(i=>i.data).map(({mime,data})=>({mime,data})),
  version:()=>revision,clear};
})();
