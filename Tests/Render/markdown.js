// Synthetic message only. The render host blocks network and ignores app actions.
const check=(ok,why)=>{if(!ok)throw new Error(why)};
const fit=node=>check(node.scrollWidth<=node.clientWidth+1,'overflow '+node.className+' '+node.scrollWidth+'/'+node.clientWidth);
const s=structuredClone(S),author=s.bees[0];
const code='  const example = "<b>**原文**</b>"; // '+'a'.repeat(128);
const link='https://example.invalid/path_(A)?x=1&y=2';
const source=[
 '## 复核结果','已完成 **键盘操作** 的检查。','支持 `Esc` 退出。','',
 '1. **修改 `Search.tsx`**','   - 焦点可见','2. 运行回归测试','',
 '> 仍需检查 ``a`b`` 和 `file_name_2`。','',
 '| 项目 | 状态 | 键位 | 单测 | 复核 | 备注 |','| --- | --- | --- | --- | --- | --- |',
 '| 搜索 | **通过** | `A|B` | 6 | 通过 | 甲\\|乙 |','',
 '```js',code,'```','',
 '公式 $x_{12}^2 ≤ y$，变量 a_b_c，2 * 3 * 4。',
 '[说明]('+link+') ![图片](https://example.invalid/image.png)',
 '<img src=x onerror="oops()"> <button data-act="send">按钮</button> <script>oops()</script>',
 '[文本](javascript:noop()) <style>body{display:none}</style>','',
 '测试段落。'.repeat(280),'','**全文末尾**'
].join('\r\n');
s.runs=[];s.messages=[{id:'markdown',from:author.id,name:author.name,to:'user',at:Date.now(),text:source}];
window.receive(s);
const box=$('inbox'),bubble=box.querySelector('.bubble'),preview=bubble.querySelector('.messageMarkdown');
check(preview?.querySelector('h2')?.textContent==='复核结果','heading');
check(preview.querySelector('strong')?.textContent==='键盘操作','bold');
check(preview.querySelector('p').textContent.includes('\n支持 Esc 退出。'),'paragraph line break');
check(preview.querySelector('ol li strong code')?.textContent==='Search.tsx'&&preview.querySelector('ol ul li'),'nested list and code');
check(preview.querySelector('blockquote code')?.textContent==='a`b','double backticks');
const cells=preview.querySelectorAll('tbody td');
check(cells.length===6&&cells[2].textContent==='A|B'&&cells[5].textContent==='甲|乙','table pipes');
check(preview.querySelector('pre code')?.textContent===code,'code must stay literal');
check(preview.querySelector('sub')?.textContent==='12'&&preview.querySelector('sup')?.textContent==='2'&&
 preview.textContent.includes('a_b_c，2 * 3 * 4'),'math and ordinary identifiers');
check(preview.textContent.includes(link)&&preview.textContent.includes('<img src=x')&&
 !preview.querySelector('a,button,img,script,style,[href],[src],[data-act],iframe,object'),'inert markup');
for(const el of [box,bubble,preview])fit(el);
for(const el of [preview.querySelector('pre'),preview.querySelector('.mdTable')]){
 check(el.scrollWidth>el.clientWidth&&getComputedStyle(el).overflowX==='auto','local horizontal scroll');
}
check(!preview.textContent.includes('全文末尾'),'preview length');
bubble.querySelector('[data-act="message"]').click();
const full=$('modalContent').querySelector('.messageMarkdown');
check(full?.querySelector('p:last-child strong')?.textContent==='全文末尾','original in modal');
check(full.querySelector('pre code').textContent===code&&S.messages[0].text===source,'copy source remains intact');
fit($('modalContent'));fit(full);dismiss();
const fragment=document.createElement('div');
fragment.innerHTML=messageMarkdown('**尚未闭合\n~~~\n<b> **文本**');
check(fragment.querySelector('p')?.textContent==='**尚未闭合'&&fragment.querySelector('pre')?.textContent==='<b> **文本**','partial message');
fragment.innerHTML=messageMarkdown('$$\n\\sum_{i=1}^n a_i * b_i\n$$\n\\(x_i^2\\)\n\\*\\*原文\\*\\*');
check(fragment.querySelector('p.mdMath')?.textContent==='\\sum_{i=1}^n a_i * b_i'&&
 fragment.querySelector('sub')?.textContent==='i'&&fragment.textContent.endsWith('**原文**'),'preserve formulas and escapes');
const start=performance.now();
const unmatched='[\\( a '.repeat(18000);
check(messageMarkdown(unmatched).includes(unmatched),'unmatched delimiters');
const log='<log>&'.repeat(25000);
check(messageMarkdown(log).includes(h(log)),'long fallback escaped and complete');
const elapsed=Math.round(performance.now()-start);
box.scrollTop=0;
await new Promise(resolve=>requestAnimationFrame(resolve));
return {width:innerWidth,markdown:true,inert:true,localScroll:true,stressMs:elapsed};
