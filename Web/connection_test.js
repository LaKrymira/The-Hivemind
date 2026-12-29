'use strict';
// Use native disclosures for keyboard and accessibility support. The hints
// stay visible without a hover, including when pointer input is unavailable.
function connectionSummary(label,cue='展开'){
 return '<summary><span>'+h(label)+'</span><span class="foldCue" aria-hidden="true">'+
  '<span class="whenClosed">'+h(cue)+'</span><span class="whenOpen">收起</span>'+ico('chevron',14)+'</span></summary>';
}
function connectionHelp(title){
 const sources=providerKeys();
 return '<details class="connectionHelp" data-connection-fold="intro">'+connectionSummary(title,'展开说明')+
  '<div class="connectionGuide"><p><b>已就绪</b> 指这个来源有可用连接。派工前还要检查成员、模型和任务所需的权限。</p>'+
  (!onWindows()&&sources.includes('gravity')?'<p><b>Antigravity</b> 桌面端和隔离环境分开检查。临时助手需要隔离，桌面已登录也可能受限。</p>':'')+
  (!onWindows()&&sources.includes('cage')?'<p><b>Claude Cage</b> 的 Code 可以独立接任务。Desktop 需要在对话里开启接收，休眠时不会自动接单。</p>':'')+
  '<p><b>一键检查并修复</b> 只恢复已授权的连接。若需登录或更改项目设置，请按对应来源的提示操作。检查不会派工。</p></div></details>';
}
function connectionDom(id,markup,section=''){
 const panel=$(id);
 if(panel._markup===markup&&panel.dataset.provider===section)return;
 const same=panel.dataset.provider===section,top=panel.scrollTop;
 const folds=()=>Array.from(panel.querySelectorAll('[data-connection-fold]'));
 const opened=new Set(),focused=document.activeElement;
 let target;
 if(same)for(const fold of folds()){
  if(fold.open)opened.add(fold.dataset.connectionFold);
  if(fold.querySelector('summary')===focused)target=fold.dataset.connectionFold;
 }
 dom(id,markup);
 panel.dataset.provider=section;
 for(const fold of folds()){
  const key=fold.dataset.connectionFold;
  if(opened.has(key))fold.open=true;
  if(target===key)fold.querySelector('summary').focus({preventScroll:true});
 }
 panel.scrollTop=same?top:0;
}
// Tests stay read-only. Only the explicit repair action may request a repair.
// Match the active workspace, request and mode before updating the dialog.
const testLinksUI=(()=>{
 let active=null,serial=0;
 const labels={ok:'检查通过',warn:'需留意',fail:'需处理',unknown:'未确认',pending:'检查中'};
 const colors={ok:'done',warn:'waiting',fail:'error',unknown:'idle',pending:'running'};
 const severity=['fail','warn','unknown','ok','pending'];
 const stateOf=row=>['fail','warn','unknown','ok'].includes(row?.status)?row.status:'unknown';
 const list=value=>Array.isArray(value)?value.filter(Boolean):[];
 const safe=text=>h(String(text??'').replace(/[\w.+-]+@[\w.-]+\.[a-z]{2,}/gi,'[账号已隐藏]')
  .replace(/\b(?:sk-|ghp_|github_pat_|xox[baprs]-)[\w-]{12,}/gi,'[已隐藏]'));
 const marker=status=>dot(colors[status])+' '+labels[status];
 const desktopDefault=row=>row?.provider==='gravity'&&stateOf(row)==='ok'&&!!row.desktopReadyFor;
 const limited=row=>row?.provider==='gravity'&&stateOf(row)==='ok'&&row.isolation?.available===false&&!desktopDefault(row);
 const desktopMarker=dot(colors.ok)+' 桌面已就绪';
 const desktopLimit='桌面可用 · 隔离受限';
 const routeMarker=dot(colors.warn)+' '+desktopLimit;
 const outcomes={fixed:'已修复',ok:'无需修复',manual:'需手动处理',retry:'待复测'};
 const outcome=row=>active.repair&&Object.hasOwn(outcomes,row?.repair?.status)?row.repair.status:'';
 const busy=()=>!!(S.busy||S.configuring||S.stopping||S.approvals?.length||ui.progress||S.preferences?.needsSetup);
 // A desktop receipt describes one saved plan, never an interrupted task.
 // Invalidate it when the live source or the saved assignment changes.
 function staleDesktop(a){
  const row=a.reports.get('gravity');
  if(!desktopDefault(row))return false;
  const plan=projectPlan();
  return a.stopped||onWindows()||privateRoom()||!a.scope||a.scope!==S.preferences?.dispatchScope||
   !plan||row.desktopReadyFor!==plan.revision||row.selected!==true||S.preferences.projectUsesIsolation!==false||
   !connectionReady(S.providers.gravity)||!providerKeys().includes('gravity')||
   !plan.members.some(id=>find(id)?.provider==='gravity');
 }
 const desktopKey=()=>{
  const d=desktopState(),info=S.providers.cage||{};
  return JSON.stringify([d.hint,d.usable,d.relative,d.auto,d.connected,!!S.relay,privateRoom(),info.available,
   codeState(info),info.authIssue,info.shared,info.mounted===false,!!info.mountPending,
   info.desktopLink,info.desktopProject?.state]);
 };
 const commandList={codex:['codex login status','codex login','codex --version'],cage:['cage login'],
  gravity:['agy login --status','agy login','agy --version','agy models']};
 function steps(provider,items){
  if(!items.length)return '';
  // Copy only known, literal commands. Never run or copy a diagnostic string.
  const options=commandList[provider]||[];
  const lines=items.map(line=>{
   const command=options.find(cmd=>new RegExp('(?:^|[^a-zA-Z0-9_./-])'+cmd+'(?![a-zA-Z0-9_-]|\\s+[-a-zA-Z])').test(line));
   return '<li>'+safe(line)+(command?
    ' <button type="button" class="textBtn" data-test-command="'+command+'" aria-label="复制命令 '+command+'">'+
    ico('copy',13)+'复制命令</button>':'')+'</li>';
  });
  return '<div class="testGuide"><strong>接下来怎么做</strong><ol>'+lines.join('')+'</ol></div>';
 }
 // This association lives only in the open preflight dialog. No draft or
 // original dispatch parameters are ever sent to the diagnostics service.
 function sameTask(a){
  const t=a?.task;
  return !!t&&a.root===S.root&&ui.target==='flow'&&t.address===drafts.address()&&
   t.scope===S.preferences?.dispatchScope&&t.revision===projectPlan()?.revision&&
   t.text===$('prompt').value&&t.images===imageInput.version();
 }
 function canReview(a){
  return sameTask(a)&&a.done&&!busy()&&!S.preferences?.needsSetup&&
   !$('testLinks').disabled&&!$('send').disabled&&!imageInput.busy()&&!!dispatchGoal();
 }
 function canReviewPlan(a){
  const row=a.reports.get('gravity');
  if(!a.done||a.stopped||a.undoing||a.setup||a.error||a.root!==S.root||!a.scope||
     a.scope!==S.preferences?.dispatchScope||!isAuto()||conversation.follow||busy()||
     imageInput.busy()||dispatchGoal()&&$('send').disabled||!desktopSetup.blockedDefault()||
     row?.status!=='fail'||row.selected!==true||row.isolation?.available!==false)return false;
  const plan=projectPlan();
  return plan?.defaults.mode==='auto'&&plan.revision===a.revision&&plan.leader===currentLead()?.id;
 }
 function reviewOption(){
  if(active.current!=='gravity')return '';
  if(active.reviewPlan){
   const draft=!!dispatchGoal();
   return '<div class="testDesktop"><button class="soft" type="button" data-test-plan>'+
    (draft?'调整本次分工':'查看项目分工')+'</button><small>'+
    (draft?'可以保留隔离要求，先核对人选。确认前不会发送。':'在分工中核对人选。保存前不会更改默认设置。')+'</small></div>';
  }
  if(!active.stopped)return '';
  const verified=active.rechecking&&active.reports.get('gravity')?.isolation?.available===true;
  const hint=verified?'隔离通道已通过检查。确认派工时还会核对成员和模型。':
   isAuto()?'可暂时取消勾选受阻的组员。确认前不会派工。':
   '先核对流水线成员。要改选组员，请在输入框上方切换到自动派工。';
  return '<div class="testDesktop"><button class="soft" type="button" data-test-review'+
   (active.reviewable?'':' disabled')+'>调整本次分工</button><small>'+
   (!active.done?'检查结束后可调整本次分工。':active.reviewable?hint:'请回到主对话核对当前草稿和成员。')+'</small></div>';
 }
 function review(){
  const a=active;
  if(!canReview(a))return toast('任务状态已变化，请回到主对话核对草稿。',true);
  dismiss();
  // Dismissal restores focus. Recheck the recipient before calling send:
  // review=true bypasses saved quick-send only for a flow, never a direct chat.
  if(!ui.dialog&&canReview(a))send(true);
 }
 function reviewPlan(){
  const a=active;
  if(!a||a.current!=='gravity'||!canReviewPlan(a))return toast('分工已变化，请重新测试。',true);
  dismiss();
  // send(true) always opens a review for a flow. A direct member chat
  // would submit immediately, so revalidate the active target after focus.
  if(!ui.dialog&&canReviewPlan(a))send(true);
 }
 // A general recheck may pass the desktop while treating a failed isolated
 // channel as optional. For the interrupted assignment isolation was required.
 function taskReport(a,row){
  if(!a.rechecking||row.provider!=='gravity'||row.isolation?.available===true)return row;
  const failed=row.isolation?.available===false,ordinary=row.status==='ok';
  const detail=ordinary?'普通派工可用，'+(failed?'上次任务需要的隔离执行仍不可用。':'本次未核实隔离执行。'):row.detail;
  const checks=list(row.checks).map(c=>failed&&typeof c.label==='string'?
   {...c,label:c.label.replace(/（可选）$/,'')}:c);
  const guidance=failed?'请调整本次分工，或在隔离环境恢复后再派工。':'请重新测试，确认隔离执行状态。';
  const repair=a.repair&&ordinary?{status:failed?'manual':'retry',detail:guidance}:row.repair;
  return {...row,status:failed||row.status==='fail'?'fail':'unknown',detail,repair,checks};
 }
 function chooseDesktop(){
  const a=active;
  if(!a||a.current!=='gravity'||busy()||a.stopped&&!sameTask(a)||
     !desktopSetup.eligible(a,a.reports.get('gravity')))return toast('项目状态已变化，请重新测试。',true);
  start(null,true,'gravity',desktopSetup.snapshot());
 }
 function undoDesktop(){
  const a=active,previous=desktopSetup.current();
  if(!a?.done||a.undoing||a.current!=='gravity'||a.root!==S.root||busy()||!previous)
   return toast('项目设置已变化，请核对当前的分配设置。',true);
  a.undoing=true;render();
  saveDispatchDefaults(previous.defaults,packet=>{
   if(active!==a||ui.dialog!=='connectionTest')return;
   a.undoing=false;
   if(!packet.ok||projectPlan()?.revision!==previous.revision){
    render();return toast(packet.ok?'当前设置已变化，请重新检查项目分配。':packet.detail,true);
   }
   toast('已撤销桌面设置，未发送任务。');
   start(null,false,'gravity');
  },{projectDefault:true,dispatchScope:previous.scope,expectedRevision:previous.after,
     leader:previous.leader,members:previous.members});
 }
 function actions(report){
  const p=report.provider,buttons=[];
  if(textSource(p))buttons.push(btn('preferences','模型设置',p,'mini'));
  if(!onWindows()){
   const allowed=p==='gravity'?['bind','open']:p==='cage'?['share','install_plugin']:[];
   for(const option of list(report.actions)){
    if(!allowed.includes(option?.id)&&!(p==='cage'&&/^desktop_project_[a-f0-9]{64}$/.test(option?.id)))continue;
    // The original configure action resolves this ID again and asks for confirmation.
    const current=S.providers[p]?.actions?.find(a=>a.id===option.id);
    if(current)buttons.push(btn('configure',safe(current.label),p+'|'+current.id,'mini','',S.busy||S.configuring));
   }
  }
  return buttons.length?'<div class="linkButtons">'+buttons.join('')+'</div>':'';
 }
 function content(p,row,state){
  const partial=limited(row),ready=desktopDefault(row);
  const option=p==='gravity'&&active.offer;
  const setup=p==='gravity'&&active.setup;
  const notice=p==='gravity'?desktopSetup.receipt(active,busy(),safe):'';
  const healthy=state==='ok'&&outcome(row)==='ok';
  const heading='<div class="testTitle"><strong>'+h(aliases[p])+'</strong><span class="testState '+(partial||option?'warn':state)+'">'+
    (option?dot(colors.warn)+' 可一键设置':partial?routeMarker:ready?desktopMarker:healthy?dot(colors.ok)+' '+outcomes.ok:marker(state))+'</span></div>';
  if(setup&&!active.done)return heading+notice;
  if(!row)return heading+'<p>'+(active.repair?'正在检查连接，尝试恢复已授权的通道。':'正在检查此工作间的连接。')+'可随时关闭窗口。</p>'+reviewOption();
  const checklist=items=>items.map(x=>{
   const kind=stateOf(x);
   return '<div><dt>'+dot(colors[kind])+safe(x.label)+'</dt><dd>'+safe(x.detail||labels[kind])+'</dd></div>';
  }).join('');
  const entries=list(row.checks);
  const checks=checklist(ready?entries.filter(x=>!x.optional):entries);
  const optional=ready?checklist(entries.filter(x=>x.optional)):'';
  const diagnostics=optional?'<details class="testMembers" data-connection-fold="isolation">'+
   connectionSummary('隔离执行 · 当前分工不需要')+'<dl>'+optional+'</dl></details>':'';
  const members=list(row.members),affected=members.filter(m=>stateOf(m)!=='ok').length;
  const people=members.map(m=>'<div><dt>'+dot(colors[stateOf(m)])+safe(m.name)+' <small>'+
   h(roles[m.role]||'')+'</small></dt><dd>'+safe(m.detail||labels[stateOf(m)])+'</dd></div>').join('');
  const included=S.bees.some(b=>b.enabled&&b.provider===p);
  const group=members.length?'<details class="testMembers" data-connection-fold="members">'+
   connectionSummary('成员 · '+members.length+(affected?'　'+affected+' 位需注意':''))+'<dl>'+people+'</dl></details>':
   row.members?'<p class="testNote">'+(included?'本次未取得成员详情。':'本工作间暂无此来源的参与成员。')+'</p>':'';
  const inclusion=row.selected===false&&!(active.stopped&&p==='gravity')?'<p class="testNote">未加入当前项目的默认分配，不影响默认派工。</p>':'';
  const desktop=p==='cage'?desktopAccess():'';
  if(p==='cage'&&active.changedDesktop){
   return heading+inclusion+desktop+'<p class="testNote">Cage 连接状态已变化。重新测试可更新检查记录。</p>'+
    (checks?'<details class="testMembers" data-connection-fold="prior">'+connectionSummary('上次检查记录')+'<dl>'+checks+'</dl></details>':'');
  }
  const repair=outcome(row);
  const receipt=repair&&!healthy&&!option&&!setup?'<div class="testRepair '+repair+'"><strong>'+outcomes[repair]+'</strong>'+
   safe(row.repair.detail)+'</div>':'';
  const covered=desktop&&(row.desktopOnly||state==='ok'&&connectionReady(S.providers.cage)&&codeState(S.providers.cage)==='ready');
  const detail=option?'<p>无需重复登录。临时助手的隔离环境无法沿用桌面端的登录。</p>':
   row.detail&&!covered&&(!repair||row.detail!==row.repair.detail)&&!(setup&&active.outcome==='applied')?'<p>'+safe(row.detail)+'</p>':'';
  const scope=ready?'<p class="testNote">桌面端沿用项目权限并保留对话，无法强制只读。</p>':
   partial?desktopSetup.firstUseHint(row)+'<p class="testNote">桌面任务沿用项目权限并保留对话，无法强制只读。需要限制文件写入时，请在分工中改选支持隔离的其他成员。</p>':
   p==='gravity'&&list(row.checks).some(x=>/只读|受控|隔离/.test(x.label))?
   '<p class="testNote">只读限制文件写入。'+(onWindows()?'CLI 登录状态单独检查。':'桌面端与受控 CLI 分开检查登录状态。')+'</p>':'';
  const hints=option?'<p class="testNote">需要隔离执行？保留当前设置，在分工中改选其他已就绪的成员。</p>':
   steps(p,list(row.steps).filter(t=>!row.desktopRevision||!String(t).includes('一键设置并复测')));
  return heading+notice+receipt+inclusion+detail+(option?desktopSetup.offer(busy()):'')+reviewOption()+desktop+hints+actions(row)+
   scope+(checks?'<dl>'+checks+'</dl>':'')+group+diagnostics;
 }
 function repairSummary(rows){
  if(active.offer)rows=rows.filter(row=>row.provider!=='gravity');
  const count=status=>rows.filter(row=>outcome(row)===status).length;
  const fixed=count('fixed'),manual=count('manual');
  const retry=rows.filter(row=>outcome(row)==='retry'||outcome(row)!=='manual'&&stateOf(row)!=='ok').length;
  return [active.offer&&'1 项可一键设置',fixed&&'已修复 '+fixed+' 项',manual&&manual+' 项需手动处理',retry&&retry+' 项待复测',
   rows.some(limited)&&'Antigravity '+desktopLimit].filter(Boolean).join(' · ')||
   (rows.every(row=>outcome(row)==='ok')?(rows.some(desktopDefault)?'默认分工连接正常，无需修复':'连接正常，无需修复'):'检查完成');
 }
 function render(){
  const a=active;
  if(staleDesktop(a)){
   const detail='项目分工或桌面连接已变化，请重新测试。';
   a.reports.set('gravity',{provider:'gravity',status:'unknown',detail,repair:{status:'retry',detail}});
  }
  a.offer=desktopSetup.eligible(a,a.reports.get('gravity'));
  a.canUndo=!!desktopSetup.current();
  a.reviewable=canReview(a);
  a.reviewPlan=canReviewPlan(a);
  const kind=p=>p==='cage'&&a.changedDesktop?'unknown':a.reports.has(p)?stateOf(a.reports.get(p)):'pending';
  const desktopOnly=limited(a.reports.get('gravity'));
  const readyDesktop=desktopDefault(a.reports.get('gravity'));
  const tabs=[...$('testSources').children];
  if(!a.chosen){
   const selected=p=>a.reports.get(p)?.selected;
   const group=a.providers.filter(p=>selected(p)&&kind(p)!=='ok');
   const changed=a.providers.filter(p=>outcome(a.reports.get(p))==='fixed');
   const needs=a.providers.filter(p=>['manual','retry'].includes(outcome(a.reports.get(p))));
   const issues=a.providers.filter(p=>['fail','warn','unknown'].includes(kind(p)));
   const choices=[a.offer?['gravity']:[],needs.filter(selected),group,needs,issues,changed,desktopOnly||readyDesktop?['gravity']:[],a.providers].find(g=>g.length);
   const priority=severity.find(status=>choices.some(p=>kind(p)===status));
   a.current=choices.find(p=>kind(p)===priority);
  }
  for(const el of tabs){
   const p=el.dataset.sourceTest,on=p===a.current,level=kind(p);
   const reveal=on&&el.getAttribute('aria-selected')!=='true';
   el.tabIndex=on?0:-1;el.setAttribute('aria-selected',String(on));
   const repair=p==='cage'&&a.changedDesktop?'':outcome(a.reports.get(p));
   const partial=p==='gravity'&&desktopOnly,ready=p==='gravity'&&readyDesktop,offer=p==='gravity'&&a.offer;
   if(el.dataset.level!==level||el.dataset.outcome!==repair||el.dataset.partial!==String(partial)||el.dataset.offer!==String(offer)||el.dataset.ready!==String(ready)){
    el.dataset.ready=String(ready);
    el.dataset.offer=String(offer);
    el.dataset.partial=String(partial);
    el.dataset.level=level;el.dataset.outcome=repair;
    el.querySelector('small').innerHTML=offer?dot(colors.warn)+' 可一键设置':partial?routeMarker:ready?desktopMarker:repair&&repair!=='ok'?dot(colors[level])+' '+outcomes[repair]:marker(level);
   }
   if(reveal)el.scrollIntoView({block:'nearest'});
  }
  const attention=a.providers.filter(p=>['fail','warn','unknown'].includes(kind(p))).length;
  const relevant=[...new Set((projectPlan()?.members||[]).map(id=>{
   const b=find(id);return b?.provider==='peer'?b.client:b?.provider;
  }))];
  const incomplete=a.repair?'检查与修复未完成':'检查未完成';
  const channel=a.reports.get('gravity')?.isolation?.available;
  const recheck=channel===false?'隔离执行仍不可用':channel===true?'隔离通道检查通过':'隔离执行待确认';
  const summary=a.error?incomplete:a.setup?desktopSetup.summary(a):!a.done?(a.repair?'检查与修复中 ':'已检查 ')+a.reports.size+' / '+a.providers.length:
   a.changedDesktop?'Cage 连接状态已变化':a.repair?repairSummary([...a.reports.values()]):
   a.offer?(a.stopped?'未派工 · 已保留草稿 · ':'')+'本项目可一键设置':a.rechecking?recheck:a.stopped?'未派工 · 已保留草稿':relevant.length&&attention&&relevant.every(p=>kind(p)==='ok'&&a.reports.get(p)?.selected)?'默认通道通过 · 其他接入需注意':
   attention?attention+' 项需注意':desktopOnly?'Antigravity '+desktopLimit:readyDesktop?'默认分工连接通过':'全部检查通过';
  $('testSummary').textContent=summary+(a.rechecking&&!summary.includes('未派工')?' · 未派工':'')+(a.done&&at(a.at)?' · '+at(a.at):'');
  const panel=$('testResult'),p=a.current;
  panel.setAttribute('aria-labelledby','testTab-'+p);
  panel.setAttribute('aria-busy',String(!a.done&&kind(p)==='pending'));
  const markup=a.error?'<strong>'+incomplete+'</strong><p>'+safe(a.error)+'</p><p>请稍后重新测试，或打开「连接 Agent」检查接入设置。</p>'+reviewOption():
   content(p,a.reports.get(p),kind(p));
  // Keep expanded details, focus and scroll position as other providers report.
  connectionDom('testResult',markup,p);
  a.busy=busy();
  const foot=$('overlay').querySelector('.modalFoot');
  const changing=a.setup&&!a.done;
  foot.querySelector('[data-act="links"]').disabled=!!changing||!!a.undoing;
  foot.querySelector('[data-act="dismiss"]').textContent=changing?'取消设置':'完成';
  foot.querySelector('.testRepairAction').classList.toggle('secondary',a.offer&&a.current==='gravity');
  for(const action of ['testLinks','repairLinks'])
   foot.querySelector('[data-act="'+action+'"]').disabled=!a.done||a.busy||!!a.undoing;
 }
 function select(tab){
  active.current=tab.dataset.sourceTest;active.chosen=true;render();tab.focus();
 }
 function start(failure,repair,preferred,setup=null){
  if(!S.root||S.preferences?.needsSetup)return connections();
  if(busy())return toast('请等当前操作完成后再测试连接。');
  const stopped=failure?.provider==='gravity'&&failure.status==='fail';
  const providers=providerKeys().filter(p=>Object.hasOwn(aliases,p)&&p!=='peer'&&(!stopped||p===failure.provider));
  if(!providers.length)return openSources(false);
  if(ui.dialog==='connectionTest'&&active&&(!active.done||active.undoing))return;
  const prior=!setup&&!stopped&&ui.dialog==='connectionTest'&&providers.includes('gravity')&&sameTask(active)?active.task:null;
  active={root:S.root,token:'links-'+Date.now()+'-'+(++serial),providers,reports:new Map(),setup,
   scope:S.preferences?.dispatchScope,revision:projectPlan()?.revision,
   stopped:stopped||!!prior,rechecking:!!prior,repair};
  if(stopped){
   active.reports.set(failure.provider,failure);active.done=true;
   active.task={address:drafts.address(),scope:active.scope,revision:active.revision,desktopRevision:failure.desktopRevision,
    text:$('prompt').value,images:imageInput.version()};
  }else if(prior){
   active.task=prior;active.current='gravity';active.chosen=true;
  }else if((preferred==='gravity'||ui.dialog!=='connectionTest'&&preferred==='cage')&&providers.includes(preferred)){
   active.current=preferred;active.chosen=true;
  }
  const tabs=providers.map(p=>'<button type="button" role="tab" id="testTab-'+p+'" data-source-test="'+p+
   '" aria-selected="false" aria-controls="testResult">'+badge({provider:p},20)+'<span>'+h(aliases[p])+'<small></small></span></button>').join('');
  const safety='仅恢复已授权的连接，不代登录、不扩展权限、不发送任务。';
  modal('connectionTest',setup?'设置桌面端并复测':stopped?'派工前检查':repair?'检查并修复连接':'测试连接',
   '<div class="testOverview"><span id="testSummary" role="status" aria-live="polite"></span>'+
   connectionHelp(setup?'只调整本项目，保留草稿，不发送任务。':stopped?'主管尚未开始规划。调整后可重新派工。':repair?safety:'只检查当前连接，不发送任务。历史任务状态保持不变。')+'</div>'+
   '<div class="testWorkspace"><div id="testSources" role="tablist" aria-orientation="vertical" aria-label="接入来源">'+tabs+
   '</div><div id="testResult" role="tabpanel" tabindex="0"></div></div>',
   btn('links','连接 Agent','','soft')+'<span class="spacer"></span>'+
   btn('testLinks',ico('retry',15)+'重新测试','','soft','',true)+
   btn('repairLinks','一键检查并修复','','soft testRepairAction','一键检查并修复。'+safety,true)+okBtn('dismiss','完成'),true);
  const picker=$('testSources'),dialog=picker.closest('.modal');
  dialog.classList.add('testModal');
  const place=document.createElement('span');
  place.className='clip';place.textContent=pathName(S.root);
  $('dialogTitle').after(place);
  picker.onclick=e=>{
   const tab=e.target.closest('[role="tab"]');
   if(tab)select(tab);
  };
  picker.onkeydown=e=>{
   const tabs=[...picker.children],i=tabs.indexOf(e.target),n=tabs.length;
   const index={Home:0,End:n-1,ArrowUp:(i+n-1)%n,ArrowDown:(i+1)%n}[e.key];
   if(i<0||!Number.isInteger(index))return;
   e.preventDefault();select(tabs[index]);
  };
  $('testResult').onclick=e=>{
   if(!e.currentTarget.isConnected||!active||ui.dialog!=='connectionTest')return;
   active.chosen=true;
   if(e.target.closest('[data-test-plan]'))return reviewPlan();
   if(e.target.closest('[data-test-review]'))return review();
   if(e.target.closest('[data-test-desktop]'))return chooseDesktop();
   if(e.target.closest('[data-undo-desktop]'))return undoDesktop();
   const command=e.target.closest('[data-test-command]')?.dataset.testCommand;
   if(!commandList[active.current]?.includes(command))return;
   post('copy',{text:command});toast('已复制 '+command);
  };
  render();
  if(stopped)return;
  try{post('testConnections',{token:active.token,...(repair?{repair:true}:{}),...(setup?{desktopSetup:{revision:setup.revision}}:{})})}
  catch{active.done=true;active.error='暂时无法启动连接检查。';render()}
 }
 function receive(packet){
  const a=active;
  if(!a||a.done||a.root!==S.root||ui.dialog!=='connectionTest'||packet.token!==a.token)return;
  if(a.stopped&&!sameTask(a))return dismiss();
  if(packet.type==='notice'&&packet.request==='testConnections'){
   if(packet.root!==undefined&&packet.root!==a.root)return;
   a.done=true;a.error=packet.text||'连接检查未完成。';
  }else if(packet.type==='connectionResult'&&packet.root===a.root&&(packet.repair===true)===a.repair){
   for(const row of list(packet.reports)){
    if(a.providers.includes(row?.provider))a.reports.set(row.provider,taskReport(a,row));
   }
   a.done=packet.done===true;a.at=packet.at;
   if(a.done&&a.setup)desktopSetup.accept(a,packet.desktopSetup);
   if(a.done)for(const provider of a.providers){
    if(!a.reports.has(provider))a.reports.set(provider,{provider,status:'unknown',
     detail:'未收到本次检查结果。',steps:['请重新测试，仍无结果时打开「连接 Agent」检查该来源。']});
   }
  }else return;
  if(a.done&&a.reports.has('cage')&&!onWindows())a.desktop=a.lastDesktop=desktopKey();
  render();
 }
 function refresh(){
  const a=active;
  if(!a||a.root!==S.root)return;
  if(a.stopped&&!sameTask(a))return dismiss();
  const changed=staleDesktop(a)||a.reviewPlan!==canReviewPlan(a)||
   a.offer!==desktopSetup.eligible(a,a.reports.get('gravity'))||a.canUndo!==!!desktopSetup.current();
  if(!a.desktop||a.error){
   if(changed||a.busy!==busy()||a.reviewable!==canReview(a))render();
   return;
  }
  const key=desktopKey();
  if(key!==a.lastDesktop){
   a.lastDesktop=key;
   a.changedDesktop=a.desktop!==key;
   a.chosen=true;
  }else if(!changed&&a.busy===busy())return;
  render();
 }
 function reset(){
  const a=active;active=null;
  if(a?.setup&&!a.done&&a.root===S.root){
   try{post('testConnections',{token:a.token,cancelDesktopSetup:true})}
   catch{toast('未能确认取消结果，请重新检查项目设置。',true)}
  }
 }
 return {open:failure=>start(failure,false),repair:preferred=>start(null,true,preferred),receive,refresh,reset};
})();
