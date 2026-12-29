'use strict';
// An offer is evidence about a single saved revision. Never synthesize one
// from availability, a free-form error, or an interrupted ad-hoc assignment.
const desktopSetup=(()=>{
 let previous=null;
 const scope=()=>S.preferences?.dispatchScope;
 const matches=s=>s&&s.root===S.root&&s.scope===scope()&&!onWindows()&&!privateRoom();
 function blockedDefault(){
  const info=S.providers.gravity,plan=projectPlan();
  if(!plan||!S.preferences.projectUsesIsolation||privateRoom()||onWindows()||
    info?.readonly?.available!==false||!connectionReady(info)||!providerKeys().includes('gravity'))return false;
  return plan.members.some(id=>find(id)?.provider==='gravity');
 }
 function firstUseHint(row){
  if(row.isolation?.reason!=='isolated_login'||onWindows()||privateRoom()||!isAuto()||conversation.follow||
     S.preferences?.projectDispatch||!S.providers.gravity?.available||currentLead()?.role!=='king')return '';
  const defaults=roomDefaults(),people=S.bees.filter(b=>b.enabled);
  if(!defaults.helperLimit||defaults.intent==='edit'||defaults.mode!=='auto'||
     !people.some(b=>b.role==='worker')||!people.some(b=>b.provider==='gravity')||
     people.some(b=>b.sourceDisabled||b.autoIssue||b.attached||b.provider==='peer'||b.write||b.role==='router'||b.parent||
       !S.providers[b.provider]?.available||b.provider==='gravity'&&b.model&&S.providers.gravity.models?.length&&
       !S.providers.gravity.models.some(m=>m.id===b.model)))return '';
  return '<div class="testGuide"><strong>想保留全部成员？</strong> 在主对话输入目标，点「派工」。'+
   '分工页如有「本次改用桌面端」，可只为本次关闭临时助手。点「开始派工」才会发送。</div>';
 }
 function eligible(a,row){
  const plan=projectPlan();
  if(!matches(a)||!a.done||a.error||a.setup||a.undoing||!plan||!scope()||
     a.revision!==plan.revision||a.stopped&&(!a.task||a.task.desktopRevision!==plan.revision)||
     row?.provider!=='gravity'||row.status!=='fail'||row.selected===false||row.desktopRevision!==plan.revision||
     row.isolation?.available===true||!S.providers.gravity?.available||!providerKeys().includes('gravity')||
     plan.defaults.mode!=='auto'||plan.defaults.intent==='edit'||!plan.defaults.helperLimit)return false;
  const team=plan.members.map(find);
  return team.some(b=>b?.provider==='gravity')&&team.some(b=>b?.role==='worker')&&
   !team.some(b=>!b?.enabled||b.attached||b.sourceDisabled||b.provider==='peer'||b.write||b.parent||b.role==='router');
 }
 function snapshot(){
  const {defaults,revision,leader,members}=projectPlan();
  return {root:S.root,scope:scope(),defaults:{...defaults},revision,leader,members:[...members]};
 }
 function restored(s,plan){
  return !!plan&&matches(s)&&s.after===plan.revision&&s.after!==s.revision&&plan.leader===s.leader&&
   plan.members.length===s.members.length&&plan.members.every((m,i)=>m===s.members[i])&&
   plan.defaults.helperLimit===0&&Object.keys(s.defaults).every(k=>k==='helperLimit'||plan.defaults[k]===s.defaults[k]);
 }
 function current(){
  if(previous&&!restored(previous,projectPlan()))previous=null;
  return previous;
 }
 function accept(a,result){
  if(!a.setup)return;
  const s=a.setup,plan=projectPlan(),row=a.reports.get('gravity');
  if(result?.before===s.revision&&matches(s)){
   if(result.status==='applied'&&row?.status==='ok'&&row.repair?.status==='fixed'&&restored({...s,after:result.after},plan)){
    previous={...s,after:result.after};
    a.outcome='applied';return;
   }
   if(['unchanged','failed'].includes(result.status)&&result.after===s.revision&&plan?.revision===s.revision){
    a.outcome=result.status;
    a.note=result.detail;return;
   }
  }
  a.error='无法核实当前项目的设置结果。请重新检查连接，再确认项目分配。';
 }
 function summary(a){
  if(!a.setup)return '';
  if(!a.done)return '正在核对项目并测试连接…';
  if(a.outcome==='applied')return current()?'本项目已设置并复测 · 未派工':'项目设置已变化，请重新测试';
  return a.outcome==='unchanged'?'保留原设置 · 未派工':'设置未完成 · 未派工';
 }
 function offer(disabled){
  const {members,defaults}=projectPlan();
  return '<div class="setupCard"><strong>本项目使用 Antigravity 桌面端</strong>'+
   '<p id="setupEffect">保留 '+members.length+' 位成员和原模型，临时助手上限从 '+defaults.helperLimit+
   ' 调为 0。桌面端沿用项目权限、保留对话，无法强制只读。</p>'+
   '<div class="setupActions"><button class="primary" data-test-desktop type="button" aria-describedby="setupEffect"'+
   (disabled?' disabled':'')+'>'+ico('tool',15)+'一键设置并复测</button><small>未发送任务 · 设置后可撤销</small></div></div>';
 }
 function receipt(a,disabled,safe){
  if(a.setup&&!a.done)return '<div class="testRepair retry">正在复测连接。确认桌面端可用后，才会保存到本项目。关闭窗口可取消尚未保存的设置。</div>';
  if(a.outcome==='failed'||a.outcome==='unchanged'){
   const failed=a.outcome==='failed';
   return '<div class="testRepair '+(failed?'retry':'fixed')+'"><strong>'+(failed?'未更改设置':'保留原设置')+'</strong>'+safe(a.note)+'</div>';
  }
  const last=current();
  if(!last||!a.done)return '';
  return '<div class="setupCard saved"><strong>'+(a.outcome==='applied'?'已设置并复测':'本项目使用桌面端')+'</strong>'+
   '<p>保留 '+last.members.length+' 位成员，临时助手已关闭。未发送任务。'+
   (a.outcome==='applied'?'回到主对话，点「派工」会按本项目默认分工直接发送。':'')+'</p>'+
   '<div class="setupActions"><button class="soft" data-undo-desktop type="button"'+(disabled||a.undoing?' disabled':'')+'>'+
   (a.undoing?'正在撤销…':'撤销本次设置')+'</button><small>恢复临时助手上限 '+last.defaults.helperLimit+'，重新检查隔离执行。</small></div></div>';
 }
 return {eligible,snapshot,current,accept,summary,offer,receipt,blockedDefault,firstUseHint};
})();
