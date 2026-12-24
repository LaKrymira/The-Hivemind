'use strict';
// Display only. No HTML input, dynamic attributes, links, images or app actions.
// Pass the original message to copy/reply, never its rendered text.
function messageMarkdown(raw){
 const source=String(raw??'').replace(/\r\n?/g,'\n');
 const wrap=body=>'<div class="messageMarkdown">'+body+'</div>';
 // Keep unusually large logs selectable without building thousands of nodes.
 if(source.length>131072)return wrap('<p>'+h(source)+'</p>');
 const lines=source.split('\n');
 if(lines.length>2048)return wrap('<p>'+h(source)+'</p>');

 const marks={'**':'strong','__':'strong','*':'em','_':'em','~~':'del'};
 const mathEnd={'$':'$','$$':'$$','\\(':'\\)','\\[':'\\]'};
 function math(value){
  // Only explicit math spans get simple indices. Keep complex TeX verbatim.
  if(value.includes('\\'))return h(value);
  return h(value).replace(/([_^])(?:\{([\w+\- =]{1,32})\}|([a-zA-Z0-9]))/g,(_,op,group,letter)=>{
   const tag=op==='_'?'sub':'sup';
   return '<'+tag+'>'+(group||letter)+'</'+tag+'>';
  });
 }
 function inline(text,table=false){
  if(!table&&!/[\\\x60*_$~\[]/.test(text))return h(text);
  // Index equal-length backtick runs once. Never search to the end again
  // for every unmatched opener. Code and math spans consume their contents.
  const closing=new Map(),last=new Map(),missing=new Set();
  if(text.includes('\x60'))for(const m of text.matchAll(/\x60+/g)){
   const width=m[0].length;
   if(last.has(width))closing.set(last.get(width),m.index);
   last.set(width,m.index);
  }
  const token=/\\[\\\x60*_~|$\[\]]|\x60+|\*+|_+|~+|\\[(\[]|\$+|!?\[([^\[\]]*)\]\(([^()]*(?:\([^()]*\)[^()]*)*)\)|\|/g;
  const cells=[],pieces=[],open=[];
  let cursor=0,m;
  while((m=token.exec(text))){
   const [mark,label,url]=m,pos=m.index,after=token.lastIndex;
   if(pos>cursor)pieces.push(h(text.slice(cursor,pos)));
   cursor=after;
   if(mark==='|'&&table&&cells.length<31){
    cells.push(pieces.join('').trim());pieces.length=open.length=0;continue;
   }
   if(closing.has(pos)){
    const end=closing.get(pos);
    let code=text.slice(after,end);
    if(code.startsWith(' ')&&code.endsWith(' ')&&code.trim())code=code.slice(1,-1);
    pieces.push('<code>'+h(code)+'</code>');
    cursor=token.lastIndex=end+mark.length;continue;
   }
   if(label!==undefined){
    pieces.push(h(label)+(label?' （':'')+'<span class="mdAddress">'+h(url)+'</span>'+(label?'）':''));
    continue;
   }
   const endMark=mathEnd[mark];
   if(endMark&&!missing.has(mark)){
    const end=text.indexOf(endMark,after);
    if(end<0)missing.add(mark);
    else if(end>after&&(mark!=='$'||(!/\s/.test(text[after])&&!/\s/.test(text[end-1])))){
     pieces.push('<span class="mdMath">'+math(text.slice(after,end))+'</span>');
     cursor=token.lastIndex=end+endMark.length;continue;
    }
   }
   const tag=marks[mark];
   if(tag&&!((mark[0]==='_'||mark==='*')&&/\w/.test(text[pos-1]||'')&&/\w/.test(text[after]||''))){
    if(open.at(-1)?.mark===mark&&pos&&!/\s/.test(text[pos-1])){
     pieces[open.pop().index]='<'+tag+'>';pieces.push('</'+tag+'>');continue;
    }
    if(after<text.length&&!/\s/.test(text[after])&&open.length<8)open.push({mark,index:pieces.length});
   }
   pieces.push(h(mark.startsWith('\\')&&!endMark?mark.slice(1):mark));
  }
  pieces.push(h(text.slice(cursor)));
  const tail=pieces.join('');
  return table?[...cells,tail.trim()]:tail;
 }
 const row=line=>inline(line.trim().replace(/^\|/,'').replace(/\|$/,''),true);
 const list=/^([ \t]*)(?:[-+*]|(\d{1,9})[.)])[ \t]+(.*)$/;
 const quote=/^ {0,3}> ?/;
 function blocks(rows,depth=0){
  const html=[],paragraph=[];
  function flush(){
   if(paragraph.length)html.push('<p>'+paragraph.join('\n')+'</p>');
   paragraph.length=0;
  }
  let i=0;
  while(i<rows.length){
   const line=rows[i++],trimmed=line.trim();
   let m;
   if(!trimmed){flush();continue}
   if(trimmed==='$$'||trimmed==='\\['){
    flush();
    const equation=[],end=mathEnd[trimmed];
    while(i<rows.length&&rows[i].trim()!==end)equation.push(rows[i++]);
    // Incomplete previews must keep the opening delimiter and all text.
    const complete=i<rows.length;
    if(complete)i++;
    const value=equation.join('\n');
    html.push('<p class="mdMath">'+(complete?math(value):h(trimmed+'\n'+value))+'</p>');continue;
   }
   if((m=/^(\x60{3,}|~{3,})/.exec(trimmed))){
    flush();
    const fence=m[1],code=[];
    while(i<rows.length){
     const next=rows[i++],edge=next.trim();
     if(edge.startsWith(fence)&&(/^~+$/.test(edge)||/^\x60+$/.test(edge)))break;
     code.push(next);
    }
    html.push('<pre><code>'+h(code.join('\n'))+'</code></pre>');continue;
   }
   if((m=/^(#{1,6})[ \t]+(.+)$/.exec(trimmed))){
    flush();const tag='h'+m[1].length;
    html.push('<'+tag+'>'+inline(m[2])+'</'+tag+'>');continue;
   }
   if(/^(?:-{3,}|\*{3,}|_{3,})$/.test(trimmed)){flush();html.push('<hr>');continue}
   if(depth<4&&quote.test(line)){
    flush();const inner=[line.replace(quote,'')];
    while(i<rows.length&&quote.test(rows[i]))inner.push(rows[i++].replace(quote,''));
    html.push('<blockquote>'+blocks(inner,depth+1)+'</blockquote>');continue;
   }
   if(depth<4&&(m=list.exec(line))){
    flush();
    const ordered=m[2]!==undefined,tag=ordered?'ol':'ul',indent=m[1].length;
    const start=ordered&&Number(m[2])!==1?' start="'+Number(m[2])+'"':'';
    html.push('<'+tag+start+'>');
    for(;;){
     const item=[m[3]],padding=m[0].length-m[3].length;
     while(i<rows.length){
      const spaces=rows[i].length-rows[i].trimStart().length;
      if(spaces<=indent)break;
      item.push(rows[i++].slice(Math.min(padding,spaces)));
     }
     html.push('<li>'+blocks(item,depth+1)+'</li>');
     m=i<rows.length&&list.exec(rows[i]);
     if(!m||m[1].length!==indent||(m[2]!==undefined)!==ordered)break;
     i++;
    }
    html.push('</'+tag+'>');continue;
   }
   const divider=rows[i];
   if(line.includes('|')&&divider?.includes('|')&&/^[\s:|-]+$/.test(divider)){
    const columns=divider.trim().replace(/^\|/,'').replace(/\|$/,'').split('|').map(s=>s.trim());
    if(columns.length<=32&&columns.every(c=>/^:?-+:?$/.test(c))){
     const header=row(line);
     if(columns.length===header.length){
      flush();i++;
      html.push('<div class="mdTable"><table><thead><tr><th>'+header.join('</th><th>')+'</th></tr></thead><tbody>');
      while(i<rows.length&&rows[i].includes('|'))html.push('<tr><td>'+row(rows[i++]).join('</td><td>')+'</td></tr>');
      html.push('</tbody></table></div>');continue;
     }
    }
   }
   paragraph.push(inline(line));
  }
  flush();return html.join('');
 }
 return wrap(blocks(lines));
}
