// Offline fixture for the user guide. Never shipped with the app.
const data=structuredClone(S);
const samples=[["gpt-6.3-astra",17249,16420,400000],["gpt-6.2-sol",14524,12962,200000],["claude-opus-5-5",12918,76543,200000],["gemini-4-hydrogen-tiered-high",6111,4275,128000]];
data.bees.forEach((b,i)=>{const [model,total,context,window]=samples[i];b.usage={total,model,window,context,input:total-2340,output:2340,cached:730,at:Date.now()};});
const limits=(p,items)=>data.providers[p].limits=items.map(([name,percent])=>({name,percent,reset:0}));
limits('codex',[['7 天',48]]);
limits('gravity',[['Gemini · 每周',16.4],['Gemini · 5 小时',2],['Claude / GPT · 每周',37.5],['Claude / GPT · 5 小时',3]]);
limits('cage',[['7 天',86],['5 小时',14.5]]);
data.providers.codex.detail='可用专属会话，也可接入此项目已打开的线程';
data.providers.cage.detail='项目已共享给 Debian，可在 Cage 中使用 Claude Code';
data.providers.gravity.detail='项目已绑定，可选择模型并双向沟通';
data.bees[2].model='opus';
window.receive(data);
await new Promise(resolve=>setTimeout(resolve,240));
