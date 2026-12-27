// Synthetic key events test the app's own handlers. WebKit performs focus,
// layout, scrolling and button activation. Keep all host requests in memory.
const check=(ok,why)=>{if(!ok)throw new Error(why)};
const q=sel=>document.querySelector(sel),active=()=>document.activeElement;
const key=(key,extra={},target=active())=>target.dispatchEvent(new KeyboardEvent('keydown',
 {key,bubbles:true,cancelable:true,...extra}));
const tab=(shiftKey=false)=>check(!key('Tab',{shiftKey})&&$('overlay').contains(active()),'Tab escaped dialog');
const inside=el=>{
 const r=el.getBoundingClientRect();
 check(r.width>0&&r.height>0&&r.left>=0&&r.top>=0&&r.right<=innerWidth+1&&r.bottom<=innerHeight+1,
  'offscreen '+(el.id||el.className));
};
const bridge=window.webkit.messageHandlers.swarm,original=bridge.postMessage,sent=[];
const media=window.matchMedia,box=$('prompt'),draft='仅供测试，保留光标和草稿。';
bridge.postMessage=m=>sent.push(m);
try{
 receive({...S,theme:innerWidth>1000?'dark':'light'});
 box.value=draft;box.dispatchEvent(new Event('input',{bubbles:true}));box.focus();box.setSelectionRange(1,4);
 key('Enter',{metaKey:true,isComposing:true});key('Enter',{ctrlKey:true,repeat:true});
 check(!ui.dialog&&!sent.length,'composition or key repeat submitted');
 key('Enter',{metaKey:true});
 const cancel=q('.modalFoot [data-act="dismiss"]'),accept=q('.modalFoot [data-act="confirmed"]');
 check(cancel&&active()===cancel&&$('layout').inert&&$('instruments').inert&&q('.bar').inert,'unsafe initial focus');
 const x=ui.x,height=$('feed').offsetHeight;
 key('Escape',{isComposing:true});key('ArrowRight',{},$('view'));key('ArrowUp',{},$('resize'));
 check(ui.dialog==='confirm'&&ui.x===x&&$('feed').offsetHeight===height,'IME or covered controls leaked');
 tab();check(active()===accept,'confirmation unreachable');
 check(!key('Enter',{repeat:true})&&!key('Enter',{metaKey:true})&&!sent.length,'repeated activation');
 tab();check(active()===q('.modalHead button'),'last to first');
 tab(true);check(active()===accept,'first to last');
 check(!key('Escape')&&!ui.dialog&&!$('layout').inert&&active()===box,'dismissal focus');
 check(box.value===draft&&box.selectionStart===1&&box.selectionEnd===4,'lost draft or caret');

 // A WebKit button click may leave focus on the previous field.
 $('add').click();check(active()===$('beeName'),'name field');
 const summary=q('.extraDuty summary');
 summary.focus();tab();check(active()===$('enabled'),'closed details blocked Tab');
 summary.click();summary.focus();tab();check(active()===$('duty'),'expanded field skipped');
 key('Enter',{ctrlKey:true,repeat:true});key('Escape');
 check(active()===$('add')&&!sent.length,'clicked trigger or repeated save');
 $('preferences').click();
 check(active()===$('prefTab-general'),'active tab');
 key('ArrowRight');check(active()===$('prefTab-local'),'local tab arrow navigation');
 tab();check(!active().matches('[role="tab"]'),'inactive tab in tab order');
 key('Escape');check(active()===$('preferences'),'preferences trigger');

 window.matchMedia=query=>query.includes('prefers-reduced-motion')?{matches:true}:media.call(window,query);
 const menu=$('popover'),theme=$('theme');
 theme.click();
 check(active()===menu.querySelector('button')&&theme.getAttribute('aria-expanded')==='true','menu initial focus');
 check(!menu.getAnimations().length,'menu animated with reduced motion');
 key('ArrowUp');check(active()===menu.lastElementChild,'menu reverse wrap');
 key('ArrowDown');check(active()===menu.firstElementChild,'menu forward wrap');
 key('End');check(active()===menu.lastElementChild,'menu End');
 key('Home');check(active()===menu.firstElementChild,'menu Home');
 key('Enter',{metaKey:true});key('n',{metaKey:true});
 check(!ui.dialog&&ui.pop==='theme'&&!sent.length,'menu opened a background shortcut');
 const windows=window.__HIVEMIND_WINDOWS__,factor=ui.factor;
 try{
  window.__HIVEMIND_WINDOWS__=true;
  receive({type:'zoomBoard',value:'in'});receive({type:'addBee'});key('Enter',{ctrlKey:true});
  check(ui.factor===factor&&!ui.dialog&&ui.pop==='theme'&&!sent.length,'covered host shortcut');
 }finally{window.__HIVEMIND_WINDOWS__=windows}
 key('Escape');check(menu.hidden&&active()===theme&&theme.getAttribute('aria-expanded')==='false','menu dismissal');
 theme.click();key('Tab');check(menu.hidden,'menu trapped Tab');
 selectMember(S.bees[1].id);
 const owner=q('#selected [data-act="beeMenu"]');
 owner.click();q('#popover [data-act="remove"]').click();
 check(ui.dialog==='confirm'&&active()===q('.modalFoot [data-act="dismiss"]'),'destructive action focus');
 key('Escape');check(active()===owner,'lost menu opener on dialog dismissal');
 owner.click();q('#popover [data-act="remove"]').click();
 receive({...S,bees:S.bees.map((b,i)=>i===1?{...b,status:'running'}:b)});
 key('Escape');check(active()===q('#selected [data-act="beeMenu"]'),'lost trigger after a live refresh');
 key('Escape',{repeat:true});check(ui.selected===S.bees[1].id,'held Escape cleared selection');
 box.focus();key('Escape');check(ui.selected===S.bees[1].id,'Escape in text switched recipient');
 selectMember();check(box.value===draft&&!sent.length,'menu changed draft or submitted');

 // Stress narrow layouts, including a scaled CSS coordinate system.
 document.body.style.zoom='2';
 theme.click();inside(menu);key('Escape');
 for(const id of ['send','add']){
  $(id).click();const modal=q('#overlay .modal');
  modal.getAnimations().forEach(a=>a.finish());
  inside(modal);inside(q('.modalFoot'));key('Escape');
 }
 document.body.style.zoom='';
 receive({type:'fatal',text:'模拟启动错误'});
 check(active()===$('modalContent'),'buttonless dialog did not take focus');
 tab();tab(true);key('Escape');
 check(ui.dialog==='fatal'&&!sent.length,'fatal dialog escaped');
}finally{
 document.body.style.zoom='';window.matchMedia=media;bridge.postMessage=original;dismiss();
}
return {keyboard:true,width:innerWidth,ime:true,zoom:2,requests:sent.length};
