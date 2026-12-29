'use strict';
let currentBook=null;
const bookDrafts=new Map();
function clearBooks(){currentBook=null;bookDrafts.clear()}
function openBook(id){
 if(!S.root||id!=='models'&&!find(id))return;
 if(ui.dialog==='book')cacheBookDraft();
 currentBook={id,root:S.root};
 modal('book',id==='models'?'模型分工指南':title(id)+' · 岗位说明','<p class="fine">正在读取本机 Markdown…</p>','',true);
 post('handbook',{id});
}
function bookProblem(packet){
 if(ui.dialog!=='book')return;
 if(packet.request==='handbook'){
  $('modalContent').textContent=packet.text;return;
 }
 const save=$('overlay').querySelector('[data-act="saveBook"]');
 if(save){$('bookText').disabled=false;$('bookText').dispatchEvent(new Event('input'))}
}
function noviceTemplate(b){
 return b?.root===S.root&&find(b.id)?.role==='review'&&typeof b.noviceTemplate==='string'?b.noviceTemplate.trim():'';
}
function hasNovice(text,template){
 // Customizing this section should not make a second copy appear.
 return /^#{1,6}[ \t]+新手体验评审/m.test(text)||text.includes(template.slice(template.indexOf('\n')).trim());
}
function noviceBar(){
 return '<div class="bookBar"><button id="bookNovice" type="button" class="soft" aria-describedby="noviceHint">加入新手体验评审</button>'+
  '<span class="fine" id="noviceHint" role="status">追加五项检查到草稿，保存后生效。保留原有职责与权限。</span></div>';
}
// A deliberately small offline preview. HTML, images and links are never loaded.
function bookMarkdown(raw){
 const inline=value=>h(value).replace(/\x60([^\x60]+)\x60/g,'<code>$1</code>')
   .replace(/\[([^\]]+)\]\((https:\/\/[^\s)]+)\)/g,'<span class="bookSource" title="$2">$1</span>');
 return raw.trim().split('\n').map(line=>{
  if(!line.trim())return '';
  if(line.startsWith('# '))return '<h2>'+inline(line.slice(2))+'</h2>';
  if(line.startsWith('## '))return '<h3>'+inline(line.slice(3))+'</h3>';
  if(line.startsWith('### '))return '<h4>'+inline(line.slice(4))+'</h4>';
  if(line.startsWith('- '))return '<p class="bookBullet">'+inline(line.slice(2))+'</p>';
  return '<p>'+inline(line)+'</p>';
 }).join('');
}
function showBook(packet){
 if(packet.root!==S.root)return;
 if(packet.saved){
  bookDrafts.delete(packet.id);toast('Markdown 已保存，下次任务生效');
 }
 if(currentBook?.id!==packet.id||ui.dialog!=='book')return;
 currentBook={...packet,saved:false};
 const guide=packet.id==='models',owner=find(packet.id);
 const extra=owner?.role==='king'?btn('openBook',ico('layers',14)+'模型分工指南','models','soft'):'';
 const bar=`<div class="bookBar">${ico('book',16)}<span class="clip" title="${h(packet.filename)}">${h(packet.filename)}</span>
  <span class="spacer"></span>${btn('revealBook',ico('folder',14)+fileManager(),'','mini','在'+fileManager()+'中显示 Markdown 文件')}</div>`;
 const caption=guide?'自动派工的负责人和 Supervisor 规划时会参考这份指南。':'每次接到任务时会收到这份职责说明。身份与权限请在成员设置中修改。';
 const draft=bookDrafts.get(packet.id);
 const novice=noviceTemplate(packet);
 const offer=novice&&!hasNovice(draft?.text??packet.body,novice)&&(!draft||draft.revision===packet.revision);
 modal('book',guide?'模型分工指南':title(packet.id)+' · 岗位说明',bar+
  `<p class="fine">${caption}${draft?' 上次未保存的草稿已保留。':''}</p>
   ${offer?noviceBar():''}
   <article class="bookPage">${packet.header?'<section>'+bookMarkdown(packet.header)+'</section>':''}
   ${bookMarkdown(packet.body)}</article>`,extra+'<div class="spacer"></div>'+
   btn('editBook',ico('edit',14)+(draft?'继续编辑':'编辑 Markdown'),'','soft')+okBtn('dismiss','完成'),true);
 $('bookNovice')?.addEventListener('click',()=>editBook(true));
}
function editBook(addNovice=false){
 const b=currentBook;if(!b?.revision)return;
 const draft=bookDrafts.get(b.id);
 const conflict=draft&&draft.revision!==b.revision;
 const novice=conflict?'':noviceTemplate(b);
 modal('book',b.id==='models'?'编辑模型分工指南':'编辑 '+title(b.id)+' 的岗位说明',
  `<p class="fine">${h(b.filename)} · 保存后从下个任务开始使用。只写适合交给该成员的内容，请勿填写密钥。</p>
    ${conflict?'<p class="errorText">文件已经更新。请复制需要的草稿内容，放弃草稿后重新编辑。</p>':''}
    ${novice?noviceBar():''}
    <textarea id="bookText" aria-label="Markdown 正文" spellcheck="false" maxlength="${b.limit}"></textarea>
    <div class="line"><span class="fine">只修改正文，权限保持不变</span><small id="bookCount"></small></div>`,
    btn('cancelBook','放弃草稿','','soft')+'<span class="spacer"></span>'+
    btn('saveBook','保存 Markdown','','primary','',!!conflict),true);
 const field=$('bookText'),save=$('overlay').querySelector('[data-act="saveBook"]');
 field.value=draft?.text??b.body;
 const toggle=$('bookNovice');
 b.noviceAppend=draft?.noviceAppend||'';
 const noviceLength=Array.from(novice).length;
 const count=()=>{
  const size=Array.from(field.value).length;
  $('bookCount').textContent=size+' / '+b.limit;
  save.disabled=!!conflict||size>b.limit||!field.value.trim()||field.value.trim()===b.body;
  if(!toggle)return;
  const undo=b.noviceAppend&&field.value.includes(b.noviceAppend);
  const present=hasNovice(field.value,novice),over=size+noviceLength+(size?2:0)-b.limit;
  toggle.hidden=present&&!undo;
  toggle.disabled=field.disabled||!undo&&(present||over>0);
  toggle.textContent=undo?'撤销加入':'加入新手体验评审';
  $('noviceHint').textContent=undo?'新手体验评审已加入草稿，保存后生效。撤销只移除本次加入的模板。':
   present?'正文已包含新手体验评审，可在下方编辑或删除该节。':
   over>0?'还需腾出 '+over+' 字才能加入。原文已保留。':'追加五项检查到草稿，保存后生效。保留原有职责与权限。';
 };
 toggle?.addEventListener('click',()=>{
  if(field.disabled||noviceTemplate(b)!==novice)return;
  const start=b.noviceAppend?field.value.indexOf(b.noviceAppend):-1;
  let top=field.scrollTop;
  if(start>=0){
   field.setRangeText('',start,start+b.noviceAppend.length,'start');
   b.noviceAppend='';
  }else{
   const extra=field.value?'\n\n'+novice:novice;
   if(hasNovice(field.value,novice)||Array.from(field.value+extra).length>b.limit)return;
   // Reveal the inserted heading even if the existing duties fill several screens.
   field.style.height='1px';
   top=field.value?field.scrollHeight:0;
   field.style.height='';
   b.noviceAppend=extra;
   field.setRangeText(extra,field.value.length,field.value.length,'start');
  }
  count();field.focus();field.scrollTop=top;
 });
 count();field.addEventListener('input',count);field.focus();field.setSelectionRange(0,0);
 if(addNovice===true)toggle?.click();
}
function cacheBookDraft(){
 const el=$('bookText'),b=currentBook;
 if(!b?.revision||!el)return;
 if(el.value!==b.body)bookDrafts.set(b.id,{text:el.value,revision:bookDrafts.get(b.id)?.revision||b.revision,noviceAppend:b.noviceAppend});
 else bookDrafts.delete(b.id);
}
function cancelBook(){
 if(!currentBook)return;
 bookDrafts.delete(currentBook.id);showBook(currentBook);
}
function saveBook(){
 const save=$('overlay').querySelector('[data-act="saveBook"]');
 if(!save||save.disabled||currentBook.root!==S.root)return;
 save.disabled=true;$('bookText').disabled=true;cacheBookDraft();
 if($('bookNovice'))$('bookNovice').disabled=true;
 post('saveBook',{id:currentBook.id,revision:currentBook.revision,text:$('bookText').value});
}

