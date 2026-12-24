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
 if(save){save.disabled=false;$('bookText').disabled=false;}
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
 modal('book',guide?'模型分工指南':title(packet.id)+' · 岗位说明',bar+
  `<p class="fine">${caption}${draft?' 上次未保存的草稿已保留。':''}</p>
   <article class="bookPage">${packet.header?'<section>'+bookMarkdown(packet.header)+'</section>':''}
   ${bookMarkdown(packet.body)}</article>`,extra+'<div class="spacer"></div>'+
   btn('editBook',ico('edit',14)+(draft?'继续编辑':'编辑 Markdown'),'','soft')+okBtn('dismiss','完成'),true);
}
function editBook(){
 const b=currentBook;if(!b?.revision)return;
 const draft=bookDrafts.get(b.id);
 const conflict=draft&&draft.revision!==b.revision;
 modal('book',b.id==='models'?'编辑模型分工指南':'编辑 '+title(b.id)+' 的岗位说明',
  `<p class="fine">${h(b.filename)} · 保存后从下个任务开始使用。只写适合交给该成员的内容，请勿填写密钥。</p>
    ${conflict?'<p class="errorText">文件已经更新。请复制需要的草稿内容，放弃草稿后重新编辑。</p>':''}
    <textarea id="bookText" aria-label="Markdown 正文" spellcheck="false" maxlength="${b.limit}">${h(draft?.text??b.body)}</textarea>
    <div class="line"><span class="fine">只修改正文，权限保持不变</span><small id="bookCount"></small></div>`,
    btn('cancelBook','放弃草稿','','soft')+'<span class="spacer"></span>'+
    btn('saveBook','保存 Markdown','','primary','',!!conflict),true);
 const field=$('bookText'),save=$('overlay').querySelector('[data-act="saveBook"]');
 const count=()=>{
  $('bookCount').textContent=Array.from(field.value).length+' / '+b.limit;
  save.disabled=!!conflict||!field.value.trim()||field.value.trim()===b.body;
 };
 count();field.addEventListener('input',count);field.focus();field.setSelectionRange(0,0);
}
function cacheBookDraft(){
 const el=$('bookText'),b=currentBook;
 if(!b?.revision||!el)return;
 if(el.value!==b.body)bookDrafts.set(b.id,{text:el.value,revision:bookDrafts.get(b.id)?.revision||b.revision});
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
 post('saveBook',{id:currentBook.id,revision:currentBook.revision,text:$('bookText').value});
}

