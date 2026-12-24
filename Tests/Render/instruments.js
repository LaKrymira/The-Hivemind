// Tests only receive pushed state and use a one-shot sample expiry. No model clients.
const assert=(value,reason)=>{if(!value)throw new Error(reason)};
const get=selector=>document.querySelector(selector);
const select=(selector)=>{
 const node=get(selector);assert(node&&!node.disabled&&node.getClientRects().length,'missing '+selector);node.click();
};
const choose=(key,value)=>{
 const el=$(key);el.value=value;el.dispatchEvent(new Event('change',{bubbles:true}));
 assert(el.value===value,'not selectable '+key+' '+value);
};
const shown=el=>!!el.getClientRects().length;
const fit=()=>{
 const bar=$('instruments');
 assert(bar.scrollWidth<=bar.clientWidth+1&&bar.scrollHeight<=bar.clientHeight+1,'bar overflow');
 for(const item of bar.querySelectorAll('button,.limitLine,.signalTitle,.limitRows,.narrowLimit')){
  if(!shown(item))continue;
  assert(item.scrollWidth<=item.clientWidth+1,'overflow '+item.className+' '+item.scrollWidth+'/'+item.clientWidth);
 }
 assert(get('.bar')?.scrollWidth<=innerWidth,'toolbar overflow');
};
const doc=structuredClone(S);
const [boss,bee,review,liaison]=doc.bees;
assert([boss,bee,review,liaison].every((n,i)=>get('[data-node="'+n.id+'"] .roleName').textContent===
 ['Supervisor','Worker','Reviewer','Liaison'][i]),'English canvas roles');
assert(get('.tokenCopy b').textContent==='—','no token estimate');
boss.usage={input:22000,output:4000,total:26000,window:100000,context:17252};
bee.usage={input:5000,output:660,total:5660,context:4502};
review.usage={total:8100,window:100000,context:86000,model:'claude-opus-5-5'};
review.model='claude-opus-5-6';
liaison.usage={total:200};
doc.providers.gravity.limits=[
 {name:'Gemini · 每周',percent:5.24},{name:'Gemini · 5 小时',percent:1},
 {name:'Claude / GPT · 每周',percent:67.27},{name:'Claude / GPT · 5 小时',percent:0}];
doc.providers.cage.limits=[{name:'5 小时',percent:95},{name:'7 天',percent:0.01}];
window.receive(doc);
assert(get('.tokenCopy b').textContent==='40.0k'&&get('.tokenInstrument').title.includes('39,960'),'observed tokens');
assert(get('.ctxInstrument').textContent.includes('86%')&&get('.ctxInstrument').textContent.includes(review.name),'highest context');
assert(get('.quotaInstrument.gravity .briefLimit').textContent==='32.7%','most constrained window');
assert(get('.quotaInstrument.cage').textContent.includes('>99.9%'),'quota precision');
assert(get('.quotaInstrument.codex .tinyGauge i').style.width==='75%','remaining gauge');
assert(get('.ctxInstrument .tinyGauge i').style.width==='86%','used context gauge');
fit();
select('[data-node="'+bee.id+'"] .face');
$('prompt').value='local draft';
select('.tokenInstrument');
assert(ui.right==='usage'&&document.querySelectorAll('#meters .usageRow').length===4&&get('.shareLegend').textContent.includes('31,660'),'all usage details');
select('.ctxInstrument');
const row=get('#meters [data-member="'+review.id+'"]');
assert(row.getBoundingClientRect().top<$('meters').getBoundingClientRect().bottom,'scroll to highest');
assert(row.textContent.includes('Opus 5.5')&&labelOf(review).includes('Opus 5.6'),'historical model separate from selection');
select('#sidebar');select('.quotaInstrument.gravity');
assert(ui.right==='quota'&&!ui.hidePanel&&get('#meters [data-engine="gravity"]').textContent.includes('32.7%'),'expand provider details');
select('#rightHead [data-id="chat"]');
assert($('prompt').value==='local draft'&&ui.selected===bee.id,'draft preserved');
const full=$('instruments').clientHeight;
select('.barFold');
assert($('instruments').clientHeight<full&&$('instruments').dataset.mode==='compact','collapse');
fit();
select('.barClose');assert(!shown($('instruments')),'hide');
select('#metricsSwitch');select('#popover [data-id="usage"]');
assert(shown($('instruments'))&&get('.tokenInstrument')&&!get('.quotaInstrument'),'usage only');fit();
select('#metricsSwitch');select('#popover [data-id="quota"]');
assert(!get('.tokenInstrument')&&get('.quotaInstrument'),'quota only');fit();
select('#metricsSwitch');select('#popover [data-id="all"]');
assert(get('.tokenInstrument')&&get('.quotaInstrument'),'restore both');
const expired=structuredClone(S);
expired.providers.gravity.limitUntil=Date.now()+150;
expired.providers.cage.limits=[{name:'<b id="injection">unsafe</b>',percent:130}];
window.receive(expired);
assert(!get('#injection')&&get('.quotaInstrument.cage').textContent.includes('已过期'),'ignore malformed limits');
await new Promise(r=>setTimeout(r,250));
assert(ui.right==='chat'&&get('.quotaInstrument.gravity').textContent.includes('已过期')&&!get('.quotaInstrument.gravity .tinyGauge'),'expire without opening details');
editor(review.id);
assert($('instruments').inert&&$('model').value===review.model,'pin restored');
select('#opusVersions [data-id="opus"]');
assert($('providerHelp').textContent.includes('Opus 5.5'),'resolved alias');
select('#opusVersions [data-id="claude-opus-5-5"]');
assert($('model').value==='claude-opus-5-5','5.5 shortcut');
choose('model','claude-opus-5-6');
assert(get('#opusVersions [data-id="claude-opus-5-6"]').getAttribute('aria-pressed')==='true','5.6 select');
const later=structuredClone(S);
later.providers.cage.models.push({id:'custom-new',label:'Newly added model'});
window.receive(later);
assert($('model').value==='claude-opus-5-6'&&$('model').textContent.includes('Newly added model'),'catalog arrival keeps pinned choice');
choose('model','*');$('modelCustom').value='claude-opus-5-6[1m]';
window.receive({...S,providers:{...S.providers,cage:{...S.providers.cage,loading:true}}});
assert($('model').value==='*'&&$('modelCustom').value==='claude-opus-5-6[1m]'&&!$('custom').hidden,'custom ID survives discovery');
choose('provider','codex');assert(!shown($('opusVersions')),'no Opus shortcuts for Codex');
dismiss();
const restored=structuredClone(doc);
restored.providers.cage.sessions=[{id:'existing',label:'session',mode:'续接',model:'claude-opus-5-6'}];
window.receive(restored);editor('','','cage',true);
assert($('model').value==='claude-opus-5-6'&&$('session').value==='existing','inherit stored version on attach');
dismiss();
assert(!$('instruments').inert,'bar restored');
return {size:innerWidth,bar:true,filters:true,expiry:true,selection:true,session:true,draft:true};
