const check=(value,why)=>{if(!value)throw new Error(why)};
const q=sel=>document.querySelector(sel);
function click(sel){
 const item=q(sel);
 check(item&&!item.disabled&&item.getClientRects().length,'Not clickable '+sel);
 item.click();
}
const change=(id,value)=>{
 $(id).value=value;$(id).dispatchEvent(new Event('input',{bubbles:true}));
 $(id).dispatchEvent(new Event('change',{bubbles:true}));
};
const [king,worker,review,liaison]=S.bees;
check(king.name==='Supervisor1'&&worker.name==='Bee1','role naming');
check(document.title==='The Hivemind'&&$('brand').textContent==='The Hivemind','app name');
check(!$('add').closest('.bar')&&$('add').closest('#canvas'),'add on graph only');
check($('graph').querySelectorAll('.card').length===4,'all members');
check($('rightHead').scrollWidth<=$('rightHead').clientWidth,'right head overflows');
const boundaries=$('view').getBoundingClientRect();
for(const card of document.querySelectorAll('[data-card]')){
 const r=card.getBoundingClientRect();
 check(r.top>=boundaries.top&&r.left>=boundaries.left&&r.bottom<=boundaries.bottom&&r.right<=boundaries.right,'clipped member');
}
click('#add');
check($('beeName').value==='Bee2','default number');
change('role','review');
check($('beeName').value==='Reviewer2'&&$('write').disabled,'number by role');
change('beeName','Dev5');
change('role','liaison');
check($('beeName').value==='Dev5','manual name should stick');
change('provider','cage');
check($('provider').options.length===3&&$('provider').selectedOptions[0].text.includes('Cage'),'Cage only');
click('[data-act="dismiss"]');
change('prompt','team');
click('[data-card="'+worker.id+'"] .face');
check(!$('prompt').value,'wrong recipient draft');
change('prompt','private');
click('#selected [data-act="sub"]');
check($('parent').value===worker.id&&$('beeName').value==='Bee2','child name');
click('[data-act="dismiss"]');
click('[data-act="unselect"]');
check($('prompt').value==='team','restore team draft');
click('#send');
check(ui.dialog==='confirm','payment confirmation');
click('[data-act="dismiss"]');
click('[data-card="'+worker.id+'"] .face');
check($('prompt').value==='private','restore direct draft');
click('#send');
const token=ui.progress;
change('prompt','second draft');
window.receive({type:'submitted',token});
check($('prompt').value==='second draft','lost next draft');
click('[data-act="unselect"]');
click('[data-act="links"]');
check(q('#modalContent').textContent.includes('Claude Cage'),'Cage status');
click('[data-act="attachSession"][data-id="codex"]');
check($('session').value==='inert'&&$('provider').value==='codex','existing session');
click('[data-act="dismiss"]');
const text='<input id="bad" type="text"><img src="https://invalid.example">';
const child={...worker,id:'cba987432109',role:'review',parent:worker.id,name:'Reviewer2'};
window.receive({...S,theme:'dark',children:[{owner:worker.id,id:'temp',name:'Subagent1',status:'done',text}],
 bees:[king,{...worker,parent:king.id,usage:{total:999,window:400,context:200}},review,liaison,child],
 messages:[{id:'t1',text,from:king.id,name:king.name,to:'flow',at:Date.now()}]});
check(document.documentElement.dataset.theme==='dark','dark appearance');
check(!$('bad')&&$('inbox').textContent.includes(text),'message escaping');
check(document.querySelectorAll('[data-card]').length===4,'direct reports participate by phase');
check(document.querySelectorAll('.smallCard').length===2,'native and local children');
click('[data-act="fit"]');
for(const el of document.querySelectorAll('#cast .station')){
 const r=el.getBoundingClientRect(),v=$('view').getBoundingClientRect();
 check(r.top>=v.top-1&&r.left>=v.left-1&&r.right<=v.right+1&&r.bottom<=v.bottom+1,'graph fit');
}
click('[data-act="foldChild"]');
check(!q('.smallCard'),'collapse branch');
click('[data-act="mode"][data-id="members"]');
check(document.querySelectorAll('.memberRow').length===6,'no duplicate members');
click('.memberRow [data-act="child"]');
check($('modalContent').textContent.includes('已完成')&&!$('bad'),'native status');
click('[data-act="dismiss"]');
click('[data-act="right"][data-id="usage"]');
check($('meters').textContent.includes('50%'),'context');
click('[data-act="right"][data-id="quota"]');
check($('meters').textContent.includes('75%')&&!$('meters').textContent.includes('25%'),'remaining quota');
check($('rightHead').scrollWidth<=$('rightHead').clientWidth,'right head with usage');
window.receive({...S,runs:[{id:'r1',text:'run',start:Date.now(),status:'done',done:1,total:1,
  changes:['src/main.py'],participants:{[king.id]:{name:king.name,role:king.role,status:'done',provider:'codex'}}}]});
click('[data-act="feed"][data-id="runs"]');
click('#rows [data-act="run"]');
check($('modalContent').textContent.includes('src/main.py')&&$('modalContent').textContent.includes('Supervisor1'),'progress details');
click('[data-act="dismiss"]');
return {size:[innerWidth,innerHeight],layout:true,names:true,usage:true,actions:true};
